"""Project data model.

Everything is plain data (no Qt, no audio) so it can be serialised, diffed for
undo, tested headlessly and shared between the UI thread and the audio engine
(the engine only ever reads a compiled snapshot, never these objects).

Time units:
  * positions/lengths on the timeline and inside patterns are in **beats**
    (quarter notes);
  * audio sample offsets/durations are in **seconds** (audio is not stretched
    when the tempo changes).
"""

import re
import sys
import uuid
from collections import Counter
from dataclasses import dataclass, field

from grooveborn.core.tempo import TempoMap, tempo_map

TRACK_COLORS = (
    "#ff7a59", "#ffb547", "#e8e05a", "#7ed957", "#3fd5b0", "#46b7ff",
    "#6f8bff", "#a877ff", "#f06bd1", "#ff5f7e", "#9aa7b8", "#c9a27e",
)

INSTRUMENT, AUDIO, BUS, MASTER = "instrument", "audio", "bus", "master"
FORMAT, FORMAT_VERSION = "grooveborn-project", 1  # of project.json; what it may contain: `validate.py`
AUDIO_EXTENSIONS = (".wav", ".flac", ".ogg", ".mp3", ".aif", ".aiff", ".opus")
MAX_NAME = 256  # characters: as long as file names get; Qt takes milliseconds to measure a much longer one
_NOT_IN_FILE_NAMES = set('<>:"/\\|?*')


def safe_color(value: object, fallback: str) -> str:
    """`value` if it is a `#rrggbb` colour, else `fallback`. Colours from files go into Qt stylesheets, where
    any other text could load an image from anywhere (`url(//host/…)`)."""
    return value if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) else fallback


def safe_file_stem(name: object, fallback: str = "Untitled") -> str:
    """`name` as a plain file name: no path separators, drive colons or other characters Windows forbids.
    Default save and export paths are built from project names, and `Path(folder) / "\\\\host\\x"` is the share."""
    text = "".join(ch for ch in name if ch not in _NOT_IN_FILE_NAMES and ch.isprintable()) if isinstance(name, str) else ""
    return text.strip(" .")[:120] or fallback


_NOT_IN_NAMES = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\ufffe\uffff]")


def one_line(name: str) -> str:
    """`name` as a label, UTF-8 and XML can hold it: no line breaks or control characters (MIDI files bring them), no
    half of a surrogate pair (some file names do)."""
    return _NOT_IN_NAMES.sub(" ", name).encode("utf-8", "replace").decode("utf-8")


def is_number(value: object) -> bool:
    """A finite int or float: not a bool, text, NaN or infinity, nor an int beyond the floats (JSON allows it)."""
    return type(value) in (int, float) and -sys.float_info.max <= value <= sys.float_info.max


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass(slots=True)
class Note:
    pitch: int
    start: float  # beats, relative to pattern start
    length: float  # beats
    velocity: float = 0.8  # 0..1

    @property
    def end(self) -> float:
        return self.start + self.length

    def to_list(self) -> list:
        return [self.pitch, round(self.start, 6), round(self.length, 6), round(self.velocity, 4)]

    @classmethod
    def from_list(cls, d: list) -> Note:
        return cls(int(d[0]), float(d[1]), float(d[2]), float(d[3]))


@dataclass(slots=True)
class Pattern:
    """Note content. Several MIDI clips may reference one pattern (linked clips)."""

    id: str
    name: str
    length: float = 4.0
    notes: list[Note] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "length": self.length,
                "notes": [n.to_list() for n in self.notes]}

    @classmethod
    def from_dict(cls, d: dict) -> Pattern:
        return cls(d["id"], d.get("name", "Pattern"), float(d.get("length", 4.0)),
                   [Note.from_list(n) for n in d.get("notes", [])])


@dataclass(slots=True)
class MidiClip:
    id: str
    pattern_id: str
    start: float  # beats on the timeline
    length: float  # beats; pattern content loops when longer than the pattern
    offset: float = 0.0  # beats into the pattern
    muted: bool = False
    kind: str = "midi"

    @property
    def end(self) -> float:
        return self.start + self.length

    def to_dict(self) -> dict:
        return {"kind": "midi", "id": self.id, "pattern_id": self.pattern_id, "start": self.start,
                "length": self.length, "offset": self.offset, "muted": self.muted}


@dataclass(slots=True)
class AudioClip:
    id: str
    sample_id: str
    start: float  # beats on the timeline
    source_offset: float  # seconds into the sample
    duration: float  # seconds
    gain_db: float = 0.0
    fade_in: float = 0.0  # seconds
    fade_out: float = 0.0  # seconds
    muted: bool = False
    warp: str = "off"  # off | stretch (keep pitch) | repitch (tape-style)
    source_bpm: float = 120.0  # tempo of the audio material, used when warp != off
    kind: str = "audio"

    @property
    def warped(self) -> bool:
        return self.warp in ("stretch", "repitch")

    def to_dict(self) -> dict:
        return {"kind": "audio", "id": self.id, "sample_id": self.sample_id, "start": self.start,
                "source_offset": self.source_offset, "duration": self.duration,
                "gain_db": self.gain_db, "fade_in": self.fade_in, "fade_out": self.fade_out,
                "muted": self.muted, "warp": self.warp, "source_bpm": self.source_bpm}


