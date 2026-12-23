"""What a project may contain (`core.md`, "Untrusted input").

`read_project()` is the only way from a file's data to a Project. What no Grooveborn version writes (wrong types,
missing keys, unknown kinds, NaN, positions beyond any song) raises InvalidProject before anything is built.
A number that only left the range of its control is brought back into it instead: older versions saved such values
from imported files, and refusing them would lock the user's work in its file.
"""

import math
import re
import reprlib
from collections.abc import Callable

from grooveborn.core.devices import EFFECT_KINDS, INSTRUMENT_KINDS, PLUGIN, param_spec
from grooveborn.core.model import (
    AUDIO,
    BUS,
    FORMAT,
    FORMAT_VERSION,
    INSTRUMENT,
    MASTER,
    MAX_NAME,
    Device,
    MidiClip,
    Pattern,
    Project,
    Track,
    is_number,
    one_line,
)
from grooveborn.core.tempo import MAX_BPM, MIN_BPM
from grooveborn.core.timeline import MAX_NOTES, loops

# Far beyond any real project, low enough that a project at every limit still opens.
MAX_BEATS = 1_000_000  # 139 hours at 120 BPM; at the deepest zoom Qt's coordinates end at 2.6 million beats
MAX_SECONDS = 1_000_000.0  # an audio clip's offset, length and fades: 11 days
MIN_TEMPO, MAX_TEMPO = 1.0, 10_000.0  # wider than the tempo box: imported MIDI files bring odd tempos
MAX_TRACKS = 1000
MAX_SENDS = 10_000  # tracks × buses: the mixer has a knob for every pair
MAX_DEVICES = 1000
MAX_DELAYS = 200  # among them: each keeps 9 MB of sound, 18 MB at 96 kHz
MAX_CLIPS = 100_000
MAX_LANES = 10_000
MAX_POINTS = 200_000  # of automation and tempo
MAX_STORED_NOTES = 2_800_000  # that surely fit `project_io.MAX_VALUES` with everything else at its limit
MAX_SAMPLES = 10_000

VOLUME_DB = (-60.0, 6.0)  # the faders' range
CLIP_GAIN_DB = (-120.0, 24.0)

type Rule = Callable[[object], object]  # returns the value to keep, or raises InvalidProject


class InvalidProject(ValueError):
    """The file isn't a project Grooveborn can open. `where` is the place in it (`tracks[3].clips[0].start`), built
    from our own key names and never from the file's text: the window shows it, for a bug report."""

    def __init__(self, where: str, why: str) -> None:
        super().__init__(f"{where}: {why}" if where else why)
        self.where, self.why = where, why

    def inside(self, place: str) -> InvalidProject:
        """The same refusal, seen from the list or object that holds the place."""
        dot = "." if self.where and not self.where.startswith("[") else ""
        return type(self)(f"{place}{dot}{self.where}", self.why)


class NewerProject(InvalidProject):
    """A newer Grooveborn saved the file in a format this version doesn't know."""


# ---- single values ---------------------------------------------------------------------------------------------

def _number(v: object) -> float:
    """Infinity passes (the ranges below end it), NaN doesn't: it compares false with everything."""
    if type(v) not in (int, float) or not -math.inf <= v <= math.inf:
        raise InvalidProject("", f"{reprlib.repr(v)} is not a number")
    return v


def _ranged(lo: float, hi: float) -> Rule:
    """A control's value: brought into lo…hi."""
    return lambda v: min(max(_number(v), lo), hi)


def _whole(lo: int, hi: int) -> Rule:
    return lambda v: int(min(max(_number(v), lo), hi))


def _limited(lo: float, hi: float, floor: float = -math.inf) -> Rule:
    """A place or length in time: refused outside lo…hi, where it can only be garbage; at least `floor`."""
    def rule(v: object) -> float:
        if not lo <= _number(v) <= hi:
            raise InvalidProject("", f"{reprlib.repr(v)} is out of range")
        return max(v, floor)
    return rule


def _tempo(v: object) -> float:
    if _number(v) <= 0:
        raise InvalidProject("", f"{v} BPM")
    return min(max(v, MIN_TEMPO), MAX_TEMPO)


def _flag(v: object) -> bool:
    if type(v) is not bool:
        raise InvalidProject("", f"{reprlib.repr(v)} is not true or false")
    return v


def _string(v: object) -> str:
    if type(v) is not str:
        raise InvalidProject("", f"{reprlib.repr(v)} is not text")
    return v


def _name(v: object) -> str:
    return one_line(_string(v)[:MAX_NAME])


