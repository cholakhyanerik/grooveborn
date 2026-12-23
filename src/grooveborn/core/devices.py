"""Device (instrument/effect) parameter specifications.

This module is pure data: the UI builds knobs from it, the engine reads the same
ids, and project files store `{param_id: value}`. Labels are i18n keys.
"""

import json
import math
from dataclasses import dataclass
from functools import partial

from grooveborn.core.model import MAX_NAME, Device, is_number, new_id


@dataclass(frozen=True, slots=True)
class ParamSpec:
    id: str
    label: str  # i18n key
    lo: float
    hi: float
    default: float
    unit: str = ""
    scale: str = "lin"  # lin | log | int | choice
    choices: tuple[str, ...] = ()  # i18n keys (or literal labels) for "choice"
    text: object = None  # optional callable(value) -> str (plug-in parameters)

    def clamp(self, v: float) -> float:
        v = min(self.hi, max(self.lo, float(v)))
        if self.scale in ("int", "choice"):
            v = float(round(v))
        return v

    def to_norm(self, v: float) -> float:
        v = self.clamp(v)
        if self.scale == "log":
            return math.log(v / self.lo) / math.log(self.hi / self.lo)
        return (v - self.lo) / (self.hi - self.lo) if self.hi != self.lo else 0.0

    def from_norm(self, n: float) -> float:
        n = min(1.0, max(0.0, n))
        if self.scale == "log":
            return self.clamp(self.lo * (self.hi / self.lo) ** n)
        return self.clamp(self.lo + n * (self.hi - self.lo))


@dataclass(frozen=True, slots=True)
class DeviceSpec:
    kind: str
    label: str  # i18n key
    category: str  # instrument | effect
    params: tuple[ParamSpec, ...]

    def param(self, pid: str) -> ParamSpec | None:
        return next((p for p in self.params if p.id == pid), None)

    def defaults(self) -> dict[str, float]:
        return {p.id: p.default for p in self.params}


WAVES = ("wave.sine", "wave.saw", "wave.square", "wave.triangle", "wave.noise")
FILTER_TYPES = ("flt.lowpass", "flt.highpass", "flt.bandpass")
DELAY_TIMES = ("1/16", "1/8", "1/8.", "1/4", "1/4.", "1/2", "1/1")
DELAY_BEATS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 4.0)
OFF_ON = ("opt.off", "opt.on")

DRUM_PADS = (  # (i18n key, MIDI note)
    ("pad.kick", 36), ("pad.snare", 38), ("pad.clap", 39), ("pad.hat_closed", 42),
    ("pad.hat_open", 46), ("pad.tom_low", 45), ("pad.tom_high", 48), ("pad.crash", 49),
)


def _drum_params() -> tuple[ParamSpec, ...]:
    out: list[ParamSpec] = []
    for i, (key, _note) in enumerate(DRUM_PADS):
        out += [
            ParamSpec(f"vol{i}", "p.volume", -36.0, 6.0, 0.0, "dB"),
            ParamSpec(f"pan{i}", "p.pan", -1.0, 1.0, 0.0),
            ParamSpec(f"tune{i}", "p.tune", -12.0, 12.0, 0.0, "st", "int"),
            ParamSpec(f"decay{i}", "p.decay", 0.05, 1.0, 1.0, "%"),
        ]
    return tuple(out)