Clip = MidiClip | AudioClip


def clip_from_dict(d: dict) -> Clip:
    if d.get("kind") == "audio":
        return AudioClip(d["id"], d["sample_id"], float(d["start"]), float(d.get("source_offset", 0.0)),
                         float(d["duration"]), float(d.get("gain_db", 0.0)), float(d.get("fade_in", 0.0)),
                         float(d.get("fade_out", 0.0)), bool(d.get("muted", False)), d.get("warp", "off"),
                         float(d.get("source_bpm", 120.0)))
    return MidiClip(d["id"], d["pattern_id"], float(d["start"]), float(d["length"]),
                    float(d.get("offset", 0.0)), bool(d.get("muted", False)))


@dataclass(slots=True)
class Sample:
    id: str
    name: str
    path: str  # absolute path at runtime; "samples/<file>" inside a saved project

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "path": self.path}


@dataclass(slots=True)
class Device:
    """An instrument or effect. `params` are floats, `data` holds strings (sample ids…)."""

    id: str
    kind: str
    params: dict[str, float] = field(default_factory=dict)
    data: dict[str, str] = field(default_factory=dict)
    enabled: bool = True

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "params": dict(self.params),
                "data": dict(self.data), "enabled": self.enabled}

    @classmethod
    def from_dict(cls, d: dict) -> Device:
        return cls(d["id"], d["kind"], {k: float(v) for k, v in d.get("params", {}).items()},
                   dict(d.get("data", {})), bool(d.get("enabled", True)))


@dataclass(slots=True)
class AutomationLane:
    id: str
    target: str  # "volume" | "pan" | "dev:<device_id>:<param_id>"
    points: list[tuple[float, float]] = field(default_factory=list)  # (beat, value) sorted
    visible: bool = True

    def to_dict(self) -> dict:
        return {"id": self.id, "target": self.target, "visible": self.visible,
                "points": [[round(b, 6), round(v, 6)] for b, v in self.points]}

    @classmethod
    def from_dict(cls, d: dict) -> AutomationLane:
        return cls(d["id"], d["target"], [(float(b), float(v)) for b, v in d.get("points", [])],
                   bool(d.get("visible", True)))


@dataclass(slots=True)
class Track:
    id: str
    name: str
    kind: str  # instrument | audio | bus | master
    color: str = TRACK_COLORS[0]
    volume_db: float = 0.0
    pan: float = 0.0  # -1..1
    mute: bool = False
    solo: bool = False
    arm: bool = False
    instrument: Device | None = None
    effects: list[Device] = field(default_factory=list)
    sends: dict[str, float] = field(default_factory=dict)  # bus id -> level 0..1
    clips: list[Clip] = field(default_factory=list)
    automation: list[AutomationLane] = field(default_factory=list)

    def device(self, device_id: str) -> Device | None:
        if self.instrument and self.instrument.id == device_id:
            return self.instrument
        return next((d for d in self.effects if d.id == device_id), None)

    def clip(self, clip_id: str) -> Clip | None:
        return next((c for c in self.clips if c.id == clip_id), None)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "kind": self.kind, "color": self.color,
            "volume_db": self.volume_db, "pan": self.pan, "mute": self.mute, "solo": self.solo,
            "arm": self.arm,
            "instrument": self.instrument.to_dict() if self.instrument else None,
            "effects": [d.to_dict() for d in self.effects],
            "sends": dict(self.sends),
            "clips": [c.to_dict() for c in self.clips],
            "automation": [a.to_dict() for a in self.automation],
        }

    @classmethod
    def from_dict(cls, d: dict) -> Track:
        inst = d.get("instrument")
        return cls(
            d["id"], d.get("name", "Track"), d.get("kind", INSTRUMENT), safe_color(d.get("color"), TRACK_COLORS[0]),
            float(d.get("volume_db", 0.0)), float(d.get("pan", 0.0)), bool(d.get("mute", False)),
            bool(d.get("solo", False)), bool(d.get("arm", False)),
            Device.from_dict(inst) if inst else None,
            [Device.from_dict(x) for x in d.get("effects", [])],
            {k: float(v) for k, v in d.get("sends", {}).items()},
            [clip_from_dict(c) for c in d.get("clips", [])],
            [AutomationLane.from_dict(a) for a in d.get("automation", [])],
        )


