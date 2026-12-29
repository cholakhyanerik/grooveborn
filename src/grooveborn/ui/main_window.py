"""Main window: wires document, engine, views, menus, transport and file handling."""

import math
import os
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QDockWidget,
    QFileDialog,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QSplitter,
    QTabWidget,
)

from grooveborn import APP_NAME, PROJECT_EXT, SPONSORS_URL
from grooveborn.app import append_error_log
from grooveborn.audio.engine import WarpMemoryError, preferred_output_device
from grooveborn.audio.midi_in import MidiInput
from grooveborn.audio.plugins.host import plugin_device
from grooveborn.audio.plugins.scan import PluginRegistry
from grooveborn.audio.samples import AUDIO_EXTENSIONS, audio_info
from grooveborn.core.dawproject import export_dawproject, import_dawproject
from grooveborn.core.midifile import project_to_midi, read_midi
from grooveborn.core.model import (
    AUDIO,
    BUS,
    INSTRUMENT,
    AudioClip,
    MidiClip,
    Note,
    Pattern,
    Project,
    Sample,
    new_id,
    safe_file_stem,
)
from grooveborn.core.presets import SYNTH_PRESETS, build_demo, new_project_template
from grooveborn.core.project_io import ArchiveTooLarge, load_project, save_project
from grooveborn.core.validate import InvalidProject, NewerProject, check_opens_again
from grooveborn.i18n import LANGUAGES, language, tr
from grooveborn.ui.arrangement import MIDI_EXT, ArrangementView
from grooveborn.ui.browser import Browser
from grooveborn.ui.devices import DevicePanel
from grooveborn.ui.dialogs import AboutDialog, AudioSettingsDialog, ExportDialog, RenderWorker, ShortcutsDialog
from grooveborn.ui.mixer import MixerPanel
from grooveborn.ui.piano_roll import PianoRollPanel
from grooveborn.ui.plugins_ui import PluginEditor, ScanWorker, fill_plugin_menu, report_plugin_error
from grooveborn.ui.separation import SeparationPanel
from grooveborn.ui.step_seq import StepSeqPanel
from grooveborn.ui.transport import TransportBar
from grooveborn.ui.widgets import ButtonTexts, app_icon, icon, no_mnemonic, plain_label, plain_tip, show_message

LOWER_KEYS = "ZSXDCVGBHNJM,L.;/"
UPPER_KEYS = "Q2W3ER5T6Y7UI9O0P"


CACHE_MAX_AGE = 2 * 24 * 3600  # seconds; every open window touches its own folders every 2 minutes


def sweep_cache(cache: Path, now: float | None = None) -> None:
    """Remove unpacked-audio folders nobody has touched for CACHE_MAX_AGE: left by a crash or an older version.
    Going by age leaves the folders of another running window alone (`MainWindow._touch_temp_dirs`)."""
    now = time.time() if now is None else now
    for kind in ("projects", "dawproject", "stems"):
        for d in (cache / kind).glob("*"):
            try:
                if d.is_dir() and not d.is_symlink() and now - d.stat().st_mtime > CACHE_MAX_AGE:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                continue  # in use or already gone: the next start tries again


