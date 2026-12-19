"""Document = project + undo history + change notifications + editing operations.

Undo is snapshot based: before an edit the whole project is serialised to a
dict (audio data is not part of it, so this is cheap) and restored on undo.
That keeps every operation undoable without per-command inverse code.

Change scopes sent to listeners:
  "structure"  tracks/devices added, removed, renamed, reordered
  "content"    clips, notes, patterns, automation
  "params"     volume, pan, mute/solo, sends, device parameters
  "transport"  tempo, time signature, loop
  "all"        new project / load / undo / redo
"""

import copy
from collections.abc import Callable, Iterable
from contextlib import contextmanager

from grooveborn.core.devices import make_device
from grooveborn.core.model import (
    AUDIO,
    BUS,
    INSTRUMENT,
    AudioClip,
    AutomationLane,
    Device,
    MidiClip,
    Note,
    Pattern,
    Project,
    Sample,
    Track,
    new_id,
)

Listener = Callable[[set[str]], None]
MAX_UNDO = 300


class Document:
    def __init__(self, project: Project | None = None) -> None:
        self.project = project or Project()
        self.path: str | None = None
        self.dirty = False
        self._listeners: list[Listener] = []
        self._undo: list[tuple[str, dict]] = []
        self._redo: list[tuple[str, dict]] = []
        self._tx_depth = 0
        self._tx_label = ""
        self._tx_before: dict | None = None
        self._tx_scopes: set[str] = set()

    # ---- observers -----------------------------------------------------------
    def subscribe(self, fn: Listener) -> None:
        self._listeners.append(fn)

    def notify(self, *scopes: str) -> None:
        s = set(scopes) or {"all"}
        for fn in list(self._listeners):
            fn(s)

    # ---- transactions / undo -------------------------------------------------
    def begin(self, label: str) -> None:
        if self._tx_depth == 0:
            self._tx_label = label
            self._tx_before = self.project.to_dict()
            self._tx_scopes = set()
        self._tx_depth += 1

    def commit(self, *scopes: str) -> None:
        self._tx_scopes.update(scopes)
        self._tx_depth = max(0, self._tx_depth - 1)
        if self._tx_depth:
            return
        before, self._tx_before = self._tx_before, None
        if before is not None and before != self.project.to_dict():
            self._undo.append((self._tx_label, before))
            del self._undo[:-MAX_UNDO]
            self._redo.clear()
            self.dirty = True
        self.notify(*(self._tx_scopes or {"all"}))

    def cancel(self) -> None:
        """Abort the current transaction and restore the state from begin()."""
        if self._tx_depth == 0:
            return
        before = self._tx_before
        self._tx_depth, self._tx_before = 0, None
        if before is not None:
            self.project = Project.from_dict(before)
        self.notify("all")

    @contextmanager
    def edit(self, label: str, *scopes: str):
        self.begin(label)
        try:
            yield self.project
        except BaseException:
            self.cancel()
            raise
        self.commit(*scopes)

    @property
    def in_transaction(self) -> bool:
        return self._tx_depth > 0

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def undo(self) -> str | None:
        if not self._undo or self._tx_depth:
            return None
        label, state = self._undo.pop()
        self._redo.append((label, self.project.to_dict()))
        self.project = Project.from_dict(state)
        self.dirty = True
        self.notify("all")
        return label

    def redo(self) -> str | None:
        if not self._redo or self._tx_depth:
            return None
        label, state = self._redo.pop()
        self._undo.append((label, self.project.to_dict()))
        self.project = Project.from_dict(state)
        self.dirty = True
        self.notify("all")
        return label

    def reset(self, project: Project, path: str | None = None) -> None:
        self.project, self.path = project, path
        self._undo.clear()
        self._redo.clear()
        self.dirty = False
        self.notify("all")

    # ---- track operations ----------------------------------------------------
    def _unique_name(self, base: str) -> str:
        names = {t.name for t in self.project.tracks}
        if base not in names:
            return base
        i = 2
        while f"{base} {i}" in names:
            i += 1
        return f"{base} {i}"

    def add_track(self, kind: str, instrument: str | None = None, name: str | None = None,
                  index: int | None = None) -> Track:
        p = self.project
        default_names = {"synth": "Synth", "drums": "Drums", "sampler": "Sampler"}
        if kind == INSTRUMENT:
            instrument = instrument or "synth"
            base = name or default_names.get(instrument, "Instrument")
        elif kind == AUDIO:
            base = name or "Audio"
        else:
            base = name or "Bus"
        with self.edit("Add track", "structure"):
            t = Track(new_id(), self._unique_name(base), kind, p.next_color())
            if kind == INSTRUMENT:
                t.instrument = make_device(instrument)
            if kind == BUS and not name:
                t.effects.append(make_device("reverb", mix=1.0))
            pos = len(p.tracks) if index is None else max(0, min(index, len(p.tracks)))
            p.tracks.insert(pos, t)
        return t

    def remove_track(self, track_id: str) -> None:
        p = self.project
        with self.edit("Delete track", "structure", "content"):
            p.tracks = [t for t in p.tracks if t.id != track_id]
            for t in p.all_tracks():
                t.sends.pop(track_id, None)
            p.drop_unused_patterns()

    def duplicate_track(self, track_id: str) -> Track | None:
        p = self.project
        src = p.track(track_id)
        if not src or src is p.master:
            return None
        with self.edit("Duplicate track", "structure", "content"):
            t = Track.from_dict(copy.deepcopy(src.to_dict()))
            t.id, t.name = new_id(), self._unique_name(src.name)
            for d in ([t.instrument] if t.instrument else []) + t.effects:
                d.id = new_id()
            for lane in t.automation:
                lane.id = new_id()
            for c in t.clips:
                c.id = new_id()
                if isinstance(c, MidiClip):  # independent copy of the pattern
                    old = p.patterns[c.pattern_id]
                    pat = Pattern(new_id(), old.name, old.length, [Note(n.pitch, n.start, n.length, n.velocity) for n in old.notes])
                    p.patterns[pat.id] = pat
                    c.pattern_id = pat.id
            p.tracks.insert(p.tracks.index(src) + 1, t)
        return t

    def move_track(self, track_id: str, new_index: int) -> None:
        p = self.project
        t = p.track(track_id)
        if not t or t not in p.tracks:
            return
        with self.edit("Move track", "structure"):
            p.tracks.remove(t)
            p.tracks.insert(max(0, min(new_index, len(p.tracks))), t)

    # ---- clip operations -----------------------------------------------------
    def new_pattern(self, length: float, name: str = "Pattern") -> Pattern:
        n = len(self.project.patterns) + 1
        pat = Pattern(new_id(), f"{name} {n}", length)
        self.project.patterns[pat.id] = pat
        return pat

    def add_midi_clip(self, track_id: str, start: float, length: float,
                      notes: Iterable[Note] = (), name: str = "Pattern") -> MidiClip | None:
        t = self.project.track(track_id)
        if not t or t.kind != INSTRUMENT:
            return None
        with self.edit("Add clip", "content"):
            pat = self.new_pattern(length, name)
            pat.notes = list(notes)
            clip = MidiClip(new_id(), pat.id, max(0.0, start), length)
            t.clips.append(clip)
        return clip

    def add_sample(self, path: str, name: str) -> Sample:
        for s in self.project.samples.values():
            if s.path == path:
                return s
        s = Sample(new_id(), name, path)
        self.project.samples[s.id] = s
        return s

    def add_audio_clip(self, track_id: str, sample: Sample, start: float, duration: float) -> AudioClip | None:
        t = self.project.track(track_id)
        if not t or t.kind != AUDIO:
            return None
        with self.edit("Add audio clip", "content"):
            self.project.samples[sample.id] = sample
            clip = AudioClip(new_id(), sample.id, max(0.0, start), 0.0, duration,
                             source_bpm=self.project.tempo_map().bpm_at(start))
            t.clips.append(clip)
        return clip

    def delete_clips(self, clip_ids: Iterable[str]) -> None:
        ids = set(clip_ids)
        if not ids:
            return
        with self.edit("Delete clips", "content"):
            for t in self.project.tracks:
                t.clips = [c for c in t.clips if c.id not in ids]
            self.project.drop_unused_patterns()

    def duplicate_clips(self, clip_ids: Iterable[str]) -> list[str]:
        """Duplicate clips right after the selection; MIDI duplicates stay linked."""
        p = self.project
        found = [f for cid in clip_ids if (f := p.find_clip(cid))]
        if not found:
            return []
        start = min(c.start for _, c in found)
        end = max(p.clip_end(c) for _, c in found)
        bar = p.beats_per_bar()
        span = max(bar, round((end - start) / bar + 0.4999) * bar) if end - start > 0 else bar
        new_ids: list[str] = []
        with self.edit("Duplicate clips", "content"):
            for t, c in found:
                d = copy.copy(c)
                d.id = new_id()
                d.start = c.start + span
                t.clips.append(d)
                new_ids.append(d.id)
        return new_ids

    def make_unique(self, clip_id: str) -> None:
        p = self.project
        f = p.find_clip(clip_id)
        if not f or not isinstance(f[1], MidiClip):
            return
        _, clip = f
        old = p.patterns[clip.pattern_id]
        with self.edit("Make unique", "content"):
            pat = self.new_pattern(old.length, old.name.rsplit(" ", 1)[0])
            pat.notes = [Note(n.pitch, n.start, n.length, n.velocity) for n in old.notes]
            clip.pattern_id = pat.id

    def split_clip(self, clip_id: str, beat: float) -> str | None:
        p = self.project
        f = p.find_clip(clip_id)
        if not f:
            return None
        t, c = f
        end = p.clip_end(c)
        if not (c.start + 1e-6 < beat < end - 1e-6):
            return None
        with self.edit("Split clip", "content"):
            right = copy.copy(c)
            right.id = new_id()
            right.start = beat
            if isinstance(c, MidiClip):
                cut = beat - c.start
                right.length = c.length - cut
                right.offset = c.offset + cut
                c.length = cut
            else:
                secs = p.audio_seconds_between(c, c.start, beat)
                right.source_offset = c.source_offset + secs
                right.duration = c.duration - secs
                right.fade_in = 0.0
                c.duration = secs
                c.fade_out = 0.0
            t.clips.append(right)
        return right.id

    # ---- devices ---------------------------------------------------------------
    def add_effect(self, track_id: str, kind: str, index: int | None = None):
        t = self.project.track(track_id)
        if not t:
            return None
        with self.edit("Add effect", "structure"):
            d = make_device(kind)
            t.effects.insert(len(t.effects) if index is None else index, d)
        return d

    def insert_device(self, track_id: str, device: Device, index: int | None = None) -> Device | None:
        """Add a ready-made device (e.g. a plug-in) to the effect chain."""
        t = self.project.track(track_id)
        if not t:
            return None
        with self.edit("Add effect", "structure"):
            t.effects.insert(len(t.effects) if index is None else index, device)
        return device

    def set_instrument(self, track_id: str, device: Device) -> None:
        t = self.project.track(track_id)
        if not t or t.kind != INSTRUMENT:
            return
        with self.edit("Change instrument", "structure"):
            old = t.instrument
            t.instrument = device
            if old is not None:
                t.automation = [a for a in t.automation if not a.target.startswith(f"dev:{old.id}:")]

    def add_device_track(self, device: Device, name: str, index: int | None = None) -> Track:
        """New instrument track playing `device` (a plug-in instrument)."""
        p = self.project
        with self.edit("Add track", "structure"):
            t = Track(new_id(), self._unique_name(name), INSTRUMENT, p.next_color(), instrument=device)
            p.tracks.insert(len(p.tracks) if index is None else max(0, min(index, len(p.tracks))), t)
        return t

    def set_tempo_points(self, points: list[tuple[float, float]], label: str = "Tempo") -> None:
        with self.edit(label, "transport", "content"):
            self.project.tempo_points = sorted((max(0.0, b), v) for b, v in points)

    def remove_effect(self, track_id: str, device_id: str) -> None:
        t = self.project.track(track_id)
        if not t:
            return
        with self.edit("Remove effect", "structure"):
            t.effects = [d for d in t.effects if d.id != device_id]
            t.automation = [a for a in t.automation if not a.target.startswith(f"dev:{device_id}:")]

    def move_effect(self, track_id: str, device_id: str, delta: int) -> None:
        t = self.project.track(track_id)
        if not t:
            return
        idx = next((i for i, d in enumerate(t.effects) if d.id == device_id), None)
        if idx is None:
            return
        j = max(0, min(len(t.effects) - 1, idx + delta))
        if j == idx:
            return
        with self.edit("Move effect", "structure"):
            t.effects.insert(j, t.effects.pop(idx))

    def automation_lane(self, track_id: str, target: str, create: bool = True) -> AutomationLane | None:
        t = self.project.track(track_id)
        if not t:
            return None
        lane = next((a for a in t.automation if a.target == target), None)
        if lane or not create:
            return lane
        with self.edit("Add automation lane", "content", "structure"):
            lane = AutomationLane(new_id(), target)
            t.automation.append(lane)
        return lane


def quantize_notes(notes: list[Note], grid: float, strength: float = 1.0, ends: bool = False) -> None:
    for n in notes:
        q = round(n.start / grid) * grid
        n.start = max(0.0, n.start + (q - n.start) * strength)
        if ends:
            e = max(grid, round(n.length / grid) * grid)
            n.length = n.length + (e - n.length) * strength