def _ident(v: object) -> str:
    """An id. It becomes part of automation targets (`dev:<id>:<parameter>`) and of member names on save."""
    if type(v) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v):
        raise InvalidProject("", f"{reprlib.repr(v)} is not an id")
    return v


def _target(v: object) -> str:
    if type(v) is not str or not re.fullmatch(r"volume|pan|dev:[A-Za-z0-9_-]{1,64}:[A-Za-z0-9_-]{1,64}", v):
        raise InvalidProject("", f"{reprlib.repr(v)} can't be automated")
    return v


def _one_of(*values: str) -> Rule:
    def rule(v: object) -> str:
        if type(v) is not str or v not in values:
            raise InvalidProject("", f"unknown: {reprlib.repr(v)}")
        return v
    return rule


def _version(v: object) -> int:
    if type(v) is not int or v < 1:
        raise InvalidProject("", f"{reprlib.repr(v)} is not a version")
    if v > FORMAT_VERSION:
        raise NewerProject("", f"format {reprlib.repr(v)}, this version reads up to {FORMAT_VERSION}")
    return v


# ---- lists and objects -----------------------------------------------------------------------------------------

def _items(v: object, limit: int = MAX_NOTES) -> list:
    if type(v) is not list:
        raise InvalidProject("", "not a list")
    if len(v) > limit:
        raise InvalidProject("", f"{len(v)} items, at most {limit}")
    return v


def _list_of(rule: Rule, limit: int) -> Rule:
    def check(v: object) -> list:
        for i, item in enumerate(_items(v, limit)):
            try:
                v[i] = rule(item)
            except InvalidProject as exc:
                raise exc.inside(f"[{i}]") from None
        return v
    return check


def _object(v: object) -> dict:
    if type(v) is not dict:
        raise InvalidProject("", "not an object")
    return v


def _fields(rules: dict[str, Rule], required: tuple[str, ...]) -> Rule:
    """An object: `required` keys must be there, the others have defaults in `from_dict`, unknown ones are ignored."""
    def check(v: object) -> dict:
        _object(v)
        for key in required:
            if key not in v:
                raise InvalidProject(key, "missing")
        for key, rule in rules.items():
            if key in v:
                try:
                    v[key] = rule(v[key])
                except InvalidProject as exc:
                    raise exc.inside(key) from None
        return v
    return check


# ---- the project's parts ---------------------------------------------------------------------------------------

_position = _limited(-MAX_BEATS, MAX_BEATS)  # negative: an imported clip may begin before the song
_from_zero = _limited(-MAX_BEATS, MAX_BEATS, floor=0.0)
_length = _limited(-math.inf, MAX_BEATS, floor=0.0)
_fade = _ranged(0.0, MAX_SECONDS)


def _points(v: object, value: Rule | None) -> list:
    """[[beat, value], …] in time order. Without a rule the values are a plug-in's: a NaN it reported costs that
    point, not the project."""
    out = []
    for i, point in enumerate(_items(v)):
        try:
            if type(point) is not list or len(point) != 2:
                raise InvalidProject("", "not a [beat, value] pair")
            beat, x = _from_zero(point[0]), point[1]
            if value is not None:
                out.append([beat, value(x)])
            elif is_number(x):
                out.append([beat, x])
            elif type(x) is not float:
                raise InvalidProject("", f"{reprlib.repr(x)} is not a number")
        except InvalidProject as exc:
            raise exc.inside(f"[{i}]") from None
    out.sort(key=lambda p: p[0])
    return out


def _loop(v: object) -> list:
    if type(v) is not list or len(v) < 3:
        raise InvalidProject("", "not [on, start, end]")
    return [_flag(v[0]), _from_zero(v[1]), _from_zero(v[2])]


def _params(v: object, kind: str) -> dict:
    """Built-in parameters in their knob's range. The others keep any finite value; a plug-in may report NaN for its
    own, so an unusable one is left out (the plug-in's state has it)."""
    out = {}
    for key, value in _object(v).items():
        spec = param_spec(kind, key)
        try:
            if spec is not None:
                out[key] = spec.clamp(min(max(_number(value), spec.lo), spec.hi))
            elif type(value) not in (int, float):
                raise InvalidProject("", f"{reprlib.repr(value)} is not a number")
            elif is_number(value):
                out[key] = value
        except InvalidProject as exc:
            raise exc.inside(key if spec else "?") from None
    return out


def _data(v: object) -> dict:
    """A device's texts: sample ids, a plug-in's identity, its state (base64) and parameter list (JSON)."""
    return {k: _string(x) if k in ("state", "pinfo") else _name(x) for k, x in _object(v).items()}