def app_dir(*parts: str) -> Path:
    base = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    p = base.joinpath(*parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def free_name(path: Path) -> Path:
    """`path`, or the first of "name (2)", "name (3)"… if there is a file already."""
    free, n = path, 2
    while free.exists():
        free, n = path.with_name(f"{path.stem} ({n}){path.suffix}"), n + 1
    return free


def size_text(n: int) -> str:
    """Bytes as KB, MB or GB, in the current language (a zip bomb's packed part is often under 1 MB)."""
    if n >= 1 << 30:
        return tr("unit.gb", n=f"{n / (1 << 30):.1f}")
    if n >= 1 << 20:
        return tr("unit.mb", n=f"{n / (1 << 20):.0f}")
    return tr("unit.kb", n=str(max(n, 0) // 1024))


def open_error_text(exc: Exception, kind: str = APP_NAME) -> str:
    """What to tell the user when a file can't be opened; `kind` of project: Grooveborn or DAWproject."""
    if isinstance(exc, ArchiveTooLarge):
        size, limit = size_text(exc.size), size_text(exc.limit)
        if exc.reason == "disk":
            return tr("msg.project_no_space", need=size, free=limit, drive=exc.drive)
        if exc.reason == "ratio":
            return tr("msg.project_bomb", size=size, packed=limit)
        if exc.reason == "document":
            return tr("msg.project_data_too_big", size=size, limit=limit)
        return tr("msg.project_too_big", size=size, limit=limit)
    if isinstance(exc, NewerProject):
        return tr("msg.project_newer")
    if isinstance(exc, InvalidProject):
        return tr("msg.project_invalid", kind=kind, where=exc.where)
    if isinstance(exc, MemoryError):
        return tr("msg.no_memory")
    return tr("msg.open_failed", err=str(exc))


class MainWindow(QMainWindow):
    def __init__(self, ctx, open_path: str | None = None) -> None:
        super().__init__()
        self.ctx = ctx
        self.doc = ctx.doc
        self.engine = ctx.engine
        self.settings = ctx.settings
        self.midi = MidiInput()
        self.piano_on = False
        self.octave = 48
        self._held: dict[int, int] = {}
        self._last_beat = -1.0
        self._error_shown = ""
        self._unwarped_shown: list[str] = []
        self._beside: dict[str, Path] = {}  # a project's path -> the file it was saved to when it had grown too big
        self._worker = None
        self._scan = None
        self._temp_dirs: list[Path] = []  # audio unpacked by this window's loads/imports, removed on close
        self.editors: dict[str, PluginEditor] = {}
        ctx.plugins = PluginRegistry(app_dir() / "plugins.json")
        sweep_cache(app_dir("cache"))
        ctx.engine.plugin_lookup = ctx.plugins.find  # load only plug-ins the user's scan found
        self.follow = self.settings.value("view/follow", True, type=bool)
        self.setWindowIcon(app_icon())
        self.resize(1440, 900)
        self.button_texts = ButtonTexts(self)
        QApplication.instance().installTranslator(self.button_texts)

        self.actions_: dict[str, QAction] = {}
        self._make_actions()
        self.transport = TransportBar(ctx, self.actions_, self)
        self.transport.setObjectName("transport")
        self.addToolBar(self.transport)

        self.arrangement = ArrangementView(ctx)
        self.piano = PianoRollPanel(ctx)
        self.steps = StepSeqPanel(ctx)
        self.mixer = MixerPanel(ctx, lambda: self.tabs.setCurrentWidget(self.devices))
        self.devices = DevicePanel(ctx)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.piano, tr("tab.piano_roll"))
        self.tabs.addTab(self.steps, tr("tab.step_seq"))
        self.tabs.addTab(self.mixer, tr("tab.mixer"))
        self.tabs.addTab(self.devices, tr("tab.devices"))
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.addWidget(self.arrangement)
        self.split.addWidget(self.tabs)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setSizes([470, 390])
        self.setCentralWidget(self.split)

        self.browser = Browser(ctx)
        self.browser_dock = QDockWidget(tr("dock.browser"), self)
        self.browser_dock.setObjectName("browser")
        self.browser_dock.setWidget(self.browser)
        self.browser_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable |
                                      QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.browser_dock)
        self.resizeDocks([self.browser_dock], [max(250, self.browser.preferred_width())], Qt.Orientation.Horizontal)

        self._make_menus()
        self.status_msg = plain_label()  # messages quote names from files
        self.status_dev = plain_label()
        self.separation = SeparationPanel(ctx, lambda: self._temp_dir("stems"), self._drop_parts, self._log)
        self.separation.focusFreed.connect(lambda: self.arrangement.setFocus())
        self.statusBar().addWidget(self.status_msg, 1)
        self.statusBar().addPermanentWidget(self.separation)
        self.statusBar().addPermanentWidget(self.status_dev)

        self.active_editor = self.arrangement
        self.arrangement.focused.connect(lambda: setattr(self, "active_editor", self.arrangement))
        self.arrangement.filesDropped.connect(self.import_files)
        self.browser.fileActivated.connect(lambda p: self.import_files([p], self.ctx.selected_track, self.engine.beat()))
        self.browser.instrumentChosen.connect(self.add_instrument_track)
        self.browser.pluginChosen.connect(self.use_plugin)
        self.browser.scanRequested.connect(lambda: self.scan_plugins(False))
        self.arrangement.tempoLaneToggled.connect(self._tempo_lane_toggled)
        ctx.pluginEditorRequested.connect(self.open_plugin_editor)
        ctx.separationRequested.connect(self.separation.ask)
        ctx.clipOpened.connect(self._on_clip_opened)
        ctx.changed.connect(self._on_changed)
        ctx.status.connect(self.message)
        ctx.automationRequested.connect(lambda tid, tgt: self.arrangement.show_lane(tid, tgt, True))

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self._autosave)
        self.autosave_timer.start(120_000)

        geo = self.settings.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        state = self.settings.value("window/state")
        if state is not None:
            self.restoreState(state)

        self._startup(open_path)
        # Keys go to the arrangement, not the first field in the tab order (the tempo box would take Space).
        self.arrangement.setFocus()
        QTimer.singleShot(0, self.start_audio)

    # ---- actions & menus -----------------------------------------------------------------
    def _act(self, key: str, text: str, slot, shortcut=None, checkable=False, icon_name=None) -> QAction:
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if checkable:
            a.setCheckable(True)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(slot)
        if icon_name:
            a.setIcon(icon(icon_name))
        tip = text.replace("&", "") + (f"  ({QKeySequence(shortcut).toString()})" if shortcut else "")
        a.setToolTip(tip)
        self.actions_[key] = a
        self.addAction(a)
        return a

    def _make_actions(self) -> None:
        a = self._act
        a("new", tr("menu.new"), self.new_project, QKeySequence.StandardKey.New)
        a("open", tr("menu.open"), self.open_dialog, QKeySequence.StandardKey.Open)
        a("save", tr("menu.save"), self.save, QKeySequence.StandardKey.Save)
        a("save_as", tr("menu.save_as"), self.save_as, "Ctrl+Shift+S")
        a("import_audio", tr("menu.import_audio"), self.import_dialog, "Ctrl+I")
        a("import_dawproject", tr("menu.import_dawproject"), self.import_dawproject_dialog)
        a("export_audio", tr("menu.export_audio"), self.export_audio, "Ctrl+Shift+E")
        a("export_midi", tr("menu.export_midi"), self.export_midi)
        a("export_dawproject", tr("menu.export_dawproject"), self.export_dawproject_dialog)
        a("quit", tr("menu.quit"), self.close, QKeySequence.StandardKey.Quit)
        a("undo", tr("menu.undo"), self.undo, QKeySequence.StandardKey.Undo)
        a("redo", tr("menu.redo"), self.redo, "Ctrl+Y")
        self.addAction(self._shortcut_alias("Ctrl+Shift+Z", self.redo))
        a("cut", tr("menu.cut"), lambda: self._editor("cut"), QKeySequence.StandardKey.Cut)
        a("copy", tr("menu.copy"), lambda: self._editor("copy"), QKeySequence.StandardKey.Copy)
        a("paste", tr("menu.paste"), lambda: self._editor("paste"), QKeySequence.StandardKey.Paste)
        a("duplicate", tr("menu.duplicate"), lambda: self._editor("duplicate_selection"), "Ctrl+D")
        a("delete", tr("menu.delete"), lambda: self._editor("delete_selection"))
        a("select_all", tr("menu.select_all"), lambda: self._editor("select_all"), QKeySequence.StandardKey.SelectAll)
        a("split", tr("menu.split_playhead"), self.arrangement_split, "Ctrl+E")
        a("quantize", tr("menu.quantize"), lambda: self.piano.view.quantize(), "Ctrl+Q")
        a("separate", tr("menu.separate"), self.separate_selected)
        a("play", tr("menu.play"), self.toggle_play, "Space", icon_name="play")
        a("stop", tr("menu.stop"), self.stop, "Return", icon_name="stop")
        a("record", tr("menu.record"), self.toggle_record, "R", checkable=True, icon_name="record")
        a("to_start", tr("menu.to_start"), lambda: self.seek(0.0), "Home", icon_name="start")
        a("loop", tr("menu.loop"), self.set_loop, "L", checkable=True, icon_name="loop")
        a("metronome", tr("menu.metronome"), self.set_metronome, "M", checkable=True, icon_name="metronome")
        a("keyboard", tr("menu.keyboard"), self.set_piano, "Ctrl+K", checkable=True, icon_name="keyboard")
        a("tool_select", tr("tool.select"), lambda: self.ctx.set_tool("select"), "V")
        a("tool_draw", tr("tool.draw"), lambda: self.ctx.set_tool("draw"), "B")
        a("tool_erase", tr("tool.erase"), lambda: self.ctx.set_tool("erase"), "E")
        a("tool_split", tr("tool.split"), lambda: self.ctx.set_tool("split"), "C")
        a("zoom_in", tr("menu.zoom_in"), lambda: self.arrangement.zoom(1.25), "Ctrl+=")
        a("zoom_out", tr("menu.zoom_out"), lambda: self.arrangement.zoom(0.8), "Ctrl+-")
        a("zoom_fit", tr("menu.zoom_fit"), lambda: self.arrangement.zoom_to_fit(), "Ctrl+0")

    def _shortcut_alias(self, seq: str, slot) -> QAction:
        act = QAction(self)
        act.setShortcut(QKeySequence(seq))
        act.triggered.connect(slot)
        return act

    def _make_menus(self) -> None:
        A = self.actions_
        A["delete"].setShortcut(QKeySequence())  # Delete is handled by the focused editor
        mb = self.menuBar()
        m = mb.addMenu(tr("menu.file"))
        for k in ("new", "open"):
            m.addAction(A[k])
        self.recent_menu = m.addMenu(tr("menu.recent"))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        for k in ("save", "save_as"):
            m.addAction(A[k])
        m.addSeparator()
        for k in ("import_audio", "import_dawproject"):
            m.addAction(A[k])
        m.addSeparator()
        for k in ("export_audio", "export_midi", "export_dawproject"):
            m.addAction(A[k])
        m.addSeparator()
        m.addAction(A["quit"])

        m = mb.addMenu(tr("menu.edit"))
        self.undo_menu_action = A["undo"]
        self.redo_menu_action = A["redo"]
        for k in ("undo", "redo", None, "cut", "copy", "paste", "duplicate", "delete", "select_all", None,
                  "split", "quantize", None, "separate"):
            m.addAction(A[k]) if k else m.addSeparator()
        m.aboutToShow.connect(self._update_undo_texts)
        m.aboutToHide.connect(self._enable_undo)

        m = mb.addMenu(tr("menu.track"))
        m.addAction(tr("menu.add_synth"), lambda: self.add_instrument_track("synth", ""), "Ctrl+T")
        m.addAction(tr("menu.add_drums"), lambda: self.add_instrument_track("drums", ""))
        m.addAction(tr("menu.add_sampler"), lambda: self.add_instrument_track("sampler", ""))
        m.addAction(tr("menu.add_audio"), self.add_audio_track, "Ctrl+Shift+T")
        m.addAction(tr("menu.add_bus"), self.add_bus)
        pm = m.addMenu(tr("menu.add_plugin_track"))
        pm.aboutToShow.connect(lambda: (pm.clear(), fill_plugin_menu(pm, self.ctx.plugins, True, self.add_plugin_track)))
        m.addSeparator()
        m.addAction(tr("menu.duplicate_track"), self.duplicate_track)
        m.addAction(tr("menu.delete_track"), self.delete_track, "Ctrl+Delete")

        m = mb.addMenu(tr("menu.transport"))
        for k in ("play", "stop", "record", "to_start", None, "loop", "metronome", "keyboard"):
            m.addAction(A[k]) if k else m.addSeparator()
        m.addSeparator()
        m.addAction(tr("menu.panic"), self.engine.panic)

        m = mb.addMenu(tr("menu.view"))
        m.addAction(self.browser_dock.toggleViewAction())
        self.browser_dock.toggleViewAction().setShortcut(QKeySequence("Ctrl+B"))
        for i, key in enumerate(("tab.piano_roll", "tab.step_seq", "tab.mixer", "tab.devices")):
            m.addAction(tr(key), lambda i=i: self._show_tab(i), f"Alt+{i + 1}")
        m.addSeparator()
        for k in ("zoom_in", "zoom_out", "zoom_fit"):
            m.addAction(A[k])
        self.tempo_action = m.addAction(tr("menu.tempo_lane"))
        self.tempo_action.setCheckable(True)
        self.tempo_action.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self.tempo_action.toggled.connect(self._tempo_lane_toggled)
        follow = m.addAction(tr("menu.follow"))
        follow.setCheckable(True)
        follow.setChecked(self.follow)
        follow.toggled.connect(self._set_follow)
        m.addSeparator()
        tools = m.addMenu(tr("menu.tools"))
        for k in ("tool_select", "tool_draw", "tool_erase", "tool_split"):
            tools.addAction(A[k])

        m = mb.addMenu(tr("menu.options"))
        m.addAction(tr("menu.audio_settings"), self.audio_settings, "Ctrl+,")
        m.addAction(tr("menu.scan_plugins"), lambda: self.scan_plugins(False))
        m.addAction(tr("menu.rescan_plugins"), lambda: self.scan_plugins(True))
        lang = m.addMenu(tr("menu.language"))
        for code, name in LANGUAGES.items():
            act = lang.addAction(name, lambda c=code: self.set_language(c))
            act.setCheckable(True)
            act.setChecked(code == language())

        m = mb.addMenu(tr("menu.help"))
        m.addAction(tr("menu.shortcuts"), lambda: ShortcutsDialog(self).exec(), "F1")
        m.addAction(tr("menu.demo"), self.open_demo)
        m.addSeparator()
        m.addAction("♥ " + tr("menu.support"), lambda: QDesktopServices.openUrl(QUrl(SPONSORS_URL)))
        m.addAction(tr("menu.about"), lambda: AboutDialog(self).exec())

    def _show_tab(self, i: int) -> None:
        self.tabs.setCurrentIndex(i)
        self.tabs.currentWidget().setFocus()

    def _set_follow(self, on: bool) -> None:
        self.follow = on
        self.settings.setValue("view/follow", on)

    def _update_undo_texts(self) -> None:
        undo, redo = tr(self.doc.undo_label()), tr(self.doc.redo_label())
        self.actions_["undo"].setText(tr("menu.undo_what", what=undo) if undo else tr("menu.undo"))
        self.actions_["redo"].setText(tr("menu.redo_what", what=redo) if redo else tr("menu.redo"))
        self.actions_["undo"].setEnabled(self.doc.can_undo())
        self.actions_["redo"].setEnabled(self.doc.can_redo())

    def _enable_undo(self) -> None:
        """Only the open menu shows them grey: Ctrl+Z would stay dead after the next edit, until it is opened again."""
        self.actions_["undo"].setEnabled(True)
        self.actions_["redo"].setEnabled(True)

    def _editor(self, method: str) -> None:
        w = QApplication.focusWidget()
        if isinstance(w, QLineEdit) or (isinstance(w, QAbstractSpinBox) and method in ("cut", "copy", "paste", "select_all")):
            if isinstance(w, QLineEdit) and hasattr(w, method.replace("select_all", "selectAll")):
                getattr(w, method.replace("select_all", "selectAll"))()
            return
        ed = self.piano.view if self.piano.view.hasFocus() else self.active_editor
        if ed is self.arrangement or ed is self.piano.view:
            fn = getattr(ed, method, None)
            if fn:
                fn()

    def separate_selected(self) -> None:
        """Separate the selected audio clip into tracks (the Edit menu; the clip's own menu does the same)."""
        chosen = (c for t in self.doc.project.tracks for c in t.clips if c.id in self.ctx.selected_clips)
        clip = next((c for c in chosen if isinstance(c, AudioClip)), None)
        if clip is None:
            self.message(tr("hint.select_audio_clip"))
        else:
            self.separation.ask(clip.id)

    def arrangement_split(self) -> None:
        self.arrangement.split_at_playhead()

    # ---- startup / audio ---------------------------------------------------------------------
    def _startup(self, open_path: str | None) -> None:
        auto = app_dir("autosave") / f"autosave{PROJECT_EXT}"
        clean = self.settings.value("session/clean", True, type=bool)
        self.settings.setValue("session/clean", False)
        if open_path and Path(open_path).is_file():
            self.load(open_path)
        elif auto.is_file() and not clean and QMessageBox.question(
                self, APP_NAME, tr("msg.recover")) == QMessageBox.StandardButton.Yes:
            if self.load(str(auto)):
                self.doc.path = None
                self.doc.dirty = True
            else:
                self._keep_unrecovered(auto)
        elif not self.settings.value("session/seen_demo", False, type=bool):
            build_demo(self.doc)
            self.settings.setValue("session/seen_demo", True)
        else:
            new_project_template(self.doc)
        self._after_load()

    def _keep_unrecovered(self, auto: Path) -> None:
        """A recovery that can't open now (a full disk, say) must not lose the work: the next autosave or a
        normal close would replace or delete the file. Keep it under a dated name and say where."""
        kept = auto.with_name(f"unrecovered-{time.strftime('%Y%m%d-%H%M%S')}{PROJECT_EXT}")
        try:
            auto.replace(kept)
        except OSError as exc:
            self.message(tr("msg.open_failed", err=str(exc)))
            return
        command = f"{tr('menu.file')} → {tr('menu.open')}".replace("&", "")
        show_message(self, QMessageBox.Icon.Information, tr("msg.recovery_kept", path=str(kept), command=command))

    def _after_load(self) -> None:
        self.separation.stop()  # its clip was in the last project
        p = self.doc.project
        self.ctx.store.keep_only({s.path for s in p.samples.values()})
        self._beside.clear()
        self.ctx.selected_track = p.tracks[0].id if p.tracks else ""
        self.engine.live_target = self.ctx.selected_track
        self.engine.set_position(0.0)
        self.ctx.selectionChanged.emit()
        self.actions_["loop"].blockSignals(True)
        self.actions_["loop"].setChecked(p.loop_enabled)
        self.actions_["loop"].blockSignals(False)
        self._update_title()
        self._close_editors()
        if p.tempo_points:
            self._tempo_lane_toggled(True)
        QTimer.singleShot(0, self.arrangement.zoom_to_fit)
        for t in p.all_tracks():
            for d in ([t.instrument] if t.instrument else []) + t.effects:
                if d.id in self.engine.plugin_errors:
                    report_plugin_error(self.ctx, d.id, d.data.get("name", "?"))

    def _tempo_lane_toggled(self, on: bool) -> None:
        self.arrangement.set_tempo_visible(on)
        if self.tempo_action.isChecked() != on:
            self.tempo_action.blockSignals(True)
            self.tempo_action.setChecked(on)
            self.tempo_action.blockSignals(False)

    # ---- plug-ins ---------------------------------------------------------------------------
    def scan_plugins(self, force: bool) -> None:
        if self._scan is not None:
            return
        self.message(tr("status.scan_start"))
        w = ScanWorker(self.ctx.plugins, force)
        w.progressed.connect(lambda text: self.status_msg.setText(text))
        w.done.connect(self._scan_done)
        self._scan = w
        w.start()

    def _scan_done(self, n: int) -> None:
        self._scan = None
        self.browser.refresh_plugins()
        failed = self.ctx.plugins.failed()
        self.message(tr("label.plugins_found", n=n) + (" · " + tr("label.plugins_failed", n=len(failed)) if failed else ""))

    def use_plugin(self, info) -> None:
        if info.instrument:
            self.add_plugin_track(info)
            return
        t = self.ctx.track()
        if t is None:
            self.message(tr("hint.select_track"))
            return
        d = plugin_device(info, "effect")
        self.doc.insert_device(t.id, d)
        report_plugin_error(self.ctx, d.id, info.name)
        self.tabs.setCurrentWidget(self.devices)

    def add_plugin_track(self, info) -> None:
        d = plugin_device(info, "instrument")
        t = self.doc.add_device_track(d, info.name[:32], self._insert_index())
        self.ctx.select_track(t.id)
        self.tabs.setCurrentWidget(self.devices)
        report_plugin_error(self.ctx, d.id, info.name)

    def open_plugin_editor(self, device_id: str) -> None:
        ed = self.editors.get(device_id)
        if ed is not None and ed.isVisible():
            ed.raise_()
            ed.activateWindow()
            return
        w = self.engine.plugin(device_id)
        if w is None or w.inst is None:
            self.message(tr("msg.no_editor"))
            return
        name = w.inst.info.name
        ed = PluginEditor(w, name, self)
        if not ed.open():
            ed.close()
            self.message(tr("msg.no_editor"))
            return
        ed.destroyed.connect(lambda *_a, did=device_id: self.editors.pop(did, None))
        self.editors[device_id] = ed

    def _close_editors(self) -> None:
        for did, ed in list(self.editors.items()):
            w = self.engine.plugin(did)
            if w is None or w is not ed.wrapper or w.inst is None:
                ed.opened = False  # the instance is gone; nothing to detach
                ed.close()
                self.editors.pop(did, None)

    def _plugin_tick(self) -> None:
        changes = self.engine.plugin_idle()
        if not changes:
            return
        p = self.doc.project
        devices = {d.id: d for t in p.all_tracks() for d in ([t.instrument] if t.instrument else []) + t.effects}
        for did, pid, v in changes:
            d = devices.get(did)
            if d is not None:
                d.params[pid] = v
        self.doc.dirty = True
        self.ctx.changed.emit({"params"})

    def start_audio(self) -> None:
        s = self.settings
        out = s.value("audio/output", None)
        out = int(out) if out not in (None, "", "None") else preferred_output_device()
        inp = s.value("audio/input", None)
        self.engine.input_device = int(inp) if inp not in (None, "", "None") else None
        self.engine.metronome_gain = float(s.value("audio/click", 0.5))
        ok = self.engine.open_stream(out)
        if not ok and out is not None:
            ok = self.engine.open_stream(None)
        self.status_dev.setText(f"{self.engine.device_name}  ·  {self.engine.sr} Hz  ·  {self.engine.block}"
                                if ok else tr("status.no_audio"))
        if not ok:
            self.message(tr("msg.no_audio", err=self.engine.error[:160]))
        midi_idx = int(s.value("midi/input", -1))
        if midi_idx >= 0:
            self.midi.open(midi_idx, self._on_midi)

    def audio_settings(self) -> None:
        try:
            dlg = AudioSettingsDialog(self.ctx, self.midi, self)
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, tr("msg.no_audio", err=str(exc)))
            return
        if not dlg.exec():
            return
        v = dlg.values()
        s = self.settings
        s.setValue("audio/output", v["output"])
        s.setValue("audio/input", v["input"])
        s.setValue("audio/sr", v["sr"])
        s.setValue("audio/block", v["block"])
        s.setValue("midi/input", v["midi"])
        s.setValue("audio/click", v["click"])
        old_asio = str(s.value("audio/asio", "false")).lower() in ("true", "1")
        if v["asio"] != old_asio:
            s.setValue("audio/asio", v["asio"])
            s.setValue("audio/output", None)  # device numbers change when ASIO drivers are listed
            s.setValue("audio/input", None)
            QMessageBox.information(self, APP_NAME, tr("msg.asio_restart"))
        self.engine.metronome_gain = v["click"]
        self.engine.input_device = v["input"]
        playing = self.engine.playing
        self.engine.stop()
        if v["sr"] != self.engine.sr:
            self.engine.close_stream()
            self.engine.set_sample_rate(v["sr"])
            self.engine.rebuild(self.doc.project)
        ok = self.engine.open_stream(v["output"], v["sr"], v["block"])
        self.status_dev.setText(f"{self.engine.device_name}  ·  {self.engine.sr} Hz  ·  {self.engine.block}"
                                if ok else tr("status.no_audio"))
        if not ok:
            QMessageBox.warning(self, APP_NAME, tr("msg.no_audio", err=self.engine.error))
        if v["midi"] is not None and v["midi"] >= 0:
            if not self.midi.open(v["midi"], self._on_midi):
                self.message(tr("msg.midi_failed"))
        else:
            self.midi.close()
        if playing:
            self.engine.play()

    def _on_midi(self, status: int, d1: int, d2: int) -> None:
        kind = status & 0xF0
        tid = self.engine.live_target or self.ctx.preview_track()
        if not tid:
            return
        if kind == 0x90 and d2 > 0:
            self.engine.note(tid, True, d1, d2 / 127.0)
        elif kind == 0x80 or (kind == 0x90 and d2 == 0):
            self.engine.note(tid, False, d1)

    # ---- periodic UI update -----------------------------------------------------------------------
    def _let_go(self) -> None:
        """End a drag whose release went elsewhere: to a dialog (F1, Ctrl+S), a menu, another program. Its edit would stay
        open, and nothing that is done after it would be shown, played or undone; or the view would go on dragging
        without a button."""
        if self.doc.in_transaction:
            self.doc.commit("all")
        for view in (self.arrangement, self.piano.view, self.steps.grid):
            view.let_go()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self._let_go()  # a dialog of the system never tells Qt about the release

    def _tick(self) -> None:
        if QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            self._let_go()  # a menu took it: the window stays active
        eng = self.engine
        levels = eng.meters()
        self.transport.tick(levels.get("master"))
        beat = eng.beat()
        if beat != self._last_beat or eng.playing:
            self.arrangement.update_playhead(beat, self.follow and eng.playing)
            if self.piano.isVisible():
                self.piano.view.viewport().update()
            self.steps.tick()
            self._last_beat = beat
        self.arrangement.levels = levels
        self.mixer.feed(levels)
        self._plugin_tick()
        if self.editors:
            self._close_editors()
        if eng.error and eng.error != self._error_shown:
            self._error_shown = eng.error
            self.message(eng.error)
        if (unwarped := eng.unwarped) != self._unwarped_shown:
            self._unwarped_shown = unwarped
            if unwarped:
                self.message(tr("msg.warp_memory", names=", ".join(unwarped[:3])), 12_000)

    def message(self, text: str, ms: int = 6000) -> None:
        self.status_msg.setText(text)
        QTimer.singleShot(ms, lambda t=text: self.status_msg.setText("") if self.status_msg.text() == t else None)

    def _on_changed(self, scopes) -> None:
        if "live" in scopes:
            return
        self._update_title()
        if scopes & {"structure", "all"} and self.editors:
            self._close_editors()
        if scopes & {"transport", "all"}:
            a = self.actions_["loop"]
            a.blockSignals(True)
            a.setChecked(self.doc.project.loop_enabled)
            a.blockSignals(False)

    def _update_title(self) -> None:
        name = Path(self.doc.path).stem if self.doc.path else self.doc.project.name
        self.setWindowTitle(f"{name}{' •' if self.doc.dirty else ''} — {APP_NAME}")

    def _on_clip_opened(self, clip_id: str) -> None:
        f = self.doc.project.find_clip(clip_id)
        if f and f[0].instrument and f[0].instrument.kind == "drums" and self.tabs.currentWidget() is self.steps:
            return
        self.tabs.setCurrentWidget(self.piano)

    # ---- transport -----------------------------------------------------------------------------------
    def toggle_play(self) -> None:
        if self.engine.playing:
            if self.engine.recording:
                self._finish_recording()
            self.engine.stop()
        else:
            self.engine.play()
        self.transport.set_playing(self.engine.playing, self.actions_["play"])

    def stop(self) -> None:
        if self.engine.recording:
            self._finish_recording()
        if not self.engine.playing:
            p = self.doc.project
            self.seek(p.loop_start if p.loop_enabled and self.engine.beat() > p.loop_start + 1e-6 else 0.0)
        self.engine.stop()
        self.transport.set_playing(False, self.actions_["play"])

    def seek(self, beat: float) -> None:
        self.engine.set_position(beat)
        self.arrangement.ensure_visible(beat)
        self.arrangement.viewport().update()

    def set_loop(self, on: bool) -> None:
        p = self.doc.project
        if p.loop_enabled != on:
            with self.doc.edit(tr("undo.loop"), "transport"):
                p.loop_enabled = on
                if on and p.loop_end <= p.loop_start:
                    p.loop_start, p.loop_end = 0.0, p.beats_per_bar() * 4

    def set_metronome(self, on: bool) -> None:
        self.engine.metronome = on

    def set_piano(self, on: bool) -> None:
        self.piano_on = on
        if on:  # and only then: every event of every widget goes through it, which made all of the window a third slower
            QApplication.instance().installEventFilter(self)
        else:
            QApplication.instance().removeEventFilter(self)
            self._release_held()
        self.message(tr("msg.keyboard_on") if on else tr("msg.keyboard_off"))

    def _release_held(self) -> None:
        tid = self.ctx.preview_track()
        for pitch in self._held.values():
            self.engine.note(tid, False, pitch)
        self._held.clear()

    def _piano_key(self, e) -> bool:
        ch = e.text().upper()
        return bool(ch) and (ch in LOWER_KEYS or ch in UPPER_KEYS or ch in "[]")

    def eventFilter(self, obj, e) -> bool:
        t = e.type()
        if (self.piano_on and t == QEvent.Type.ShortcutOverride and self.isActiveWindow()
                and not e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
                and self._piano_key(e) and not isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox))):
            e.accept()
            return True
        if self.piano_on and t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and self.isActiveWindow():
            if e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
                return False
            if isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox)):
                return False
            ch = e.text().upper()
            key = e.key()
            if t == QEvent.Type.KeyPress and ch in ("[", "]") and not e.isAutoRepeat():
                self.octave = max(0, min(108, self.octave + (12 if ch == "]" else -12)))
                self.message(tr("msg.octave", n=self.octave // 12 - 1))
                return True
            offset = None
            if ch and ch in LOWER_KEYS:
                offset = LOWER_KEYS.index(ch)
            elif ch and ch in UPPER_KEYS:
                offset = 12 + UPPER_KEYS.index(ch)
            if offset is None:
                held_key = self._held.get(key)
                if t == QEvent.Type.KeyRelease and held_key is not None:
                    self.engine.note(self.ctx.preview_track(), False, self._held.pop(key))
                    return True
                return False
            if e.isAutoRepeat():
                return True
            tid = self.ctx.preview_track()
            if t == QEvent.Type.KeyPress:
                pitch = self.octave + offset
                if key not in self._held and tid and pitch <= 127:  # MIDI ends there, the top octave's keys go further
                    self._held[key] = pitch
                    self.engine.note(tid, True, pitch, 0.85)
            else:
                pitch = self._held.pop(key, None)
                if pitch is not None:
                    self.engine.note(tid, False, pitch)
            return True
        return super().eventFilter(obj, e)

    # ---- recording -------------------------------------------------------------------------------
    def toggle_record(self, on: bool) -> None:
        if not on:
            if self.engine.recording:
                self._finish_recording()
            return
        p = self.doc.project
        audio = [t for t in p.tracks if t.kind == AUDIO and t.arm]
        midi = {t.id for t in p.tracks if t.kind == INSTRUMENT and t.arm}
        sel = self.ctx.track()
        if not audio and not midi and sel:
            if sel.kind == INSTRUMENT:
                midi = {sel.id}
            elif sel.kind == AUDIO:
                audio = [sel]
        if not audio and not midi:
            QMessageBox.information(self, APP_NAME, tr("msg.arm_first"))
            self._set_record_checked(False)
            return
        self._rec_audio_tracks = [t.id for t in audio]
        err = self.engine.start_recording(bool(audio), midi)
        if err:
            self.message(tr("msg.no_input", err=err[:160]))
            if not midi:
                self.engine.stop_recording()
                self._set_record_checked(False)
                return
        if not self.engine.playing:
            self.engine.play()
            self.transport.set_playing(True, self.actions_["play"])
        self.message(tr("msg.recording"))

    def _set_record_checked(self, on: bool) -> None:
        a = self.actions_["record"]
        a.blockSignals(True)
        a.setChecked(on)
        a.blockSignals(False)

    def _finish_recording(self) -> None:
        import soundfile as sf

        res = self.engine.stop_recording()
        self._set_record_checked(False)
        p = self.doc.project
        beat_of = self.engine.sample_to_beat
        sr = self.engine.sr
        with self.doc.edit(tr("menu.record"), "content"):
            if res.audio is not None and len(res.audio) > sr // 20:
                path = app_dir("recordings") / f"rec-{new_id()}.wav"
                sf.write(str(path), res.audio, sr, subtype="PCM_24")
                self.ctx.store.put(str(path), res.audio.astype("float32"))
                s = Sample(new_id(), f"Rec {len(p.samples) + 1}", str(path))
                p.samples[s.id] = s
                for tid in getattr(self, "_rec_audio_tracks", []):
                    t = p.track(tid)
                    if t:
                        start = beat_of(res.start_sample)
                        t.clips.append(AudioClip(new_id(), s.id, start, 0.0, len(res.audio) / sr,
                                                 source_bpm=p.tempo_map().bpm_at(start)))
            by_track: dict[str, list] = {}
            for tid, pitch, st, en, vel in res.notes:
                b0 = beat_of(st)
                by_track.setdefault(tid, []).append((pitch, b0, beat_of(en) - b0, vel))
            bpb = p.beats_per_bar()
            for tid, notes in by_track.items():
                t = p.track(tid)
                if not t:
                    continue
                start = math.floor(min(n[1] for n in notes) / bpb) * bpb
                end = math.ceil(max(n[1] + n[2] for n in notes) / bpb + 1e-9) * bpb
                pat = Pattern(new_id(), f"Rec {len(p.patterns) + 1}", end - start,
                              [Note(pt, s0 - start, max(0.03, ln), v) for pt, s0, ln, v in notes])
                p.patterns[pat.id] = pat
                t.clips.append(MidiClip(new_id(), pat.id, start, end - start))
        self.message(tr("msg.recorded"))

    # ---- tracks -------------------------------------------------------------------------------------
    def _insert_index(self) -> int:
        p = self.doc.project
        t = self.ctx.track()
        return p.tracks.index(t) + 1 if t in p.tracks else len(p.tracks)

    def add_instrument_track(self, kind: str, preset: str) -> None:
        name = preset.split(" · ")[0] if preset and preset != "Init" else None
        t = self.doc.add_track(INSTRUMENT, kind, name, self._insert_index())
        if preset and kind == "synth":
            with self.doc.edit(tr("label.preset"), "params", "structure"):
                t.instrument.params.update(SYNTH_PRESETS.get(preset, {}))
        self.ctx.select_track(t.id)
        self.tabs.setCurrentWidget(self.devices if kind != "drums" else self.steps)

    def add_audio_track(self) -> None:
        t = self.doc.add_track(AUDIO, index=self._insert_index())
        self.ctx.select_track(t.id)

    def add_bus(self) -> None:
        t = self.doc.add_track(BUS)
        self.ctx.select_track(t.id)

    def duplicate_track(self) -> None:
        if self.ctx.selected_track:
            self.engine.collect_plugin_states(self.doc.project)
            t = self.doc.duplicate_track(self.ctx.selected_track)
            if t:
                self.ctx.select_track(t.id)

    def delete_track(self) -> None:
        t = self.ctx.track()
        if t and t.kind != "master":
            self.doc.remove_track(t.id)

    # ---- undo ------------------------------------------------------------------------------------------
    def undo(self) -> None:
        w = QApplication.focusWidget()
        if isinstance(w, QLineEdit) and w.isUndoAvailable():
            w.undo()
            return
        label = self.doc.undo()
        self.message(tr("msg.undone", what=tr(label)) if label else tr("msg.nothing_undo"))

    def redo(self) -> None:
        label = self.doc.redo()
        self.message(tr("msg.redone", what=tr(label)) if label else tr("msg.nothing_redo"))

    # ---- files ------------------------------------------------------------------------------------------
    def _switch_to(self, project: Project, path: str | None = None) -> None:
        """Open `project`. If that fails, the project that was open comes back and the error goes on to the caller."""
        self.engine.collect_plugin_states(self.doc.project)  # for its return…
        removed = dict(self.engine.saved_states)  # …and those of deleted plug-ins, which Undo may bring back
        self.engine.forget()
        self.ctx.store.keep_only({s.path for s in project.samples.values()})  # first: the new audio needs the room
        try:
            self.doc.reset(project, path)
        except Exception:
            self.engine.saved_states.update(removed)
            raise

    def _halt(self) -> None:
        self.engine.stop()
        self.transport.set_playing(False, self.actions_["play"])

    def _confirm_discard(self) -> bool:
        if self.engine.recording:  # the take belongs to this project, and to the question
            self.stop()
        if not self.separation.may_stop():
            return False
        if not self.doc.dirty:
            return True
        r = QMessageBox.question(self, APP_NAME, tr("msg.save_changes"),
                                 QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                 QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            return self.save()
        return r == QMessageBox.StandardButton.Discard

    def new_project(self) -> None:
        if self._confirm_discard():
            self._halt()
            self.engine.forget()
            new_project_template(self.doc)
            self._after_load()

    def open_demo(self) -> None:
        if self._confirm_discard():
            self._halt()
            self.engine.forget()
            build_demo(self.doc)
            self._after_load()

    def open_dialog(self) -> None:
        if not self._confirm_discard():
            return
        last = self.settings.value("dirs/projects", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, tr("menu.open"), last, f"{APP_NAME} (*{PROJECT_EXT})")
        if path and self.load(path):  # a refused file leaves the open project, its view and playhead alone
            self._after_load()

    def load(self, path: str) -> bool:
        """Open a project. If anything about it fails, the open project stays as it was and the user is told why."""
        folder = self._temp_dir("projects")
        try:
            self._halt()
            self._switch_to(load_project(path, folder), path)
        except Exception as exc:
            self._drop_temp_dir(folder)
            show_message(self, QMessageBox.Icon.Critical, open_error_text(exc))
            return False
        self._add_recent(path)
        self.settings.setValue("dirs/projects", str(Path(path).parent))
        self._report_unusable_samples()
        return True

    def _report_unusable_samples(self) -> None:
        """After opening: name the samples whose file is gone or couldn't be decoded (damaged, or far bigger in
        memory than on disk); their clips stay silent."""
        store = self.ctx.store
        bad = [s.name for s in self.doc.project.samples.values() if not Path(s.path).is_file() or store.failed(s.path)]
        if bad:
            self.message(tr("msg.missing_samples", names=", ".join(bad[:5])))

    def save(self) -> bool:
        if not self.doc.path or Path(self.doc.path).parent == app_dir("autosave"):
            return self.save_as()
        return self._save_to(self.doc.path)

    def save_as(self) -> bool:
        last = self.settings.value("dirs/projects", str(Path.home()))
        name = safe_file_stem(self.doc.project.name)
        path, _ = QFileDialog.getSaveFileName(self, tr("menu.save_as"), str(Path(last) / f"{name}{PROJECT_EXT}"),
                                              f"{APP_NAME} (*{PROJECT_EXT})")
        if not path:
            return False
        path = str(Path(path).with_suffix(PROJECT_EXT))
        self.doc.project.name = Path(path).stem
        return self._save_to(path)

    def _save_to(self, path: str) -> bool:
        """Save the project. One that has grown too big to open again goes to a new file beside `path`: the last version
        that opens stays there, and the project doesn't count as saved."""
        target, too_big = Path(path), ""
        try:
            check_opens_again(self.doc.project)
        except InvalidProject as exc:
            target, too_big = self._beside.setdefault(path, free_name(target)), exc.where
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            self.engine.collect_plugin_states(self.doc.project)
            missing = save_project(self.doc.project, target)
        except Exception as exc:
            show_message(self, QMessageBox.Icon.Critical, tr("msg.save_failed", err=str(exc)))
            return False
        finally:
            QApplication.restoreOverrideCursor()
        if too_big:
            show_message(self, QMessageBox.Icon.Warning, tr("msg.saved_too_big", where=too_big, name=target.name))
            return False
        self.doc.path = path
        self.doc.dirty = False
        self._add_recent(path)
        self.settings.setValue("dirs/projects", str(Path(path).parent))
        self._update_title()
        self.message(tr("msg.saved", name=Path(path).name))
        if missing:
            show_message(self, QMessageBox.Icon.Warning, tr("msg.missing_samples", names=", ".join(missing[:8])))
        return True

    @staticmethod
    def _log(text: str) -> Path | None:
        """Write details for a bug report, and return the file: the user is told where they are."""
        try:
            return append_error_log(app_dir("logs"), text)
        except OSError:
            return None

    def _touch_temp_dirs(self) -> None:
        for d in self._temp_dirs:
            try:
                os.utime(d)
            except OSError:
                pass  # removed meanwhile: nothing to keep

    def _autosave(self) -> None:
        self._touch_temp_dirs()  # this window still uses them: sweep_cache in another window leaves them
        if not self.doc.dirty or self.doc.in_transaction:
            return
        try:
            check_opens_again(self.doc.project)  # else the last autosave, which opens, is worth more
            self.engine.collect_plugin_states(self.doc.project)
            save_project(self.doc.project, app_dir("autosave") / f"autosave{PROJECT_EXT}")
        except Exception:
            pass

    def _temp_dir(self, kind: str) -> Path:
        """A new folder for audio a load or import unpacks; its own per load, so two windows never share one."""
        d = app_dir("cache", kind, new_id())
        self._temp_dirs.append(d)
        return d

    def _drop_temp_dir(self, folder: Path) -> None:
        """After a failed open: nothing of what it unpacked stays, on disk or in memory."""
        self.ctx.store.keep_only({s.path for s in self.doc.project.samples.values()})
        self._remove_temp_dir(folder)

    def _drop_parts(self, folder: Path) -> None:
        """After a separation that came to nothing. The audio that only Undo still needs stays in memory."""
        self.ctx.store.forget(folder)
        self._remove_temp_dir(folder)

    def _remove_temp_dir(self, folder: Path) -> None:
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():  # a virus scanner may hold a file: closing the window tries again
            self._temp_dirs.remove(folder)

    def _remove_temp_dirs(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    def _add_recent(self, path: str) -> None:
        if Path(path).parent == app_dir("autosave"):
            return
        rec = self.settings.value("recent", []) or []
        rec = [rec] if isinstance(rec, str) else list(rec)
        rec = [path] + [r for r in rec if r != path]
        self.settings.setValue("recent", rec[:10])

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        rec = self.settings.value("recent", []) or []
        rec = [rec] if isinstance(rec, str) else rec
        for r in rec:
            if Path(r).is_file():
                act = self.recent_menu.addAction(no_mnemonic(Path(r).name), lambda r=r: self._open_recent(r))
                act.setToolTip(plain_tip(r))
        if self.recent_menu.isEmpty():
            self.recent_menu.addAction(tr("label.empty")).setEnabled(False)

    def _open_recent(self, path: str) -> None:
        if self._confirm_discard() and self.load(path):
            self._after_load()

    # ---- import / export ------------------------------------------------------------------------------
    def import_dialog(self) -> None:
        last = self.settings.value("dirs/samples", str(Path.home()))
        exts = " ".join(f"*{e}" for e in AUDIO_EXTENSIONS + MIDI_EXT)
        paths, _ = QFileDialog.getOpenFileNames(self, tr("menu.import_audio"), last,
                                                f"{tr('filter.audio_midi')} ({exts})")
        if paths:
            self.settings.setValue("dirs/samples", str(Path(paths[0]).parent))
            self.import_files(paths, self.ctx.selected_track, self.engine.beat())

    def import_files(self, paths: list, track_id: str, beat: float) -> None:
        p = self.doc.project
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        failed, too_big = [], ""
        try:
            with self.doc.edit(tr("menu.import_audio"), "structure", "content"):
                target = p.track(track_id) if track_id else None
                for path in paths:
                    ext = Path(path).suffix.lower()
                    if ext in MIDI_EXT:
                        self._import_midi(path, target if target and target.kind == INSTRUMENT else None, beat)
                        target = None
                        continue
                    sd = self.ctx.store.load(path)
                    if sd is None:
                        failed.append(Path(path).name)
                        continue
                    if target is None or target.kind != AUDIO:
                        target = self.doc.add_track(AUDIO, name=Path(path).stem[:32], index=self._insert_index())
                    s = self.doc.add_sample(path, Path(path).stem)
                    target.clips.append(AudioClip(new_id(), s.id, beat, 0.0, sd.duration))
                    self.ctx.select_track(target.id)
                    target = None
                check_opens_again(p)  # or the edit is taken back: a saved project must open again
        except InvalidProject as exc:
            too_big = exc.where
        finally:
            QApplication.restoreOverrideCursor()
        if too_big:
            self.message(tr("msg.import_too_big", where=too_big), 12_000)
        elif failed:
            self.message(tr("msg.cant_read", name=", ".join(failed)))

    def _import_midi(self, path: str, target, beat: float) -> None:
        try:
            data = read_midi(path)
        except Exception:  # whatever is wrong with it, in Python's words
            self.message(tr("msg.cant_read", name=Path(path).name))
            return
        p = self.doc.project
        if not any(t.clips for t in p.tracks):
            p.bpm = data.bpm
            p.numerator, p.denominator = data.numerator, data.denominator
        bpb = p.beats_per_bar()
        for i, mt in enumerate(data.tracks):
            if not mt.notes:
                continue
            t = target if (i == 0 and target is not None) else self.doc.add_track(
                INSTRUMENT, "drums" if mt.channel == 9 else "synth", mt.name[:32] or None, self._insert_index())
            end = max(n.end for n in mt.notes)
            length = max(bpb, math.ceil(end / bpb) * bpb)
            pat = Pattern(new_id(), mt.name[:32] or f"MIDI {i + 1}", length, list(mt.notes))
            p.patterns[pat.id] = pat
            t.clips.append(MidiClip(new_id(), pat.id, beat, length))

    def import_dawproject_dialog(self) -> None:
        if not self._confirm_discard():
            return
        last = self.settings.value("dirs/projects", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, tr("menu.import_dawproject"), last, "DAWproject (*.dawproject)")
        if not path:
            return
        folder = self._temp_dir("dawproject")
        try:
            proj = import_dawproject(path, str(folder))
            self._halt()
            self._switch_to(proj)
        except Exception as exc:
            self._drop_temp_dir(folder)
            show_message(self, QMessageBox.Icon.Critical, open_error_text(exc, "DAWproject"))
            return
        self.doc.dirty = True
        self._after_load()
        self._report_unusable_samples()

    def export_midi(self) -> None:
        last = self.settings.value("dirs/export", str(Path.home()))
        path, _ = QFileDialog.getSaveFileName(self, tr("menu.export_midi"),
                                              str(Path(last) / f"{safe_file_stem(self.doc.project.name)}.mid"), "MIDI (*.mid)")
        if path:
            n = project_to_midi(self.doc.project, path)
            self.message(tr("msg.exported", name=Path(path).name) + f" ({n})")

    def export_dawproject_dialog(self) -> None:
        last = self.settings.value("dirs/export", str(Path.home()))
        path, _ = QFileDialog.getSaveFileName(self, tr("menu.export_dawproject"),
                                              str(Path(last) / f"{safe_file_stem(self.doc.project.name)}.dawproject"),
                                              "DAWproject (*.dawproject)")
        if not path:
            return
        info = {}
        for sid, s in self.doc.project.samples.items():
            try:
                info[sid] = audio_info(s.path)
            except Exception:
                pass
        try:
            export_dawproject(self.doc.project, path, info)
            self.message(tr("msg.exported", name=Path(path).name))
        except Exception as exc:
            show_message(self, QMessageBox.Icon.Critical, str(exc))

    def export_audio(self) -> None:
        if not any(t.clips for t in self.doc.project.tracks):
            QMessageBox.information(self, APP_NAME, tr("msg.nothing_export"))
            return
        dlg = ExportDialog(self.ctx, self)
        if not dlg.exec():
            return
        opts = dlg.values()
        self.engine.collect_plugin_states(self.doc.project)
        snapshot = Project.from_dict(self.doc.project.to_dict())
        worker, why = None, tr("msg.no_memory")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            worker = RenderWorker(snapshot, opts, self.engine.plugin_lookup)  # loads the render's plug-ins
        except WarpMemoryError as exc:
            why = tr("msg.warp_memory", names=", ".join(exc.names[:5]))
        except MemoryError:
            pass  # `why` says so
        finally:
            QApplication.restoreOverrideCursor()
        if worker is None:  # after the wait cursor is gone
            show_message(self, QMessageBox.Icon.Critical, tr("msg.export_failed", err=why))
            return
        prog = QProgressDialog(tr("msg.rendering"), tr("btn.cancel"), 0, 100, self)
        prog.setWindowTitle(tr("dlg.export"))
        prog.setMinimumDuration(0)
        prog.setValue(0)
        worker.progressed.connect(prog.setValue)
        prog.canceled.connect(lambda: setattr(worker, "cancelled", True))

        def finished(err: str, files: list) -> None:
            prog.close()
            self._worker = None
            if err == "cancelled":
                self.message(tr("msg.cancelled"))
            elif err:
                show_message(self, QMessageBox.Icon.Critical, tr("msg.export_failed", err=err))
            else:
                self.message(tr("msg.exported", name=", ".join(Path(f).name for f in files[:3])))
                folder = str(Path(files[0]).parent) if files else ""
                if folder and QMessageBox.question(self, APP_NAME, tr("msg.open_folder")) == \
                        QMessageBox.StandardButton.Yes:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

        worker.done.connect(finished)
        self._worker = worker
        worker.start()

    # ---- language / close ------------------------------------------------------------------------------
    def set_language(self, code: str) -> None:
        self.settings.setValue("ui/language", code)
        QMessageBox.information(self, APP_NAME, tr("msg.restart_language"))

    def closeEvent(self, e) -> None:
        if not self._confirm_discard():
            e.ignore()
            return
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/state", self.saveState())
        self.settings.setValue("session/clean", True)
        self.timer.stop()
        for ed in list(self.editors.values()):
            ed.close()
        if self._scan is not None:
            self._scan.cancelled = True
            self._scan.wait(3000)
        self.separation.stop()
        self.midi.close()
        self.engine.stop()
        self.engine.close_stream()
        auto = app_dir("autosave") / f"autosave{PROJECT_EXT}"
        auto.unlink(missing_ok=True)
        self._remove_temp_dirs()  # the project file holds its own copy of everything unpacked
        e.accept()

