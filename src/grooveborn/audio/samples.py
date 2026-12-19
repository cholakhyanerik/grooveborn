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


def read_audio(path: str) -> tuple[np.ndarray, int]:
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


class SampleStore:
    """Thread-safe cache: path -> SampleData at the current engine sample rate."""

    def __init__(self, sr: int = 48000) -> None:
        self.sr = sr
        self._cache: dict[str, SampleData] = {}
        self._failed: set[str] = set()
        self._lock = threading.Lock()

    def set_sample_rate(self, sr: int) -> None:
        with self._lock:
            if sr != self.sr:
                self.sr = sr
                self._cache.clear()

    def load(self, path: str) -> SampleData | None:
        with self._lock:
            hit = self._cache.get(path)
        if hit is not None:
            return hit
        if path in self._failed or not Path(path).is_file():
            return None
        try:
            raw, src_sr = read_audio(path)
        except Exception:
            self._failed.add(path)
            return None
        ch = raw.shape[1]
        stereo = dsp.resample(to_stereo(raw), src_sr, self.sr)
        sd = SampleData(np.ascontiguousarray(stereo, np.float32), self.sr, src_sr, ch,
                        dsp.peaks(stereo.mean(axis=1)))
        with self._lock:
            self._cache[path] = sd
        return sd

    def put(self, path: str, frames: np.ndarray, source_sr: int | None = None) -> SampleData:
        """Register in-memory audio (recordings, generated sounds)."""
        sd = SampleData(np.ascontiguousarray(frames, np.float32), self.sr, source_sr or self.sr, 2,
                        dsp.peaks(frames.mean(axis=1)))
        with self._lock:
            self._cache[path] = sd
            self._failed.discard(path)
        return sd

    def cached(self, path: str) -> SampleData | None:
        with self._lock:
            return self._cache.get(path)
