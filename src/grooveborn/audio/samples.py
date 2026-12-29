"""Audio file loading and caching (resampled to the engine rate, stereo float32)."""

import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
lazy import soundfile as sf

from grooveborn.audio import dsp
from grooveborn.core.model import AUDIO_EXTENSIONS  # noqa: F401 - re-exported: one list for core and audio


@dataclass(slots=True)
class SampleData:
    frames: np.ndarray  # (n, 2) float32 at the store's sample rate
    sr: int
    source_sr: int
    channels: int
    peaks: np.ndarray  # (n/256, 2) min/max of the mono mix

    @property
    def duration(self) -> float:
        return len(self.frames) / self.sr


# Audio files come from projects of any origin: a few KB of silent FLAC decode to gigabytes (`audio.md`).
MIN_RATE, MAX_RATE = 1000, 768_000  # source sample rates outside this are refused: resampling them explodes
MAX_DECODE_RATIO = 1000  # memory per byte of file: low-bitrate speech about 150, silent FLAC 5000
SHARED_ALLOWANCE = 256 << 20  # what all of a store's files together may take beyond their own ratio


def decode_cost(frames: int, channels: int, source_sr: int, sr: int) -> int:
    """Peak bytes to decode and convert a file: its float32 frames and their stereo copy, then the resampled
    float64 and float32 copies at `sr` and the mono mix for the peaks."""
    return int(frames * (4 * max(channels, 1) + 8) + frames * sr / max(source_sr, 1) * 28)


def read_audio(path: str) -> tuple[np.ndarray, int]:
    """Decode a whole file: soundfile reads no more frames than its header declares."""
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    return data, sr


def audio_info(path: str) -> tuple[float, int, int]:
    """(duration seconds, sample rate, channels) without decoding the whole file."""
    i = sf.info(path)
    return float(i.duration), int(i.samplerate), int(i.channels)


def to_stereo(data: np.ndarray) -> np.ndarray:
    if data.shape[1] == 1:
        return np.repeat(data, 2, axis=1)
    return np.ascontiguousarray(data[:, :2])


def _mono(stereo: np.ndarray) -> np.ndarray:
    """The mean of both channels; `mean(axis=1)` takes five times as long."""
    return (stereo[:, 0] + stereo[:, 1]) * np.float32(0.5)


class SampleStore:
    """Thread-safe cache: path -> SampleData at the current engine sample rate."""

    def __init__(self, sr: int = 48000) -> None:
        self.sr = sr
        self._cache: dict[str, SampleData] = {}
        self._failed: set[str] = set()
        self._extra: dict[str, int] = {}  # path -> what it took from SHARED_ALLOWANCE
        self._lock = threading.Lock()

    def set_sample_rate(self, sr: int) -> None:
        with self._lock:
            if sr != self.sr:
                self.sr = sr
                self._cache.clear()
                self._extra.clear()

    def keep_only(self, paths: set[str]) -> None:
        """Forget every other file: another project was opened, and its audio needs the memory (and the allowance)."""
        with self._lock:
            for known in (self._cache, self._extra):
                for path in known.keys() - paths:
                    del known[path]
            self._failed &= paths

    def forget(self, folder: Path) -> None:
        """Forget the files of a folder that is about to go."""
        with self._lock:
            for known in (self._cache, self._extra):
                for path in [p for p in known if Path(p).parent == folder]:
                    del known[path]
            self._failed = {p for p in self._failed if Path(p).parent != folder}

    def load(self, path: str) -> SampleData | None:
        with self._lock:
            hit = self._cache.get(path)
        if hit is not None:
            return hit
        if path in self._failed or not Path(path).is_file():
            return None
        try:  # everything that allocates is inside: a MemoryError marks the file failed instead of escaping
            info = sf.info(path)
            if not MIN_RATE <= info.samplerate <= MAX_RATE:
                raise ValueError(f"{path}: sample rate {info.samplerate} Hz")
            extra = (decode_cost(info.frames, info.channels, info.samplerate, self.sr)
                     - MAX_DECODE_RATIO * Path(path).stat().st_size)
            with self._lock:
                if extra > SHARED_ALLOWANCE - sum(self._extra.values()):
                    raise ValueError(f"{path} would decode to far more than its size")
                if extra > 0:
                    self._extra[path] = extra
            raw, src_sr = read_audio(path)
            ch = raw.shape[1]
            if not np.isfinite(raw.sum(dtype=np.float64)):  # a float file can hold NaN: never on to the sound card
                raw = np.nan_to_num(raw, nan=0.0, posinf=1.0, neginf=-1.0)
            stereo = dsp.resample(to_stereo(raw), src_sr, self.sr)
            sd = SampleData(np.ascontiguousarray(stereo, np.float32), self.sr, src_sr, ch,
                            dsp.peaks(_mono(stereo)))
        except Exception:  # unreadable, damaged or too big: the clip stays silent and the window lists it
            with self._lock:
                self._failed.add(path)
                self._extra.pop(path, None)
            return None
        with self._lock:
            self._cache[path] = sd
        return sd

    def put(self, path: str, frames: np.ndarray, source_sr: int | None = None) -> SampleData:
        """Register in-memory audio (recordings, generated sounds)."""
        sd = SampleData(np.ascontiguousarray(frames, np.float32), self.sr, source_sr or self.sr, 2,
                        dsp.peaks(_mono(frames)))
        with self._lock:
            self._cache[path] = sd
            self._failed.discard(path)
        return sd

    def failed(self, path: str) -> bool:
        """`path` couldn't be decoded (unreadable, damaged or too big): its clips are silent."""
        with self._lock:
            return path in self._failed

    def cached(self, path: str) -> SampleData | None:
        with self._lock:
            return self._cache.get(path)
