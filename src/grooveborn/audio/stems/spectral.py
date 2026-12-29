"""Between sound and what the network sees: spectrograms at 44.1 kHz, and a mel spectrogram at 24 kHz."""

import math
from functools import cache

import numpy as np

from grooveborn.audio.stems.layers import F32

RATE, FFT, HOP = 44_100, 2048, 441  # of the separator
BINS = FFT // 2 + 1
MEL_RATE, MEL_FFT, MEL_HOP, MELS = 24_000, 1024, 240, 128  # of the encoder
MEL_MEAN, MEL_STD = -4.089994845986366, 2.0242277159094813  # of the songs it learned from
UP, DOWN, CROSSINGS, ROLL_OFF = 80, 147, 6, 0.99  # 44.1 to 24 kHz with a windowed sinc


@cache
def hann(size: int) -> np.ndarray:
    return (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(size) / size)).astype(F32)


def frames_of(x: np.ndarray, size: int, hop: int) -> np.ndarray:
    return np.lib.stride_tricks.sliding_window_view(x, size)[::hop]


def spectrum(channel: np.ndarray) -> np.ndarray:
    """(samples) -> complex (frames, bins)"""
    padded = np.pad(channel, FFT // 2, mode="reflect")
    return np.fft.rfft(frames_of(padded, FFT, HOP) * hann(FFT))


@cache
def _overlap(frames: int) -> np.ndarray:
    total = np.zeros((frames - 1) * HOP + FFT, F32)
    for i in range(frames):
        total[i * HOP:i * HOP + FFT] += hann(FFT) ** 2
    return total


def sound(spec: np.ndarray, out: np.ndarray) -> None:
    """The way back from `spectrum()`, into `out` (samples)."""
    pieces = np.fft.irfft(spec, FFT) * hann(FFT)
    total = np.zeros((len(spec) - 1) * HOP + FFT, F32)
    for i, piece in enumerate(pieces):
        total[i * HOP:i * HOP + FFT] += piece
    inside = slice(FFT // 2, FFT // 2 + len(out))
    np.divide(total[inside], _overlap(len(spec))[inside], out=out)


@cache
def _sinc() -> tuple[np.ndarray, int]:
    base = UP * ROLL_OFF
    width = math.ceil(CROSSINGS * DOWN / base)
    t = (np.arange(0, -UP, -1)[:, None] / UP + np.arange(-width, width + DOWN) / DOWN) * base
    t = np.clip(t, -CROSSINGS, CROSSINGS)
    return (np.sinc(t) * np.cos(t * np.pi / CROSSINGS / 2) ** 2 * base / DOWN).T.astype(F32), width


@cache
def _mel_filters() -> np.ndarray:
    """(bins, MELS): triangles on Slaney's mel scale (linear up to 1 kHz), each with the same area."""
    step = math.log(6.4) / 27
    mel = np.linspace(0, 15 + math.log(MEL_RATE / 2 / 1000) / step, MELS + 2)
    hz = np.where(mel < 15, mel * 200 / 3, 1000 * np.exp(step * (mel - 15)))
    bins = np.linspace(0, MEL_RATE / 2, MEL_FFT // 2 + 1)[:, None]
    rising, falling = (bins - hz[:-2]) / np.diff(hz)[:-1], (hz[2:] - bins) / np.diff(hz)[1:]
    return (np.maximum(0, np.minimum(rising, falling)) * 2 / (hz[2:] - hz[:-2])).astype(F32)


def mel_spectrogram(mono: np.ndarray) -> np.ndarray:
    """(samples at RATE) -> (frames, MELS) as the encoder wants it"""
    kernel, width = _sinc()
    low = (frames_of(np.pad(mono, (width, width + DOWN)), len(kernel), DOWN) @ kernel).ravel()
    low = low[:math.ceil(len(mono) * UP / DOWN)]
    spec = np.fft.rfft(frames_of(np.pad(low, (MEL_FFT - MEL_HOP) // 2, mode="reflect"), MEL_FFT, MEL_HOP) * hann(MEL_FFT))
    size = np.sqrt(spec.real**2 + spec.imag**2 + F32(1e-9))
    mel = np.log(np.maximum(size @ _mel_filters(), F32(1e-5)))
    return ((mel - MEL_MEAN) / MEL_STD).astype(F32)