SPECS: dict[str, DeviceSpec] = {s.kind: s for s in (
    DeviceSpec("synth", "dev.synth", "instrument", (
        ParamSpec("osc1_wave", "p.osc1", 0, 4, 1, scale="choice", choices=WAVES),
        ParamSpec("osc2_wave", "p.osc2", 0, 4, 2, scale="choice", choices=WAVES),
        ParamSpec("osc2_semi", "p.semi", -24, 24, 0, "st", "int"),
        ParamSpec("osc2_fine", "p.fine", -100, 100, 7, "ct"),
        ParamSpec("osc_mix", "p.mix", 0, 1, 0.5, "%"),
        ParamSpec("amp_a", "p.attack", 0.001, 5, 0.005, "s", "log"),
        ParamSpec("amp_d", "p.decay", 0.001, 5, 0.3, "s", "log"),
        ParamSpec("amp_s", "p.sustain", 0, 1, 0.7, "%"),
        ParamSpec("amp_r", "p.release", 0.001, 10, 0.25, "s", "log"),
        ParamSpec("flt_type", "p.filter", 0, 2, 0, scale="choice", choices=FILTER_TYPES),
        ParamSpec("cutoff", "p.cutoff", 20, 20000, 2400, "Hz", "log"),
        ParamSpec("reso", "p.reso", 0.5, 12, 0.9, "", "log"),
        ParamSpec("flt_env", "p.env_amount", 0, 8, 2, "oct"),
        ParamSpec("flt_a", "p.f_attack", 0.001, 5, 0.005, "s", "log"),
        ParamSpec("flt_d", "p.f_decay", 0.001, 5, 0.25, "s", "log"),
        ParamSpec("flt_s", "p.f_sustain", 0, 1, 0.2, "%"),
        ParamSpec("flt_r", "p.f_release", 0.001, 10, 0.3, "s", "log"),
        ParamSpec("gain", "p.volume", -36, 6, -6, "dB"),
    )),
    DeviceSpec("drums", "dev.drums", "instrument", _drum_params()),
    DeviceSpec("sampler", "dev.sampler", "instrument", (
        ParamSpec("root", "p.root", 0, 127, 60, "", "int"),
        ParamSpec("tune", "p.tune", -24, 24, 0, "st"),
        ParamSpec("attack", "p.attack", 0.001, 5, 0.002, "s", "log"),
        ParamSpec("release", "p.release", 0.001, 10, 0.2, "s", "log"),
        ParamSpec("gain", "p.volume", -36, 6, 0, "dB"),
    )),
    DeviceSpec("eq3", "dev.eq3", "effect", (
        ParamSpec("low_freq", "p.low_freq", 20, 1000, 120, "Hz", "log"),
        ParamSpec("low_gain", "p.low_gain", -18, 18, 0, "dB"),
        ParamSpec("mid_freq", "p.mid_freq", 150, 8000, 1000, "Hz", "log"),
        ParamSpec("mid_gain", "p.mid_gain", -18, 18, 0, "dB"),
        ParamSpec("mid_q", "p.q", 0.3, 8, 0.8, "", "log"),
        ParamSpec("high_freq", "p.high_freq", 1000, 20000, 8000, "Hz", "log"),
        ParamSpec("high_gain", "p.high_gain", -18, 18, 0, "dB"),
    )),
    DeviceSpec("filter", "dev.filter", "effect", (
        ParamSpec("type", "p.filter", 0, 2, 0, scale="choice", choices=FILTER_TYPES),
        ParamSpec("cutoff", "p.cutoff", 20, 20000, 1200, "Hz", "log"),
        ParamSpec("reso", "p.reso", 0.5, 12, 1.0, "", "log"),
        ParamSpec("mix", "p.mix", 0, 1, 1, "%"),
    )),
    DeviceSpec("comp", "dev.comp", "effect", (
        ParamSpec("threshold", "p.threshold", -60, 0, -18, "dB"),
        ParamSpec("ratio", "p.ratio", 1, 20, 4, ":1", "log"),
        ParamSpec("attack", "p.attack", 0.1, 100, 10, "ms", "log"),
        ParamSpec("release", "p.release", 10, 1000, 120, "ms", "log"),
        ParamSpec("makeup", "p.makeup", 0, 24, 0, "dB"),
    )),
    DeviceSpec("delay", "dev.delay", "effect", (
        ParamSpec("time", "p.time", 0, len(DELAY_TIMES) - 1, 3, scale="choice", choices=DELAY_TIMES),
        ParamSpec("feedback", "p.feedback", 0, 0.95, 0.35, "%"),
        ParamSpec("damp", "p.hicut", 1000, 20000, 6000, "Hz", "log"),
        ParamSpec("pingpong", "p.pingpong", 0, 1, 1, scale="choice", choices=OFF_ON),
        ParamSpec("mix", "p.mix", 0, 1, 0.3, "%"),
    )),
    DeviceSpec("reverb", "dev.reverb", "effect", (
        ParamSpec("size", "p.size", 0, 1, 0.75, "%"),
        ParamSpec("damping", "p.damping", 0, 1, 0.4, "%"),
        ParamSpec("width", "p.width", 0, 1, 1, "%"),
        ParamSpec("mix", "p.mix", 0, 1, 0.25, "%"),
    )),
    DeviceSpec("dist", "dev.dist", "effect", (
        ParamSpec("drive", "p.drive", 0, 36, 12, "dB"),
        ParamSpec("tone", "p.tone", 500, 20000, 8000, "Hz", "log"),
        ParamSpec("mix", "p.mix", 0, 1, 1, "%"),
        ParamSpec("output", "p.output", -24, 6, -3, "dB"),
    )),
    DeviceSpec("chorus", "dev.chorus", "effect", (
        ParamSpec("rate", "p.rate", 0.05, 5, 0.6, "Hz", "log"),
        ParamSpec("depth", "p.depth", 0, 10, 3, "ms"),
        ParamSpec("mix", "p.mix", 0, 1, 0.4, "%"),
    )),
    DeviceSpec("limiter", "dev.limiter", "effect", (
        ParamSpec("drive", "p.drive", 0, 24, 0, "dB"),
        ParamSpec("ceiling", "p.ceiling", -12, 0, -0.3, "dB"),
        ParamSpec("release", "p.release", 1, 500, 60, "ms", "log"),
    )),
    DeviceSpec("utility", "dev.utility", "effect", (
        ParamSpec("gain", "p.gain", -36, 24, 0, "dB"),
        ParamSpec("width", "p.width", 0, 2, 1, "%"),
        ParamSpec("mono", "p.mono", 0, 1, 0, scale="choice", choices=OFF_ON),
    )),
)}

