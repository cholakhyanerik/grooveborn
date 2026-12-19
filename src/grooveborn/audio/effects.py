"""Built-in audio effects. All take/return float64 arrays shaped (frames, 2)."""

import math

import numpy as np

from grooveborn.audio import dsp
from grooveborn.core.devices import DELAY_BEATS, SPECS


class Effect:
    kind = ""

    def __init__(self, sr: int, params: dict[str, float]) -> None:
        self.sr = sr
        self.bpm = 120.0
        self.p = SPECS[self.kind].defaults()
        self.p.update(params)
        self.dirty = True
        self.reset()

    def reset(self) -> None: ...

    def set_params(self, params: dict[str, float]) -> None:
        for k, v in params.items():
            if self.p.get(k) != v:
                self.p[k] = v
                self.dirty = True

    def set_param(self, pid: str, value: float) -> None:
        if self.p.get(pid) != value:
            self.p[pid] = value
            self.dirty = True

    def set_tempo(self, bpm: float) -> None:
        if bpm != self.bpm:
            self.bpm = bpm
            self.dirty = True

    def process(self, x: np.ndarray) -> np.ndarray:
        return x


class EQ3(Effect):
    kind = "eq3"

    def reset(self) -> None:
        self.zi = np.zeros((3, 2, 2))
        self.sos = None

    def _design(self) -> None:
        p, sr = self.p, self.sr
        rows = []
        for kind, f, q, g in (("lowshelf", p["low_freq"], 0.707, p["low_gain"]),
                              ("peak", p["mid_freq"], p["mid_q"], p["mid_gain"]),
                              ("highshelf", p["high_freq"], 0.707, p["high_gain"])):
            b, a = dsp.biquad(kind, f, sr, q, g)
            rows.append(np.concatenate([b, a]))
        self.sos = np.array(rows)
        self.flat = all(abs(p[k]) < 0.01 for k in ("low_gain", "mid_gain", "high_gain"))
        self.dirty = False

    def process(self, x):
        if self.dirty:
            self._design()
        if self.flat:
            return x
        y, self.zi = dsp.sosfilt(self.sos, x, self.zi)
        return y


class Filter(Effect):
    kind = "filter"

    def reset(self) -> None:
        self.zi = np.zeros((2, 2))

    def process(self, x):
        if self.dirty:
            self.b, self.a = dsp.biquad(dsp.FILTER_KINDS[int(self.p["type"]) % 3], self.p["cutoff"],
                                        self.sr, self.p["reso"])
            self.dirty = False
        y, self.zi = dsp.lfilter(self.b, self.a, x, self.zi)
        mix = self.p["mix"]
        return y if mix >= 0.999 else x * (1 - mix) + y * mix