def _device(*kinds: str) -> Rule:
    check = _fields({"id": _ident, "kind": _one_of(*kinds, PLUGIN), "data": _data, "enabled": _flag}, ("id", "kind"))

    def rule(v: object) -> dict:
        check(v)
        if "params" in v:
            try:
                v["params"] = _params(v["params"], v["kind"])
            except InvalidProject as exc:
                raise exc.inside("params") from None
        return v
    return rule


_instrument = _device(*INSTRUMENT_KINDS)

_midi_clip = _fields({
    "id": _ident, "pattern_id": _ident, "start": _position, "length": _length, "offset": _position, "muted": _flag,
}, ("id", "pattern_id", "start", "length"))

_audio_clip = _fields({
    "id": _ident, "sample_id": _ident, "start": _position, "muted": _flag,
    "source_offset": _limited(-MAX_SECONDS, MAX_SECONDS), "duration": _limited(-math.inf, MAX_SECONDS, floor=0.0),
    "gain_db": _ranged(*CLIP_GAIN_DB), "fade_in": _fade, "fade_out": _fade,
    "warp": _one_of("off", "stretch", "repitch"), "source_bpm": _ranged(MIN_TEMPO, MAX_TEMPO),
}, ("id", "sample_id", "start", "duration"))


def _clip(v: object) -> dict:
    kind = _object(v).get("kind", "midi")
    if kind not in ("midi", "audio"):
        raise InvalidProject("kind", f"unknown: {reprlib.repr(kind)}")
    return _audio_clip(v) if kind == "audio" else _midi_clip(v)


def _sends(v: object) -> dict:
    level = _ranged(0.0, 1.0)
    return {_ident(bus): level(x) for bus, x in _object(v).items()}


def _track(kinds: tuple[str, ...], required: tuple[str, ...]) -> Rule:
    check = _fields({
        "id": _ident, "name": _name, "kind": _one_of(*kinds), "volume_db": _ranged(*VOLUME_DB),
        "pan": _ranged(-1.0, 1.0), "mute": _flag, "solo": _flag, "arm": _flag,
        "instrument": lambda v: None if v is None else _instrument(v),
        "effects": _list_of(_device(*EFFECT_KINDS), MAX_DEVICES), "sends": _sends,
        "clips": _list_of(_clip, MAX_CLIPS),
        "automation": _list_of(_fields({"id": _ident, "target": _target, "visible": _flag}, ("id", "target")), MAX_LANES),
    }, required)

    def rule(v: object) -> dict:
        check(v)
        kind_of = {d["id"]: d["kind"] for d in (v.get("instrument"), *v.get("effects", [])) if d}
        for i, lane in enumerate(v.get("automation", [])):
            if "points" in lane:
                try:
                    lane["points"] = _lane_points(lane["points"], lane["target"], kind_of)
                except InvalidProject as exc:
                    raise exc.inside(f"automation[{i}].points") from None
        return v
    return rule


def _lane_points(v: object, target: str, kind_of: dict[str, str]) -> list:
    """Automation in the range of what it moves: the audio thread applies these values as they are."""
    if target == "volume":
        return _points(v, _ranged(*VOLUME_DB))
    if target == "pan":
        return _points(v, _ranged(-1.0, 1.0))
    _, device_id, pid = target.split(":", 2)
    spec = param_spec(kind_of.get(device_id, ""), pid)
    return _points(v, _ranged(spec.lo, spec.hi) if spec is not None else None)


def _notes(v: object) -> list:
    """[[pitch, start, length, velocity], …]; written out because a pattern can have a million of them."""
    numbers = (int, float)
    for i, n in enumerate(_items(v)):
        if type(n) is not list or len(n) < 4:
            raise InvalidProject(f"[{i}]", "not a [pitch, start, length, velocity] list")
        pitch, start, length, vel = n[0], n[1], n[2], n[3]
        if not (type(pitch) in numbers and type(start) in numbers and type(length) in numbers and type(vel) in numbers
                and -math.inf <= pitch <= math.inf and -MAX_BEATS <= start <= MAX_BEATS
                and -math.inf <= length <= MAX_BEATS and -math.inf <= vel <= math.inf):
            raise InvalidProject(f"[{i}]", f"{reprlib.repr(n)} is not a note")
        if not (0 <= pitch <= 127 and length >= 0 and 0 <= vel <= 1):
            n[0], n[2], n[3] = min(max(pitch, 0), 255), max(length, 0.0), min(max(vel, 0.0), 1.0)  # >127: _fold_pitches
    return v


