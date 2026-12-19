"""Synthesised factory drum kit — no sample files needed, generated in a few ms."""

from functools import lru_cache

import numpy as np

from grooveborn.audio import dsp


def _t(sr: int, seconds: float) -> np.ndarray:
    return np.arange(int(sr * seconds), dtype=np.float64) / sr


def _noise(n: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).uniform(-1.0, 1.0, n)


def _filt(kind: str, x: np.ndarray, f: float, sr: int, q: float = 0.707) -> np.ndarray:
    b, a = dsp.biquad(kind, f, sr, q)
    y, _ = dsp.lfilter(b, a, x, np.zeros(2))
    return y


def kick(sr: int) -> np.ndarray:
    t = _t(sr, 0.55)
    freq = 45 + 110 * np.exp(-t * 28)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    body = np.sin(phase) * np.exp(-t * 6.5)
    click = _filt("highpass", _noise(len(t), 1), 3000, sr) * np.exp(-t * 180) * 0.25
    return np.tanh(1.6 * (body + click))


def snare(sr: int) -> np.ndarray:
    t = _t(sr, 0.35)
    tone = (np.sin(2 * np.pi * 185 * t) + 0.5 * np.sin(2 * np.pi * 330 * t)) * np.exp(-t * 22)
    noise = _filt("bandpass", _noise(len(t), 2), 4200, sr, 0.6) * np.exp(-t * 14)
    return np.tanh(1.3 * (0.55 * tone + 1.1 * noise))


def clap(sr: int) -> np.ndarray:
    t = _t(sr, 0.4)
    n = _filt("bandpass", _noise(len(t), 3), 1300, sr, 1.1)
    env = np.zeros_like(t)
    for d in (0.0, 0.011, 0.023):
        m = t >= d
        env[m] += np.exp(-(t[m] - d) * 110) * (t[m] < d + 0.012)
    env += np.where(t >= 0.03, np.exp(-(t - 0.03) * 13), 0) * 0.8
    return np.tanh(2.2 * n * env)


def hat(sr: int, decay: float, seed: int) -> np.ndarray:
    t = _t(sr, decay * 5)
    metal = sum(np.sign(np.sin(2 * np.pi * f * t)) for f in (205.3, 304.4, 369.6, 522.7, 540, 800))
    x = 0.6 * _noise(len(t), seed) + 0.25 * metal / 6
    x = _filt("highpass", x, 7000, sr, 0.9)
    return np.tanh(2.0 * x * np.exp(-t / decay))


def tom(sr: int, f0: float) -> np.ndarray:
    t = _t(sr, 0.6)
    freq = f0 * (1 + 0.6 * np.exp(-t * 18))
    body = np.sin(2 * np.pi * np.cumsum(freq) / sr) * np.exp(-t * 7)
    return np.tanh(1.4 * body)


def crash(sr: int) -> np.ndarray:
    t = _t(sr, 2.2)
    x = _filt("highpass", _noise(len(t), 9), 4500, sr, 0.5)
    x += 0.3 * _filt("bandpass", _noise(len(t), 10), 9000, sr, 2.0)
    return 0.8 * x * np.exp(-t * 2.2) * (1 - np.exp(-t * 400))


@lru_cache(maxsize=4)
def factory_kit(sr: int) -> tuple[np.ndarray, ...]:
    """8 stereo float32 buffers in DRUM_PADS order."""
    sounds = [kick(sr), snare(sr), clap(sr), hat(sr, 0.045, 4), hat(sr, 0.32, 5),
              tom(sr, 95), tom(sr, 165), crash(sr)]
    out = []
    for s in sounds:
        s = s / max(1e-6, np.max(np.abs(s))) * 0.9
        buf = np.repeat(s[:, None], 2, axis=1).astype(np.float32)
        buf.flags.writeable = False
        out.append(buf)
    return tuple(out)