INSTRUMENT_KINDS = tuple(k for k, s in SPECS.items() if s.category == "instrument")
EFFECT_KINDS = tuple(k for k, s in SPECS.items() if s.category == "effect")


def make_device(kind: str, **overrides: float) -> Device:
    spec = SPECS[kind]
    params = spec.defaults()
    params.update(overrides)
    return Device(new_id(), kind, params)


def param_spec(kind: str, pid: str) -> ParamSpec | None:
    spec = SPECS.get(kind)
    return spec.param(pid) if spec else None


PLUGIN = "plugin"
MAX_LISTED_PARAMS = 256  # of a plug-in: more would flood the project file and the menus
MAX_LIST_TEXT = 1 << 20  # characters of that list in a project; 256 parameters take about 20,000
PLUGIN_TEXT: dict = {}  # device id -> callable(param id: str, value) -> str, set by the engine
_PLUGIN_SPECS: dict = {}  # device id -> (what it was built from, DeviceSpec, the parameters that can be automated)


def _plugin_text(device_id: str, pid: str, v: float) -> str:
    fn = PLUGIN_TEXT.get(device_id)
    if fn is not None:
        try:
            return fn(pid, v)
        except Exception:
            pass
    return f"{v:.3f}"


def _parameter_rows(raw: object) -> list[list]:
    """A plug-in's parameter list as the project stores it: [[id, name, lo, hi, default, steps, automatable], …].
    A damaged list or row (from a file, or a plug-in that reports NaN) is left out: a knob can't show it."""
    def usable(r: object) -> bool:
        return (isinstance(r, list) and len(r) >= 6 and type(r[0]) is int and 0 <= r[0] < 1 << 32 and type(r[1]) is str
                and all(map(is_number, r[2:5])) and r[2] <= r[3] and is_number(r[3] - r[2]))

    if type(raw) is not str or len(raw) > MAX_LIST_TEXT:
        return []
    try:
        rows = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    return [r for r in rows[:MAX_LISTED_PARAMS] if usable(r)] if isinstance(rows, list) else []


def forget_plugin_lists() -> None:
    """Another project opens: the lists of this one's plug-ins (up to MAX_LIST_TEXT each) aren't needed any more."""
    _PLUGIN_SPECS.clear()


def _plugin_spec(d: Device) -> tuple[DeviceSpec, tuple[ParamSpec, ...]]:
    """The plug-in's spec and which of its parameters can be automated, built once per parameter list."""
    raw = d.data.get("pinfo", "[]")
    key = (raw, d.data.get("name", ""))
    known = _PLUGIN_SPECS.get(d.id)
    if known is None or known[0] != key:
        clap = d.data.get("fmt", d.data.get("format")) == "clap"
        params, automatable = [], []
        for pid, name, lo, hi, default, steps, *more in _parameter_rows(raw):
            spec = ParamSpec(str(pid), name[:MAX_NAME], float(lo), float(hi), float(default), "",
                             "int" if clap and steps else "lin", text=partial(_plugin_text, d.id, str(pid)))
            params.append(spec)
            if not more or more[0]:
                automatable.append(spec)
        spec = DeviceSpec(PLUGIN, d.data.get("name", "Plug-in"), d.data.get("role", "effect"), tuple(params))
        known = _PLUGIN_SPECS[d.id] = (key, spec, tuple(automatable))
    return known[1], known[2]


def device_spec(d: Device) -> DeviceSpec | None:
    """Spec of a built-in device, or one built from a plug-in's published parameter list."""
    return _plugin_spec(d)[0] if d.kind == PLUGIN else SPECS.get(d.kind)


def automatable_params(d: Device) -> tuple[ParamSpec, ...]:
    if d.kind == PLUGIN:
        return _plugin_spec(d)[1]
    spec = SPECS.get(d.kind)
    return spec.params if spec else ()


def format_value(p: ParamSpec, v: float, tr=lambda s: s) -> str:
    if p.text is not None:
        return p.text(v)
    if p.scale == "choice":
        i = int(round(v))
        return tr(p.choices[i]) if 0 <= i < len(p.choices) else str(i)
    if p.unit == "%":
        return f"{v * 100:.0f}%"
    if p.unit == "Hz":
        return f"{v / 1000:.2f} kHz" if v >= 1000 else f"{v:.0f} Hz"
    if p.unit == "s":
        return f"{v * 1000:.0f} ms" if v < 1 else f"{v:.2f} s"
    if p.scale == "int":
        return f"{v:+.0f} {p.unit}".strip() if p.lo < 0 else f"{v:.0f} {p.unit}".strip()
    if p.id.startswith("pan") or p.id == "pan":
        if abs(v) < 0.01:
            return "C"
        return f"{abs(v) * 100:.0f}{'L' if v < 0 else 'R'}"
    if p.unit == "dB":
        return f"{v:+.1f} dB"
    return f"{v:.2f} {p.unit}".strip()
