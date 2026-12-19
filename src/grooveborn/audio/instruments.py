"""Built-in instruments: Grooveborn Synth, Grooveborn Drums, Grooveborn Sampler.

All rendering is vectorised per voice and per block. Events inside a block are
sample-accurate: the block is split at each event offset.
"""

import math

import numpy as np

from grooveborn.audio import dsp
from grooveborn.audio.drumgen import factory_kit
from grooveborn.audio.samples import SampleStore
from grooveborn.core.devices import DRUM_PADS, SPECS
from grooveborn.core.model import Device, Sample

NOTE_ON, NOTE_OFF, ALL_OFF, KILL = 1, 0, 2, 3
CONTROL = 128  # filter coefficient update interval (samples)
MAX_VOICES = 24
_RNG = np.random.default_rng(7)


def midi_hz(pitch: float) -> float:
    return 440.0 * 2.0 ** ((pitch - 69.0) / 12.0)


class Instrument:
    kind = ""

    def __init__(self, sr: int, device: Device, store: SampleStore, samples: dict[str, Sample]) -> None:
        self.sr = sr
        self.store = store
        self.p = SPECS[device.kind].defaults()
        self.voices: list = []
        self.update(device, samples)

    def update(self, device: Device, samples: dict[str, Sample]) -> None:
        self.p.update(device.params)

    def set_param(self, pid: str, value: float) -> None:
        self.p[pid] = value

    def set_params(self, params: dict[str, float]) -> None:
        self.p.update(params)

    @property
    def active(self) -> bool:
        return bool(self.voices)

    def note_on(self, key, pitch: int, vel: float) -> None: ...

    def note_off(self, key) -> None: ...

    def release_all(self) -> None:
        for k in [v.key for v in self.voices]:
            self.note_off(k)

    def kill_all(self) -> None:
        self.voices.clear()

    def render(self, n: int) -> np.ndarray:
        raise NotImplementedError

    def process(self, n: int, events: list) -> np.ndarray | None:
        """events: [(offset, type, key, pitch, velocity)] sorted by offset."""
        if not events and not self.voices:
            return None
        out = np.zeros((n, 2))
        pos = 0
        for off, typ, key, pitch, vel in events:
            off = min(max(off, 0), n)
            if off > pos and self.voices:
                out[pos:off] += self.render(off - pos)
            pos = max(pos, off)
            if typ == NOTE_ON:
                self.note_on(key, pitch, vel)
            elif typ == NOTE_OFF:
                self.note_off(key)
            elif typ == ALL_OFF:
                self.release_all()
            elif typ == KILL:
                self.kill_all()
        if pos < n and self.voices:
            out[pos:] += self.render(n - pos)
        return out


# ---- synth ----------------------------------------------------------------------

def _polyblep(t: np.ndarray, dt: float) -> np.ndarray:
    r = np.zeros_like(t)
    if dt <= 0:
        return r
    m = t < dt
    x = t[m] / dt
    r[m] = x + x - x * x - 1.0
    m = t > 1.0 - dt
    x = (t[m] - 1.0) / dt
    r[m] = x * x + x + x + 1.0
    return r


def oscillator(wave: int, phase0: float, inc: float, n: int) -> tuple[np.ndarray, float]:
    ph = (phase0 + inc * np.arange(n)) % 1.0
    new_phase = (phase0 + inc * n) % 1.0
    if wave == 0:
        y = np.sin(2 * np.pi * ph)
    elif wave == 1:
        y = 2.0 * ph - 1.0 - _polyblep(ph, inc)
    elif wave == 2:
        y = np.where(ph < 0.5, 1.0, -1.0) + _polyblep(ph, inc) - _polyblep((ph + 0.5) % 1.0, inc)
    elif wave == 3:
        y = 4.0 * np.abs(ph - 0.5) - 1.0
    else:
        y = _RNG.uniform(-1.0, 1.0, n)
    return y, new_phase


def envelope(t: np.ndarray, a: float, d: float, s: float, rel_at: float, r: float) -> np.ndarray:
    """ADSR on a time array (seconds since note-on). rel_at < 0 means not released.

    Computed in the sqrt domain and squared, which gives natural exponential-like
    curves while sustain stays exactly at `s`.
    """
    a, d, r = max(a, 1e-4), max(d, 1e-4), max(r, 1e-4)
    ss = math.sqrt(max(0.0, min(1.0, s)))
    e = np.interp(t, (0.0, a, a + d), (0.0, 1.0, ss))
    if rel_at >= 0:
        level = float(np.interp(rel_at, (0.0, a, a + d), (0.0, 1.0, ss)))
        m = t >= rel_at
        if m.any():
            e[m] = level * np.clip(1.0 - (t[m] - rel_at) / r, 0.0, 1.0)
    return e * e