@dataclass(slots=True)
class Project:
    name: str = "Untitled"
    bpm: float = 120.0
    numerator: int = 4
    denominator: int = 4
    tracks: list[Track] = field(default_factory=list)
    master: Track = field(default_factory=lambda: Track("master", "Master", MASTER, "#d8dee9"))
    patterns: dict[str, Pattern] = field(default_factory=dict)
    samples: dict[str, Sample] = field(default_factory=dict)
    loop_enabled: bool = False
    loop_start: float = 0.0
    loop_end: float = 16.0
    tempo_points: list[tuple[float, float]] = field(default_factory=list)  # (beat, bpm) automation

    # ---- lookups -------------------------------------------------------------
    def track(self, track_id: str) -> Track | None:
        if track_id == self.master.id:
            return self.master
        return next((t for t in self.tracks if t.id == track_id), None)

    def all_tracks(self) -> list[Track]:
        return [*self.tracks, self.master]

    def buses(self) -> list[Track]:
        return [t for t in self.tracks if t.kind == BUS]

    def find_clip(self, clip_id: str) -> tuple[Track, Clip] | None:
        for t in self.tracks:
            for c in t.clips:
                if c.id == clip_id:
                    return t, c
        return None

    def beats_per_bar(self) -> float:
        return self.numerator * 4.0 / self.denominator

    def tempo_map(self) -> TempoMap:
        return tempo_map(self.bpm, tuple(self.tempo_points))

    def clip_end(self, clip: Clip) -> float:
        """Beat where the clip ends."""
        return self.clip_ends([clip])[0]

    def clip_ends(self, clips: list[Clip]) -> list[float]:
        """Beats where the clips end. Audio clips that keep their speed follow the tempo map: they are converted
        together, one by one that takes 20 µs each."""
        ends = [c.start + c.duration * c.source_bpm / 60.0 if isinstance(c, AudioClip) else c.end for c in clips]
        plain = [i for i, c in enumerate(clips) if isinstance(c, AudioClip) and not c.warped]
        if plain:
            tm = self.tempo_map()
            seconds = tm.seconds([clips[i].start for i in plain]) + [clips[i].duration for i in plain]
            for i, end in zip(plain, tm.beats(seconds).tolist(), strict=True):
                ends[i] = end
        return ends

    def audio_seconds_between(self, clip: AudioClip, a: float, b: float) -> float:
        """Source-audio seconds covered by clip-timeline beats a..b (warp aware)."""
        if clip.warped:
            return (b - a) * 60.0 / clip.source_bpm
        tm = self.tempo_map()
        return float(tm.seconds(b) - tm.seconds(a))

    def content_end(self) -> float:
        """Beat where the last clip ends (0 for an empty project)."""
        return max(0.0, max(self.clip_ends([c for t in self.tracks for c in t.clips]), default=0.0))

    def next_color(self) -> str:
        return TRACK_COLORS[len(self.tracks) % len(TRACK_COLORS)]

    def pattern_users(self, pattern_id: str) -> int:
        return sum(1 for t in self.tracks for c in t.clips
                   if isinstance(c, MidiClip) and c.pattern_id == pattern_id)

    def pattern_uses(self) -> Counter[str]:
        """Pattern id -> number of MIDI clips that play it: `pattern_users()` for all of them in one pass."""
        return Counter(c.pattern_id for t in self.tracks for c in t.clips if isinstance(c, MidiClip))

    def drop_unused_patterns(self) -> None:
        used = {c.pattern_id for t in self.tracks for c in t.clips if isinstance(c, MidiClip)}
        for pid in [p for p in self.patterns if p not in used]:
            del self.patterns[pid]

    # ---- serialisation -------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "format": FORMAT, "version": FORMAT_VERSION,
            "name": self.name, "bpm": self.bpm, "numerator": self.numerator,
            "denominator": self.denominator,
            "loop": [self.loop_enabled, self.loop_start, self.loop_end],
            "tempo": [[round(b, 6), round(v, 4)] for b, v in sorted(self.tempo_points)],
            "tracks": [t.to_dict() for t in self.tracks],
            "master": self.master.to_dict(),
            "patterns": [p.to_dict() for p in self.patterns.values()],
            "samples": [s.to_dict() for s in self.samples.values()],
        }

    @classmethod
    def from_dict(cls, d: dict) -> Project:
        """From `to_dict()`. Data from a file goes through `validate.read_project()`, never straight here."""
        loop = d.get("loop", [False, 0.0, 16.0])
        p = cls(
            name=safe_file_stem(d.get("name")), bpm=float(d.get("bpm", 120.0)),
            numerator=int(d.get("numerator", 4)), denominator=int(d.get("denominator", 4)),
            tracks=[Track.from_dict(t) for t in d.get("tracks", [])],
            loop_enabled=bool(loop[0]), loop_start=float(loop[1]), loop_end=float(loop[2]),
            tempo_points=[(float(b), float(v)) for b, v in d.get("tempo", [])],
        )
        if d.get("master"):
            p.master = Track.from_dict(d["master"])
        p.patterns = {x["id"]: Pattern.from_dict(x) for x in d.get("patterns", [])}
        p.samples = {x["id"]: Sample(x["id"], x["name"], x["path"]) for x in d.get("samples", [])}
        return p
