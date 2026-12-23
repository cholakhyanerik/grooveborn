"""Audio warping: make audio clips follow the project tempo (and tempo automation).

* ``repitch`` – tape-style resampling: speed and pitch change together (cheap).
* ``stretch`` – phase-vocoder time-stretch: speed changes, pitch stays.

Both follow a time-varying mapping output-time → source-time derived from the
tempo map, so tempo ramps work too. Rendering happens in a background thread;
until it finishes the engine plays a repitched placeholder.
"""

import copy
import ctypes
import os
import sys
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from grooveborn.core.model import AudioClip
from grooveborn.core.tempo import TempoMap

N_FFT = 2048
HOP = 512
FRAME_BYTES = 8  # stereo float32
MAX_WARP_RATIO = 20  # an audio file's renders may be this many times its own length: a loop repeated under tempo changes…
SHARED_SECONDS = 5600  # …and what goes beyond that shares 93 minutes (at 48 kHz, 2.1 GB) with all the others
SPARE_FRAMES = 1 << 25  # renders kept although no clip plays them now (undo and redo want them back): 268 MB
_WIN = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float64)
_OMEGA = 2 * np.pi * np.arange(N_FFT // 2 + 1) / N_FFT


def source_positions(clip: AudioClip, tm: TempoMap, sr: int, out_start: int, n: int, step: int = 1) -> np.ndarray:
    """Source frame position (at `sr`) for output samples out_start, out_start+step, …"""
    t = (out_start + np.arange(0, n, step, dtype=np.float64)) / sr
    beats = tm.beats(t)
    return ((beats - clip.start) * 60.0 / clip.source_bpm + clip.source_offset) * sr


def render_repitch(src: np.ndarray, clip: AudioClip, tm: TempoMap, sr: int, out_start: int, n: int) -> np.ndarray:
    out = np.zeros((n, 2), np.float32)
    xp = np.arange(len(src))
    chunk = 1 << 20
    for c0 in range(0, n, chunk):
        m = min(chunk, n - c0)
        pos = source_positions(clip, tm, sr, out_start + c0, m)
        for ch in (0, 1):
            out[c0:c0 + m, ch] = np.interp(pos, xp, src[:, ch], left=0.0, right=0.0)
    return out


def _princarg(x: np.ndarray) -> np.ndarray:
    return (x + np.pi) % (2 * np.pi) - np.pi


class Abandoned(Exception):
    """A background render nobody waits for any more."""


def _stretched(x: np.ndarray, centers: np.ndarray, wanted: Callable[[], bool]) -> Iterator[np.ndarray]:
    """One channel through a phase vocoder with instantaneous-frequency estimation (two analysis frames per synthesis
    frame), so the analysis hop may vary freely. Yields the result in pieces of up to 256 hops."""
    half = N_FFT // 2
    d = HOP // 4
    pad = np.concatenate([np.zeros(N_FFT, np.float32), x, np.zeros(N_FFT + d, np.float32)])
    phase = None
    tail = np.zeros(N_FFT)  # of the frames so far, where the next ones overlap it
    base = np.arange(N_FFT)
    for f0 in range(0, len(centers), 256):
        if not wanted():
            raise Abandoned
        c = centers[f0:f0 + 256]
        starts = np.clip(np.round(c).astype(np.int64) - half + N_FFT, 0, len(pad) - N_FFT - d - 1)
        idx = starts[:, None] + base[None, :]
        x1 = np.fft.rfft(pad[idx] * _WIN, axis=1)
        x2 = np.fft.rfft(pad[idx + d] * _WIN, axis=1)
        ph1 = np.angle(x1)
        inst = _OMEGA + _princarg(np.angle(x2) - ph1 - _OMEGA * d) / d
        adv = inst * HOP
        if phase is None:
            adv[0] = ph1[0]
        else:
            adv[0] += phase
        ph = np.cumsum(adv, axis=0)
        phase = ph[-1]
        y = np.fft.irfft(np.abs(x1) * np.exp(1j * ph), n=N_FFT, axis=1) * _WIN
        done = len(c) * HOP
        piece = np.zeros(done + N_FFT)
        piece[:N_FFT] = tail
        for j in range(len(c)):
            piece[j * HOP:j * HOP + N_FFT] += y[j]
        tail = piece[done:]
        yield piece[:done] / 1.5


def render_stretch(src: np.ndarray, clip: AudioClip, tm: TempoMap, sr: int, out_start: int, n: int,
                   out: np.ndarray | None = None, wanted: Callable[[], bool] = lambda: True) -> np.ndarray:
    """`n` frames of the clip from `out_start`. Written piece by piece into `out` if given: a clip can be hours long, and
    a second copy of it would take as much memory again."""
    if out is None:
        out = np.empty((n, 2), np.float32)
    frames = n // HOP + 3
    centers = source_positions(clip, tm, sr, out_start, frames * HOP, HOP)
    at = -N_FFT // 2  # the first frame's middle is the clip's first sample
    for left, right in zip(_stretched(src[:, 0], centers, wanted), _stretched(src[:, 1], centers, wanted), strict=True):
        a, b = max(at, 0), min(at + len(left), n)
        if a < b:
            pos = source_positions(clip, tm, sr, out_start + a, b - a, 64)
            heard = np.repeat((pos >= 0) & (pos < len(src)), 64)[:b - a]  # silence outside the source material
            out[a:b, 0] = np.where(heard, left[a - at:b - at], 0.0)
            out[a:b, 1] = np.where(heard, right[a - at:b - at], 0.0)
        at += len(left)
    return out


def detect_tempo(frames: np.ndarray, sr: int, lo: float = 70.0, hi: float = 180.0) -> float | None:
    """Rough tempo estimate from the spectral-flux onset envelope's autocorrelation."""
    mono = frames.mean(axis=1) if frames.ndim == 2 else frames
    mono = mono[: int(sr * 90)]  # 90 s are plenty for a tempo estimate
    if len(mono) < sr * 2:
        return None
    n, hop = 1024, 256
    m = (len(mono) - n) // hop
    idx = np.arange(m)[:, None] * hop + np.arange(n)[None, :]
    mags = np.abs(np.fft.rfft(mono[idx] * np.hanning(n), axis=1))
    flux = np.maximum(0.0, np.diff(np.log1p(mags), axis=0)).sum(axis=1)
    flux -= flux.mean()
    spec = np.fft.rfft(flux, 2 * len(flux))
    ac = np.fft.irfft(spec * np.conj(spec))[:len(flux)]  # autocorrelation via FFT
    fps = sr / hop
    lags = np.arange(len(ac))
    valid = (lags >= fps * 60 / hi) & (lags <= fps * 60 / lo)
    if not valid.any():
        return None
    lag = lags[valid][np.argmax(ac[valid])]
    # parabolic refinement
    if 0 < lag < len(ac) - 1:
        a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
        denom = a - 2 * b + c
        lag = lag + (0.5 * (a - c) / denom if denom else 0.0)
    return round(60.0 * fps / lag, 2)


class WarpEntry:
    """A rendered clip. The worker thread writes the stretched audio over the placeholder in `frames`, from the start,
    and sets `done`; the audio thread plays whatever is there."""

    __slots__ = ("done", "frames")

    def __init__(self, frames: np.ndarray, done: bool) -> None:
        self.frames, self.done = frames, done


def physical_memory() -> int:
    """This computer's memory in bytes; 8 GB if the system doesn't say."""
    if sys.platform == "win32":
        class MemoryStatus(ctypes.Structure):  # MEMORYSTATUSEX
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                        ("others", ctypes.c_uint64 * 6)]

        status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) and status.total:
            return status.total
    else:
        try:
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError):
            pass
    return 8 << 30