class _SynthVoice:
    __slots__ = ("key", "pitch", "vel", "ph1", "ph2", "t", "rel_at", "zi", "r_fast")

    def __init__(self, key, pitch: int, vel: float) -> None:
        self.key, self.pitch, self.vel = key, pitch, vel
        self.ph1 = float(_RNG.random())
        self.ph2 = float(_RNG.random())
        self.t = 0
        self.rel_at = -1.0
        self.zi = np.zeros(2)
        self.r_fast = 0.0


class Synth(Instrument):
    kind = "synth"

    def note_on(self, key, pitch: int, vel: float) -> None:
        if len(self.voices) >= MAX_VOICES:
            oldest = self.voices[0]
            oldest.rel_at = oldest.t / self.sr if oldest.rel_at < 0 else oldest.rel_at
            oldest.r_fast = 0.004
            if len(self.voices) >= MAX_VOICES + 4:
                self.voices.pop(0)
        self.voices.append(_SynthVoice(key, pitch, vel))

    def note_off(self, key) -> None:
        for v in self.voices:
            if v.key == key and v.rel_at < 0:
                v.rel_at = v.t / self.sr

    def render(self, n: int) -> np.ndarray:
        p, sr = self.p, self.sr
        w1, w2 = int(p["osc1_wave"]), int(p["osc2_wave"])
        detune = 2.0 ** ((p["osc2_semi"] + p["osc2_fine"] / 100.0) / 12.0)
        mix = p["osc_mix"]
        ftype = dsp.FILTER_KINDS[int(p["flt_type"]) % 3]
        cutoff, reso, famt = p["cutoff"], p["reso"], p["flt_env"]
        bypass_filter = ftype == "lowpass" and cutoff >= 19000 and famt <= 0.01
        ts = np.arange(n) / sr
        acc = np.zeros(n)
        keep = []
        for v in self.voices:
            f1 = midi_hz(v.pitch)
            o1, v.ph1 = oscillator(w1, v.ph1, f1 / sr, n)
            o2, v.ph2 = oscillator(w2, v.ph2, f1 * detune / sr, n)
            x = (1.0 - mix) * o1 + mix * o2
            t = v.t / sr + ts
            r = v.r_fast or p["amp_r"]
            amp = envelope(t, p["amp_a"], p["amp_d"], p["amp_s"], v.rel_at, r)
            if not bypass_filter:
                y = np.empty(n)
                fenv = envelope(t[::CONTROL], p["flt_a"], p["flt_d"], p["flt_s"], v.rel_at, p["flt_r"]) if famt > 0.01 else None
                for ci, c0 in enumerate(range(0, n, CONTROL)):
                    c1 = min(n, c0 + CONTROL)
                    fc = cutoff * (2.0 ** (famt * fenv[ci]) if fenv is not None else 1.0)
                    b, a = dsp.biquad(ftype, fc, sr, reso)
                    y[c0:c1], v.zi = dsp.lfilter(b, a, x[c0:c1], v.zi)
                x = y
            acc += x * amp * (0.25 + 0.75 * v.vel)
            v.t += n
            if not (v.rel_at >= 0 and v.t / sr - v.rel_at > r):
                keep.append(v)
        self.voices = keep
        acc *= dsp.db_to_lin(p["gain"]) * 0.5
        return np.repeat(acc[:, None], 2, axis=1)


# ---- sample playback helpers ------------------------------------------------------

def _play(buf: np.ndarray, pos: float, rate: float, n: int) -> tuple[np.ndarray, int]:
    """Read n frames from buf starting at fractional pos with playback rate.
    Returns (frames (m,2), m) where m <= n (shorter when the sample ends)."""
    length = len(buf)
    if rate == 1.0 and pos == int(pos):
        i = int(pos)
        seg = buf[i:i + n]
        return seg.astype(np.float64), len(seg)
    p = pos + rate * np.arange(n)
    m = int(np.searchsorted(p, length - 1.0))
    if m <= 0:
        return np.zeros((0, 2)), 0
    p = p[:m]
    i0 = p.astype(np.int64)
    f = (p - i0)[:, None]
    seg = buf[i0] * (1.0 - f) + buf[np.minimum(i0 + 1, length - 1)] * f
    return seg, m


class _OneShot:
    __slots__ = ("key", "buf", "pos", "rate", "gl", "gr", "fade", "fade_len", "decay_len", "t", "pad")

    def __init__(self, key, buf, rate, gl, gr, decay_len, pad=-1) -> None:
        self.key, self.buf, self.rate, self.gl, self.gr = key, buf, rate, gl, gr
        self.pos = 0.0
        self.fade = 0  # samples left in a choke fade
        self.fade_len = 0  # > 0 once a choke fade started
        self.decay_len = decay_len  # samples until silent (<= 0: natural length)
        self.t = 0
        self.pad = pad


