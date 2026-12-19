"""Audio warping: make audio clips follow the project tempo (and tempo automation).

* ``repitch`` – tape-style resampling: speed and pitch change together (cheap).
* ``stretch`` – phase-vocoder time-stretch: speed changes, pitch stays.

Both follow a time-varying mapping output-time → source-time derived from the
tempo map, so tempo ramps work too. Rendering happens in a background thread;
until it finishes the engine plays a repitched placeholder.
"""

import copy
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from grooveborn.core.model import AudioClip
from grooveborn.core.tempo import TempoMap

N_FFT = 2048
HOP = 512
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


def _stretch_channel(x: np.ndarray, centers: np.ndarray, n_out: int) -> np.ndarray:
    """Phase vocoder with instantaneous-frequency estimation (two analysis frames
    per synthesis frame), so the analysis hop may vary freely."""
    half = N_FFT // 2
    d = HOP // 4
    pad = np.concatenate([np.zeros(N_FFT), x, np.zeros(N_FFT + d)])
    out = np.zeros(n_out + N_FFT * 2)
    phase = None
    frames = len(centers)
    base = np.arange(N_FFT)
    for f0 in range(0, frames, 256):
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
        for j in range(len(c)):
            o = (f0 + j) * HOP
            out[o:o + N_FFT] += y[j]
    return out[half:half + n_out] / 1.5


def render_stretch(src: np.ndarray, clip: AudioClip, tm: TempoMap, sr: int, out_start: int, n: int) -> np.ndarray:
    frames = n // HOP + 3
    centers = source_positions(clip, tm, sr, out_start, frames * HOP, HOP)
    out = np.empty((n, 2), np.float32)
    for ch in (0, 1):
        out[:, ch] = _stretch_channel(src[:, ch].astype(np.float64), centers, n)
    # silence outside the source material
    pos = source_positions(clip, tm, sr, out_start, n, 64)
    gate = np.repeat((pos >= 0) & (pos < len(src)), 64)[:n]
    out[~gate] = 0.0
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
    __slots__ = ("frames", "ready")

    def __init__(self, frames: np.ndarray, ready: bool) -> None:
        self.frames = frames
        self.ready = ready


class WarpCache:
    """Renders warped clips in the background; returns placeholders immediately."""

    def __init__(self, max_items: int = 48) -> None:
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="warp")
        self.max_items = max_items
        self.synchronous = False  # offline export renders immediately
        self._latest: dict[str, tuple] = {}  # clip id -> newest request (stale background jobs are skipped)

    def get(self, src: np.ndarray, src_key: str, clip: AudioClip, tm: TempoMap, sr: int,
            out_start: int, n: int) -> WarpEntry:
        clip = copy.copy(clip)  # the UI may edit the clip while we render
        tempo_key = (tm.bpm,) if tm.constant else (tm.bpm, tm.points, clip.start)
        key = (src_key, sr, clip.warp, round(clip.source_offset, 6), round(clip.duration, 6),
               round(clip.source_bpm, 4), n, tempo_key)
        with self._lock:
            e = self._items.get(key)
            if e is not None:
                self._items.move_to_end(key)
                return e
        self._latest[clip.id] = key
        if clip.warp == "repitch" or self.synchronous:
            fn = render_repitch if clip.warp == "repitch" else render_stretch
            e = WarpEntry(fn(src, clip, tm, sr, out_start, n), True)
        else:
            e = WarpEntry(render_repitch(src, clip, tm, sr, out_start, n), False)

            def job(entry=e, args=(src, clip, tm, sr, out_start, n), cid=clip.id, k=key):
                try:
                    if self._latest.get(cid) == k:  # still wanted (the user may have moved on)
                        entry.frames = render_stretch(*args)
                    else:
                        with self._lock:
                            self._items.pop(k, None)
                finally:
                    entry.ready = True

            self._pool.submit(job)
        with self._lock:
            self._items[key] = e
            while len(self._items) > self.max_items:
                self._items.popitem(last=False)
        return e