class WarpCache:
    """Renders warped clips in the background; returns placeholders immediately.

    A render stays in memory while a clip plays it, and a small file can ask for days of them. So the renders of a
    project are measured against its audio (MAX_WARP_RATIO, SHARED_SECONDS) and end at `budget` frames, half of the
    computer's memory. A rebuild calls `begin()`, `get()` for every warped clip and `end()`, which drops the renders
    nothing plays any more. A clip without room is silent, and its file is in `starved` until the next rebuild.
    """

    def __init__(self, budget: int | None = None) -> None:
        self._items: OrderedDict[tuple, WarpEntry] = OrderedDict()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="warp")
        self.budget = physical_memory() // 2 // FRAME_BYTES if budget is None else budget
        self.synchronous = False  # offline export renders immediately
        self._asked: set[tuple] = set()  # keys of the rebuild going on (or the last one)
        self._playing: set[tuple] = set()  # keys of the last finished rebuild
        self._frames: Counter[str] = Counter()  # what `_asked` takes, by audio file…
        self._total = self._shared = 0  # …in all, and how much of it is beyond MAX_WARP_RATIO
        self.starved: set[str] = set()  # audio files with a silent clip

    def begin(self) -> None:
        with self._lock:
            self._asked, self._frames, self._total, self._shared = set(), Counter(), 0, 0
            self.starved = set()

    def _admit(self, src_key: str, length: int, n: int, sr: int) -> bool:
        """Count a render of `n` frames of an audio file `length` frames long, if there is room for it."""
        allowed = MAX_WARP_RATIO * length
        shared = max(0, self._frames[src_key] + n - allowed) - max(0, self._frames[src_key] - allowed)
        if self._shared + shared > SHARED_SECONDS * sr or self._total + n > self.budget:
            self.starved.add(src_key)
            return False
        self._frames[src_key] += n
        self._total += n
        self._shared += shared
        return True

    def end(self) -> None:
        with self._lock:
            self._playing = self._asked
            spare = 0
            for key in reversed(list(self._items)):  # the newest first
                if key not in self._playing:
                    spare += len(self._items[key].frames)
                    if spare > SPARE_FRAMES:
                        del self._items[key]

    def clear(self) -> None:
        """Forget every render; one still going on stops soon."""
        with self._lock:
            self._asked, self._playing = set(), set()
            self._items.clear()

    def close(self) -> None:
        """For good: a long render can't keep the closing app alive."""
        self.clear()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _wanted(self, key: tuple) -> bool:
        return key in self._asked or key in self._playing

    def get(self, src: np.ndarray, src_key: str, clip: AudioClip, tm: TempoMap, sr: int,
            out_start: int, n: int) -> WarpEntry | None:
        """The clip's audio, `n` frames from `out_start`; None if there is no memory for it."""
        clip = copy.copy(clip)  # the UI may edit the clip while we render
        tempo_key = (tm.bpm,) if tm.constant else (tm.bpm, tm.points, clip.start)
        key = (src_key, sr, clip.warp, round(clip.source_offset, 6), round(clip.duration, 6),
               round(clip.source_bpm, 4), n, tempo_key)
        with self._lock:
            if key not in self._asked:
                if not self._admit(src_key, len(src), n, sr):
                    return None
                self._asked.add(key)
            e = self._items.get(key)
            if e is not None:
                self._items.move_to_end(key)
                return e
        args = (src, clip, tm, sr, out_start, n)
        stretch = clip.warp != "repitch"
        try:
            now = render_stretch if stretch and self.synchronous else render_repitch
            e = WarpEntry(now(*args), done=now is render_stretch or not stretch)
        except MemoryError:  # under the budget, but other programs need the memory
            self.starved.add(src_key)
            return None
        with self._lock:
            self._items[key] = e
        if stretch and not self.synchronous:
            self._pool.submit(self._stretch, key, args)
        return e

    def _stretch(self, key: tuple, args: tuple) -> None:
        """Worker thread: put the stretched audio in the placeholder's place, if the clip still plays it."""
        while (entry := self._items.get(key)) is not None and not entry.done:
            try:
                render_stretch(*args, out=entry.frames, wanted=lambda: self._wanted(key))
                entry.done = True
            except Abandoned:
                with self._lock:
                    if not self._wanted(key):  # the user moved on; if they come back later, `get()` starts again
                        self._items.pop(key, None)
            except MemoryError:  # as if `get()` had had no room; the next rebuild tries again
                entry.frames = np.zeros((0, 2), np.float32)
                with self._lock:
                    self._items.pop(key, None)
                self.starved.add(key[0])
                return