class Drums(Instrument):
    kind = "drums"
    PAD_FOR_NOTE = {note: i for i, (_k, note) in enumerate(DRUM_PADS)}

    def __init__(self, sr, device, store, samples) -> None:
        self.factory = factory_kit(sr)
        self.pads: list[np.ndarray] = list(self.factory)
        super().__init__(sr, device, store, samples)

    def update(self, device: Device, samples: dict[str, Sample]) -> None:
        super().update(device, samples)
        for i in range(len(DRUM_PADS)):
            sid = device.data.get(f"pad{i}")
            sd = self.store.load(samples[sid].path) if sid and sid in samples else None
            self.pads[i] = sd.frames if sd is not None else self.factory[i]

    def pad_for(self, pitch: int) -> int:
        i = self.PAD_FOR_NOTE.get(pitch)
        return i if i is not None else (pitch - 36) % len(DRUM_PADS)

    def note_on(self, key, pitch: int, vel: float) -> None:
        i = self.pad_for(pitch)
        p = self.p
        if i == 3:  # closed hat chokes open hat
            for v in self.voices:
                if v.pad == 4 and v.fade_len == 0:
                    v.fade = v.fade_len = int(self.sr * 0.01)
        gl, gr = dsp.balance(p[f"pan{i}"])
        g = dsp.db_to_lin(p[f"vol{i}"]) * (0.2 + 0.8 * vel)
        buf = self.pads[i]
        rate = 2.0 ** (p[f"tune{i}"] / 12.0)
        decay = p[f"decay{i}"]
        decay_len = int(len(buf) / rate * decay) if decay < 0.999 else 0
        self.voices.append(_OneShot(key, buf, rate, g * gl, g * gr, decay_len, i))
        if len(self.voices) > 48:
            self.voices.pop(0)

    def note_off(self, key) -> None:  # one-shots ignore note-off
        pass

    def release_all(self) -> None:
        pass

    def render(self, n: int) -> np.ndarray:
        out = np.zeros((n, 2))
        keep = []
        for v in self.voices:
            seg, m = _play(v.buf, v.pos, v.rate, n)
            if m:
                g = np.ones(m)
                if v.decay_len > 0:
                    g *= np.clip(1.0 - (v.t + np.arange(m)) / v.decay_len, 0.0, 1.0) ** 2
                if v.fade_len:
                    g *= np.clip((v.fade - np.arange(m)) / v.fade_len, 0.0, 1.0)
                    v.fade -= m
                seg = seg * g[:, None]
                out[:m, 0] += seg[:, 0] * v.gl
                out[:m, 1] += seg[:, 1] * v.gr
            v.pos += v.rate * n
            v.t += n
            alive = m == n and (v.fade_len == 0 or v.fade > 0) and (v.decay_len <= 0 or v.t < v.decay_len)
            if alive:
                keep.append(v)
        self.voices = keep
        return out


class _SamplerVoice(_OneShot):
    __slots__ = ("rel_at", "vel")


class Sampler(Instrument):
    kind = "sampler"

    def __init__(self, sr, device, store, samples) -> None:
        self.buf: np.ndarray | None = None
        super().__init__(sr, device, store, samples)

    def update(self, device: Device, samples: dict[str, Sample]) -> None:
        super().update(device, samples)
        sid = device.data.get("sample")
        sd = self.store.load(samples[sid].path) if sid and sid in samples else None
        self.buf = sd.frames if sd is not None else None

    def note_on(self, key, pitch: int, vel: float) -> None:
        if self.buf is None:
            return
        rate = 2.0 ** ((pitch - self.p["root"] + self.p["tune"]) / 12.0)
        v = _SamplerVoice(key, self.buf, rate, 1.0, 1.0, 0)
        v.rel_at, v.vel = -1.0, vel
        self.voices.append(v)
        if len(self.voices) > MAX_VOICES:
            self.voices.pop(0)

    def note_off(self, key) -> None:
        for v in self.voices:
            if v.key == key and v.rel_at < 0:
                v.rel_at = v.t / self.sr

    def render(self, n: int) -> np.ndarray:
        out = np.zeros((n, 2))
        p, sr = self.p, self.sr
        g0 = dsp.db_to_lin(p["gain"])
        keep = []
        for v in self.voices:
            seg, m = _play(v.buf, v.pos, v.rate, n)
            done = m < n
            if m:
                t = (v.t + np.arange(m)) / sr
                env = envelope(t, p["attack"], 1e-3, 1.0, v.rel_at, p["release"])
                out[:m] += seg * (env * g0 * (0.2 + 0.8 * v.vel))[:, None]
            v.pos += v.rate * n
            v.t += n
            if v.rel_at >= 0 and v.t / sr - v.rel_at > p["release"]:
                done = True
            if not done:
                keep.append(v)
        self.voices = keep
        return out


INSTRUMENT_CLASSES = {"synth": Synth, "drums": Drums, "sampler": Sampler}


def create_instrument(sr: int, device: Device, store: SampleStore, samples: dict[str, Sample]) -> Instrument:
    return INSTRUMENT_CLASSES[device.kind](sr, device, store, samples)