class Compressor(Effect):
    kind = "comp"
    CHUNK = 32

    def reset(self) -> None:
        self.env = 0.0
        self.last_gain = 1.0
        self.gr_db = 0.0

    def _gain_curve(self, level: np.ndarray, thr: float, ratio: float, att_ms: float, rel_ms: float,
                    makeup: float, instant_attack: bool = False) -> np.ndarray:
        n, c = len(level), self.CHUNK
        nb = -(-n // c)
        padded = np.zeros(nb * c)
        padded[:n] = level
        peaks = padded.reshape(nb, c).max(axis=1)
        att = 0.0 if instant_attack else math.exp(-c / max(1e-3, att_ms * self.sr / 1000))
        rel = math.exp(-c / max(1e-3, rel_ms * self.sr / 1000))
        slope = 1.0 - 1.0 / ratio if ratio < 100 else 1.0
        env = self.env
        gains = np.empty(nb)
        for i, pk in enumerate(peaks.tolist()):
            k = att if pk > env else rel
            env = k * env + (1.0 - k) * pk
            over = 20.0 * math.log10(env + 1e-12) - thr
            gains[i] = 10.0 ** (((-over * slope) if over > 0 else 0.0) / 20.0 + makeup / 20.0)
        self.env = env
        self.gr_db = 20.0 * math.log10(max(1e-9, gains[-1])) - makeup
        xs = np.concatenate(([-1.0], np.arange(nb) * c + (c - 1)))
        g = np.interp(np.arange(n), xs, np.concatenate(([self.last_gain], gains)))
        self.last_gain = float(gains[-1])
        return g

    def process(self, x):
        p = self.p
        level = np.max(np.abs(x), axis=1)
        g = self._gain_curve(level, p["threshold"], p["ratio"], p["attack"], p["release"], p["makeup"])
        return x * g[:, None]


class Limiter(Compressor):
    kind = "limiter"
    CHUNK = 16

    def process(self, x):
        p = self.p
        x = x * dsp.db_to_lin(p["drive"])
        ceil = dsp.db_to_lin(p["ceiling"])
        level = np.max(np.abs(x), axis=1)
        g = self._gain_curve(level, p["ceiling"], 1000.0, 0.0, p["release"], 0.0, instant_attack=True)
        return np.clip(x * g[:, None], -ceil, ceil)


class Delay(Effect):
    kind = "delay"
    MAX_SECONDS = 12.0

    def reset(self) -> None:
        self.L = int(self.sr * self.MAX_SECONDS)
        self.buf = np.zeros((self.L, 2))
        self.w = 0
        self.dz = np.zeros((1, 2))

    def process(self, x):
        p = self.p
        beats = DELAY_BEATS[int(p["time"]) % len(DELAY_BEATS)]
        D = int(min(self.L - 1, max(1, beats * 60.0 / self.bpm * self.sr)))
        fb, mix = p["feedback"], p["mix"]
        coef = math.exp(-2 * math.pi * p["damp"] / self.sr)
        pingpong = p["pingpong"] >= 0.5
        n = len(x)
        wet = np.empty_like(x)
        i = 0
        while i < n:
            m = min(n - i, D)
            ridx = (self.w - D + np.arange(m)) % self.L
            widx = (self.w + np.arange(m)) % self.L
            delayed, self.dz = dsp.onepole_lp(self.buf[ridx], coef, self.dz)
            seg = x[i:i + m]
            if pingpong:
                mono = (seg[:, 0] + seg[:, 1]) * 0.5
                self.buf[widx, 0] = mono + fb * delayed[:, 1]
                self.buf[widx, 1] = fb * delayed[:, 0]
            else:
                self.buf[widx] = seg + fb * delayed
            wet[i:i + m] = delayed
            self.w = (self.w + m) % self.L
            i += m
        return x * (1.0 - mix) + wet * mix


class Reverb(Effect):
    """Freeverb, vectorised across its 16 comb and 8 all-pass filters."""

    kind = "reverb"
    COMBS = (1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617)
    ALLPASS = (556, 441, 341, 225)
    SPREAD = 23

    def reset(self) -> None:
        s = self.sr / 44100.0
        lens = [int((c + self.SPREAD * ch) * s) for ch in (0, 1) for c in self.COMBS]
        self.c_len = np.array(lens)
        self.c_off = np.concatenate(([0], np.cumsum(self.c_len)[:-1]))
        self.c_buf = np.zeros(int(self.c_len.sum()))
        self.c_idx = np.zeros(16, dtype=np.int64)
        self.c_zi = np.zeros((16, 1))
        self.a_len = [np.array([int((a + self.SPREAD * ch) * s) for ch in (0, 1)]) for a in self.ALLPASS]
        self.a_buf = [np.zeros((2, int(al.max()))) for al in self.a_len]
        self.a_idx = [np.zeros(2, dtype=np.int64) for _ in self.ALLPASS]
        self.chunk = int(min(min(al) for al in self.a_len))

    def process(self, x):
        p = self.p
        mix = p["mix"]
        if mix <= 0.001:
            return x
        fb = p["size"] * 0.28 + 0.7
        damp = p["damping"] * 0.4
        width = p["width"]
        wet1, wet2 = width / 2 + 0.5, (1 - width) / 2
        inp = (x[:, 0] + x[:, 1]) * 0.015
        n = len(x)
        outs = np.empty((2, n))
        for c0 in range(0, n, self.chunk):
            seg = inp[c0:c0 + self.chunk]
            m = len(seg)
            ar = np.arange(m)
            pos = self.c_off[:, None] + (self.c_idx[:, None] + ar[None, :]) % self.c_len[:, None]
            read = self.c_buf[pos]  # (16, m)
            filt, self.c_zi = dsp.lfilter_rows([1.0 - damp], [1.0, -damp], read, self.c_zi)
            self.c_buf[pos] = seg[None, :] + filt * fb
            self.c_idx = (self.c_idx + m) % self.c_len
            acc = np.stack([read[:8].sum(axis=0), read[8:].sum(axis=0)])  # (2, m)
            for k in range(len(self.ALLPASS)):
                al, buf = self.a_len[k], self.a_buf[k]
                apos = (self.a_idx[k][:, None] + ar[None, :]) % al[:, None]
                bufout = buf[[[0], [1]], apos]
                buf[[[0], [1]], apos] = acc + bufout * 0.5
                acc = bufout - acc
                self.a_idx[k] = (self.a_idx[k] + m) % al
            outs[:, c0:c0 + m] = acc
        wl = outs[0] * wet1 + outs[1] * wet2
        wr = outs[1] * wet1 + outs[0] * wet2
        wet = np.stack([wl, wr], axis=1) * 3.0
        return x * (1.0 - mix) + wet * mix


class Distortion(Effect):
    kind = "dist"

    def reset(self) -> None:
        self.z = np.zeros((1, 2))

    def process(self, x):
        p = self.p
        drive = dsp.db_to_lin(p["drive"])
        y = np.tanh(x * drive)
        coef = math.exp(-2 * math.pi * p["tone"] / self.sr)
        y, self.z = dsp.onepole_lp(y, coef, self.z)
        y *= dsp.db_to_lin(p["output"])
        mix = p["mix"]
        return y if mix >= 0.999 else x * (1 - mix) + y * mix


class Chorus(Effect):
    kind = "chorus"
    L = 1 << 15

    def reset(self) -> None:
        self.buf = np.zeros((self.L, 2))
        self.w = 0
        self.phase = 0.0

    def process(self, x):
        p = self.p
        n = len(x)
        widx = (self.w + np.arange(n)) % self.L
        self.buf[widx] = x
        t = self.phase + p["rate"] * np.arange(n) / self.sr
        base = 0.007 * self.sr
        depth = p["depth"] / 1000.0 * self.sr
        out = np.empty_like(x)
        for ch, off in ((0, 0.0), (1, 0.25)):
            d = base + depth * 0.5 * (1.0 + np.sin(2 * np.pi * (t + off)))
            pos = (self.w + np.arange(n) - d) % self.L
            i0 = pos.astype(np.int64)
            f = pos - i0
            out[:, ch] = self.buf[i0, ch] * (1 - f) + self.buf[(i0 + 1) % self.L, ch] * f
        self.phase = (self.phase + p["rate"] * n / self.sr) % 1.0
        self.w = (self.w + n) % self.L
        mix = p["mix"]
        return x * (1 - mix * 0.5) + out * mix


class Utility(Effect):
    kind = "utility"

    def process(self, x):
        p = self.p
        g = dsp.db_to_lin(p["gain"])
        if p["mono"] >= 0.5:
            m = (x[:, 0] + x[:, 1]) * 0.5 * g
            return np.stack([m, m], axis=1)
        w = p["width"]
        if abs(w - 1.0) < 1e-3:
            return x * g
        mid = (x[:, 0] + x[:, 1]) * 0.5
        side = (x[:, 0] - x[:, 1]) * 0.5 * w
        return np.stack([mid + side, mid - side], axis=1) * g


EFFECT_CLASSES: dict[str, type[Effect]] = {
    c.kind: c for c in (EQ3, Filter, Compressor, Limiter, Delay, Reverb, Distortion, Chorus, Utility)
}


def create_effect(kind: str, sr: int, params: dict[str, float]) -> Effect:
    return EFFECT_CLASSES[kind](sr, params)
