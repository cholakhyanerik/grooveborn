"""Shared UI state: document, engine, selection, snap/tool settings and signals."""

from PySide6.QtCore import QObject, QSettings, Signal

from grooveborn.audio.engine import Engine
from grooveborn.audio.samples import SampleStore
from grooveborn.core.document import Document
from grooveborn.core.model import AUDIO, INSTRUMENT, MidiClip, Track

SNAP_VALUES = (0.0, 4.0, 2.0, 1.0, 0.5, 0.25, 0.125, 1 / 3, 1 / 6)
SNAP_LABELS = ("snap.off", "snap.bar", "1/2", "1/4", "1/8", "1/16", "1/32", "1/4T", "1/8T")


class Context(QObject):
    changed = Signal(object)  # set of change scopes
    selectionChanged = Signal()
    clipOpened = Signal(str)  # clip id opened for editing
    toolChanged = Signal(str)
    status = Signal(str)
    automationRequested = Signal(str, str)  # track id, target
    pluginEditorRequested = Signal(str)  # device id
    separationRequested = Signal(str)  # clip id

    def __init__(self, doc: Document, engine: Engine, store: SampleStore, settings: QSettings) -> None:
        super().__init__()
        self.doc, self.engine, self.store, self.settings = doc, engine, store, settings
        self.selected_track = ""
        self.selected_clips: set[str] = set()
        self.open_clip = ""
        self.snap = 1.0  # beats; 0 = off
        self.tool = "select"
        self.punch = False  # record only inside the loop region; not kept: a forgotten one would cut the next song's takes
        self.clipboard: list[dict] = []
        self.plugins = None  # PluginRegistry (set by the main window)
        doc.subscribe(self._on_doc)

    @property
    def project(self):
        return self.doc.project

    # ---- document -> engine -------------------------------------------------------
    def _on_doc(self, scopes: set[str]) -> None:
        if scopes & {"all", "structure", "content", "transport"}:
            self.engine.rebuild(self.doc.project)
        elif "params" in scopes:
            self.engine.sync_params(self.doc.project)
        if "all" in scopes:
            p = self.doc.project
            if not p.track(self.selected_track):
                self.selected_track = p.tracks[0].id if p.tracks else ""
            clips = {c.id for t in p.tracks for c in t.clips}
            self.selected_clips = self.selected_clips & clips
            if self.open_clip not in clips:
                self.open_clip = ""
        self.changed.emit(scopes)

    def live_update(self, *scopes: str) -> None:
        """Push an in-progress edit (inside begin/commit) to the engine and views."""
        s = set(scopes) or {"content"}
        if s & {"structure", "content", "transport", "all"}:
            self.engine.rebuild(self.doc.project)
        else:
            self.engine.sync_params(self.doc.project)
        self.changed.emit(s | {"live"})

    # ---- selection -------------------------------------------------------------------
    def track(self) -> Track | None:
        return self.doc.project.track(self.selected_track)

    def select_track(self, track_id: str) -> None:
        if track_id != self.selected_track:
            self.selected_track = track_id
            self.engine.live_target = track_id
            self.selectionChanged.emit()

    def select_clips(self, ids, track_id: str | None = None) -> None:
        self.selected_clips = set(ids)
        if track_id:
            self.selected_track = track_id
            self.engine.live_target = track_id
        self.selectionChanged.emit()

    def open_for_edit(self, clip_id: str) -> None:
        f = self.doc.project.find_clip(clip_id)
        if not f or not isinstance(f[1], MidiClip):
            return
        self.open_clip = clip_id
        self.select_clips({clip_id}, f[0].id)
        self.clipOpened.emit(clip_id)

    def edit_target(self) -> tuple[Track, MidiClip] | None:
        f = self.doc.project.find_clip(self.open_clip) if self.open_clip else None
        if f and isinstance(f[1], MidiClip):
            return f  # type: ignore[return-value]
        return None

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        self.toolChanged.emit(tool)

    def preview_track(self) -> str:
        t = self.track()
        if t and t.kind == INSTRUMENT:
            return t.id
        return next((x.id for x in self.doc.project.tracks if x.kind == INSTRUMENT), "")

    def audio_tracks(self) -> list[Track]:
        return [t for t in self.doc.project.tracks if t.kind == AUDIO]
