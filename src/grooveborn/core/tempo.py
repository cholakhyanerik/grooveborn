"""Tempo map: converts between beats and seconds with tempo automation.

The tempo is ``bpm`` when there are no points. With points ``[(beat, bpm), ...]``
the tempo is constant before the first point, changes linearly (a ramp)
between points and stays constant after the last point. Conversions are exact:
for a linear ramp bpm(t) = a + k·t the time is ∫60/bpm = 60/k · ln(1 + k·t/a).
"""

from functools import lru_cache

import numpy as np

MIN_BPM, MAX_BPM = 20.0, 400.0
_EPS = 1e-9


class TempoMap:
    __slots__ = ("bpm", "points", "_b", "_a", "_k", "_s", "constant")

    def __init__(self, bpm: float, points=()) -> None:
        self.bpm = float(bpm)
        pts = sorted((max(0.0, float(b)), min(MAX_BPM, max(MIN_BPM, float(v)))) for b, v in points)
        self.points = tuple(pts)
        self.constant = not pts
        if self.constant:
            pts = [(0.0, self.bpm)]
        # segment starts (beats), start tempo, slope (bpm per beat), start time (s)
        b, a, k = [0.0], [pts[0][1]], [0.0]
        for (b0, v0), (b1, v1) in zip(pts, pts[1:], strict=False):
            if b1 - b0 > _EPS:
                b.append(b0)
                a.append(v0)
                k.append((v1 - v0) / (b1 - b0))
        b.append(pts[-1][0])
        a.append(pts[-1][1])
        k.append(0.0)
        if b[1] == 0.0 and len(b) > 1:  # first point at beat 0: drop the empty leading segment
            b, a, k = b[1:], a[1:], k[1:]
        self._b = np.array(b)
        self._a = np.array(a)
        self._k = np.array(k)
        s = [0.0]
        for i in range(len(b) - 1):
            s.append(s[-1] + self._seg_seconds(a[i], k[i], b[i + 1] - b[i]))
        self._s = np.array(s)

    @staticmethod
    def _seg_seconds(a: float, k: float, t: float) -> float:
        if abs(k) < _EPS:
            return 60.0 * t / a
        return 60.0 / k * np.log1p(k * t / a)

    # ---- conversions (scalars or numpy arrays) ---------------------------------------
    def seconds(self, beats):
        x = np.asarray(beats, dtype=np.float64)
        if self.constant:
            out = x * (60.0 / self.bpm)
        else:
            i = np.clip(np.searchsorted(self._b, x, side="right") - 1, 0, len(self._b) - 1)
            t = x - self._b[i]
            a, k = self._a[i], self._k[i]
            safe_k = np.where(np.abs(k) < _EPS, 1.0, k)
            ramp = 60.0 / safe_k * np.log1p(np.maximum(safe_k * t / a, -0.999999))
            out = self._s[i] + np.where(np.abs(k) < _EPS, 60.0 * t / a, ramp)
        return float(out) if np.ndim(out) == 0 else out

    def beats(self, seconds):
        x = np.asarray(seconds, dtype=np.float64)
        if self.constant:
            out = x * (self.bpm / 60.0)
        else:
            i = np.clip(np.searchsorted(self._s, x, side="right") - 1, 0, len(self._s) - 1)
            ds = x - self._s[i]
            a, k = self._a[i], self._k[i]
            safe_k = np.where(np.abs(k) < _EPS, 1.0, k)
            ramp = a * np.expm1(safe_k * ds / 60.0) / safe_k
            out = self._b[i] + np.where(np.abs(k) < _EPS, a * ds / 60.0, ramp)
        return float(out) if np.ndim(out) == 0 else out

    def bpm_at(self, beat: float) -> float:
        if self.constant:
            return self.bpm
        i = int(np.clip(np.searchsorted(self._b, beat, side="right") - 1, 0, len(self._b) - 1))
        return float(self._a[i] + self._k[i] * (beat - self._b[i]))


@lru_cache(maxsize=64)
def tempo_map(bpm: float, points: tuple) -> TempoMap:
    return TempoMap(bpm, points)
