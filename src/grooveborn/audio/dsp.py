"""Small DSP toolkit (vectorised with numpy/scipy; no per-sample Python loops)."""

import math
from fractions import Fraction

import numpy as np
lazy import scipy.signal as sps  # heavy import, only needed once audio runs


def db_to_lin(db: float) -> float:
    return 0.0 if db <= -90 else 10.0 ** (db / 20.0)


def lin_to_db(v: float) -> float:
    return 20.0 * math.log10(v) if v > 1e-9 else -180.0


def balance(pan: float) -> tuple[float, float]:
    """Stereo balance law: centre = unity on both sides, sides fade with a cosine."""
    pan = max(-1.0, min(1.0, pan))
    left = 1.0 if pan <= 0 else math.cos(pan * math.pi / 2)
    right = 1.0 if pan >= 0 else math.cos(-pan * math.pi / 2)
    return left, right


def biquad(kind: str, freq: float, sr: float, q: float = 0.7071, gain_db: float = 0.0):
    """RBJ cookbook biquad. Returns (b, a) normalised so a[0] == 1."""
    freq = min(max(freq, 10.0), sr * 0.49)
    w0 = 2 * math.pi * freq / sr
    cw, sw = math.cos(w0), math.sin(w0)
    q = max(q, 0.05)
    alpha = sw / (2 * q)
    A = 10 ** (gain_db / 40)
    if kind == "lowpass":
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "highpass":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "bandpass":
        b = [alpha, 0.0, -alpha]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "peak":
        b = [1 + alpha * A, -2 * cw, 1 - alpha * A]
        a = [1 + alpha / A, -2 * cw, 1 - alpha / A]
    elif kind in ("lowshelf", "highshelf"):
        sq = 2 * math.sqrt(A) * alpha
        if kind == "lowshelf":
            b = [A * ((A + 1) - (A - 1) * cw + sq), 2 * A * ((A - 1) - (A + 1) * cw),
                 A * ((A + 1) - (A - 1) * cw - sq)]
            a = [(A + 1) + (A - 1) * cw + sq, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - sq]
        else:
            b = [A * ((A + 1) + (A - 1) * cw + sq), -2 * A * ((A - 1) + (A + 1) * cw),
                 A * ((A + 1) + (A - 1) * cw - sq)]
            a = [(A + 1) - (A - 1) * cw + sq, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - sq]
    else:
        raise ValueError(kind)
    a0 = a[0]
    return np.array([x / a0 for x in b]), np.array([1.0, a[1] / a0, a[2] / a0])


FILTER_KINDS = ("lowpass", "highpass", "bandpass")


def lfilter(b, a, x, zi):
    """scipy.signal.lfilter along axis 0 with state; returns (y, zf)."""
    return sps.lfilter(b, a, x, axis=0, zi=zi)


def lfilter_rows(b, a, x, zi):
    """lfilter along axis 1 (one filter per row) with state."""
    return sps.lfilter(b, a, x, axis=1, zi=zi)


def sosfilt(sos, x, zi):
    return sps.sosfilt(sos, x, axis=0, zi=zi)


def onepole_lp(x: np.ndarray, coef: float, state: np.ndarray):
    """y[n] = (1-c)·x[n] + c·y[n-1] along axis 0; state has shape (1, channels)."""
    return sps.lfilter([1.0 - coef], [1.0, -coef], x, axis=0, zi=state)


def load() -> None:
    """Import scipy.signal now: at its first use, in the audio callback, the sound would stop for about a second."""
    onepole_lp(np.zeros((1, 2)), 0.0, np.zeros((1, 2)))


MAX_RESAMPLE_TERM = 4096  # 768 kHz -> 44.1 kHz is 2560/147: every standard pair of rates stays exact


def resample_ratio(sr_from: int, sr_to: int) -> tuple[int, int]:
    """(up, down) for resample_poly, both about MAX_RESAMPLE_TERM at most: its filter grows with them, so an odd
    rate (47 999 Hz, or a crafted 1 000 003 Hz) uses the nearest small ratio, a pitch error far below hearing."""
    exact = Fraction(int(sr_to), int(sr_from))
    if max(exact.numerator, exact.denominator) <= MAX_RESAMPLE_TERM:
        return exact.numerator, exact.denominator
    big = max(exact, 1 / exact)
    if big > MAX_RESAMPLE_TERM:
        raise ValueError(f"can't resample {sr_from} Hz to {sr_to} Hz")
    near = big.limit_denominator(max(1, int(MAX_RESAMPLE_TERM / big)))
    return (near.numerator, near.denominator) if exact >= 1 else (near.denominator, near.numerator)


def resample(data: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if sr_from == sr_to or len(data) == 0:
        return data
    up, down = resample_ratio(sr_from, sr_to)
    return sps.resample_poly(data, up, down, axis=0).astype(np.float32)


def peaks(mono: np.ndarray, step: int = 256) -> np.ndarray:
    """(n_blocks, 2) min/max envelope used to draw waveforms quickly."""
    n = len(mono) // step * step
    if n == 0:
        return np.zeros((1, 2), np.float32)
    blocks = mono[:n].reshape(-1, step)
    out = np.empty((blocks.shape[0], 2), np.float32)
    out[:, 0] = blocks.min(axis=1)
    out[:, 1] = blocks.max(axis=1)
    return out