_project = _fields({
    "format": _one_of(FORMAT), "version": _version,  # first: a newer format may hold anything after them
    "name": _name, "bpm": _tempo, "numerator": _whole(1, 255), "denominator": _whole(1, 64), "loop": _loop,
    "tempo": lambda v: _points(v, _ranged(MIN_BPM, MAX_BPM)),
    "tracks": _list_of(_track((INSTRUMENT, AUDIO, BUS), ("id",)), MAX_TRACKS),
    "master": _track((MASTER,), ("id", "kind")),
    "patterns": _list_of(_fields({"id": _ident, "name": _name, "length": _length, "notes": _notes}, ("id",)), MAX_CLIPS),
    "samples": _list_of(_fields({"id": _ident, "name": _name, "path": _string}, ("id", "name", "path")), MAX_SAMPLES),
}, ("format",))


# ---- the project as a whole ------------------------------------------------------------------------------------

def _devices(t: Track) -> list[Device]:
    return ([t.instrument] if t.instrument else []) + t.effects


def _unique(ids: list[str], where: str) -> None:
    if len(set(ids)) != len(ids):
        raise InvalidProject(where, "two have the same id")


def _at_most(limit: int, count: int, where: str) -> None:
    if count > limit:
        raise InvalidProject(where, f"{count}, at most {limit}")


def _midi_clips(p: Project):
    return ((t, c) for t in p.tracks for c in t.clips if isinstance(c, MidiClip))


def _played_notes(p: Project) -> int:
    """How many notes `timeline.clip_notes()` goes through for all clips together, on every rebuild. An empty pattern
    counts as one note (the next click may add it), and a clip as one repeat (it is painted even without length)."""
    return sum(max(1, len(p.patterns[c.pattern_id].notes)) * max(1, len(loops(c, p.patterns[c.pattern_id])))
               for _t, c in _midi_clips(p) if c.pattern_id in p.patterns)


def _fold_pitches(p: Project) -> None:
    """MIDI ends at note 127, but versions up to 0.1.5 recorded up to 136 from the top of the computer keyboard. A drum
    kit repeats its pads every 8 notes, so there the note keeps its sound; elsewhere it keeps its tone, an octave lower."""
    drums = {c.pattern_id for t, c in _midi_clips(p) if t.instrument and t.instrument.kind == "drums"}
    for pattern in p.patterns.values():
        step = 8 if pattern.id in drums else 12
        for n in pattern.notes:
            if n.pitch > 127:
                n.pitch -= math.ceil((n.pitch - 127) / step) * step


def _check_whole(p: Project) -> None:
    everything = p.all_tracks()
    devices = [d for t in everything for d in _devices(t)]
    lanes = [lane for t in everything for lane in t.automation]
    _unique([t.id for t in everything], "tracks")
    _unique([d.id for d in devices], "tracks.effects")
    _at_most(MAX_TRACKS, len(p.tracks), "tracks")
    _at_most(MAX_SENDS, len(p.tracks) * len(p.buses()), "tracks")
    _at_most(MAX_DEVICES, len(devices), "tracks.effects")
    _at_most(MAX_DELAYS, sum(d.kind == "delay" for d in devices), "tracks.effects")
    _at_most(MAX_CLIPS, sum(len(t.clips) for t in p.tracks), "tracks.clips")
    _at_most(MAX_LANES, len(lanes), "tracks.automation")
    _at_most(MAX_POINTS, sum(len(lane.points) for lane in lanes) + len(p.tempo_points), "tracks.automation")
    _at_most(MAX_SAMPLES, len(p.samples), "samples")
    _at_most(MAX_NOTES, _played_notes(p), "patterns.notes")
    if p.content_end() > MAX_BEATS:
        raise InvalidProject("tracks.clips", f"one ends after beat {MAX_BEATS}")


def check_opens_again(p: Project) -> None:
    """Raise InvalidProject if a file saved from `p` might be refused. Asked before an import adds to a project and
    after a save: nobody's work may end up locked in its file."""
    _check_whole(p)
    _at_most(MAX_STORED_NOTES, sum(len(pattern.notes) for pattern in p.patterns.values()), "patterns.notes")


def read_project(data: object) -> Project:
    """The Project in `data`: parsed project.json, or `to_dict()` of an importer's result. `data` is changed."""
    p = Project.from_dict(_project(data))
    p.master.id = MASTER
    for _t, c in _midi_clips(p):  # a clip whose pattern is missing gets an empty one: editing it would fail later
        if c.pattern_id not in p.patterns:
            p.patterns[c.pattern_id] = Pattern(c.pattern_id, "Pattern", c.length)
    _fold_pitches(p)
    _check_whole(p)
    return p
