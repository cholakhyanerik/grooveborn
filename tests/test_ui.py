import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Windows and macOS: the offscreen platform finds no fonts by itself, and text sizes (layouts) would be wrong.
# Linux uses fontconfig and needs nothing.
_FONT_DIRS = {"win32": Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", "darwin": Path("/System/Library/Fonts")}
if sys.platform in _FONT_DIRS and _FONT_DIRS[sys.platform].is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", str(_FONT_DIRS[sys.platform]))
pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def window(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtWidgets import QApplication

    QCoreApplication.setOrganizationName("GroovebornTest")
    QCoreApplication.setApplicationName("GroovebornTest")
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path_factory.mktemp("cfg")))
    app = QApplication.instance() or QApplication([])
    from grooveborn.audio.engine import Engine
    from grooveborn.audio.samples import SampleStore
    from grooveborn.core.document import Document
    from grooveborn.ui import main_window, theme
    from grooveborn.ui.context import Context
    from grooveborn.ui.main_window import MainWindow

    appdata = tmp_path_factory.mktemp("appdata")

    def app_dir(*parts):
        d = appdata.joinpath(*parts)
        d.mkdir(parents=True, exist_ok=True)
        return d

    theme.apply(app)
    with pytest.MonkeyPatch.context() as mp:
        # Offline (tests.md): the window never opens the sound card or writes to the user's app-data folder.
        mp.setattr(main_window, "app_dir", app_dir)
        mp.setattr(MainWindow, "start_audio", lambda self: None)
        store = SampleStore(48000)
        ctx = Context(Document(), Engine(store, 48000, 512), store, QSettings(QSettings.Format.IniFormat,
                                                                                 QSettings.Scope.UserScope, "t", "t"))
        w = MainWindow(ctx)
        w.resize(1400, 900)
        w.show()
        app.processEvents()
        yield w, app
        w.doc.dirty = False
        w.close()
        ctx.engine.shutdown()


def test_keys_go_to_the_arrangement_at_start(window):
    """Space right after launch plays the demo: the tempo box used to have the focus and took the key.

    Keep it the first test that uses `window` (pytest runs a file in order): it checks the start-up state."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    w, app = window
    assert app.focusWidget() is w.arrangement
    QTest.keyClick(w.arrangement, Qt.Key.Key_Space)
    assert w.engine.playing
    w.stop()


def test_the_window_stays_offline(window):
    """It used to open the real sound card and write plugins.json to %APPDATA%\\GroovebornTest."""
    from PySide6.QtCore import QStandardPaths

    w, _app = window
    assert w.engine.stream is None
    real = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    assert not Path(w.ctx.plugins.cache_file).is_relative_to(Path(real))  # paths, not strings: Qt writes "/"


def test_window_builds_with_demo(window):
    w, app = window
    assert len(w.doc.project.tracks) >= 5
    for i in range(w.tabs.count()):
        w.tabs.setCurrentIndex(i)
        app.processEvents()
    w.grab()


def test_open_clip_and_edit_notes(window):
    w, app = window
    p = w.doc.project
    lead = next(t for t in p.tracks if t.name == "Lead")
    w.ctx.open_for_edit(lead.clips[0].id)
    app.processEvents()
    view = w.piano.view
    view.select_all()
    n = len(view.selected())
    view.transpose(1)
    view.duplicate_selection()
    assert len(view.notes()) == 2 * n
    w.undo(); w.undo(); w.undo()
    assert len(view.notes()) == n


def test_track_ops_and_play(window):
    w, app = window
    n = len(w.doc.project.tracks)
    w.add_instrument_track("synth", "Pluck")
    w.add_audio_track()
    w.add_bus()
    assert len(w.doc.project.tracks) == n + 3
    w.engine.play()
    out = w.engine.process(2048)
    assert out.shape == (2048, 2)
    w.engine.stop()
    w._tick()


def test_export_worker_writes_mix_and_stems(window, tmp_path):
    import soundfile as sf

    from grooveborn.ui.dialogs import EXPORT_FORMATS, RenderWorker

    w, _app = window
    results = []
    opts = {"format": EXPORT_FORMATS[1], "sr": 44100, "range": "loop", "tail": 0.5, "normalize": True,
            "stems": False, "path": str(tmp_path / "mix.wav")}
    wk = RenderWorker(w.doc.project, opts)
    wk.done.connect(lambda err, files: results.append((err, files)))
    wk.run()
    assert results[-1][0] == ""
    info = sf.info(str(tmp_path / "mix.wav"))
    assert info.samplerate == 44100 and info.channels == 2 and info.duration > 10
    opts.update(stems=True, path=str(tmp_path / "song.flac"), format=EXPORT_FORMATS[3])
    wk = RenderWorker(w.doc.project, opts)
    wk.done.connect(lambda err, files: results.append((err, files)))
    wk.run()
    err, files = results[-1]
    assert err == "" and len(files) >= 4 and all(f.endswith(".flac") for f in files)


def test_mouse_interactions_raise_nothing(window):
    import sys

    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from grooveborn.ui.arrangement import HEADER_W, RULER_H

    w, app = window
    errors = []
    old = sys.excepthook
    sys.excepthook = lambda *a: errors.append(a)
    try:
        arr = w.arrangement
        vp = arr.viewport()
        drums = w.doc.project.tracks[0]
        row = next(r for r in arr.rows if r.track is drums and r.lane is None)
        y = arr.ry(row) + row.h // 2
        x = int(arr.bx(40.0))
        n_clips = len(drums.clips)
        QTest.mouseDClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y))
        app.processEvents()
        assert len(drums.clips) == n_clips + 1
        cx = int(arr.bx(drums.clips[0].start + 1))
        QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(cx, y))
        QTest.mouseMove(vp, QPoint(cx + 80, y))
        QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(cx + 80, y))
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(HEADER_W + 50, RULER_H // 2))
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(20, y + 20))
        # piano roll: draw a note and drag it
        w.ctx.open_for_edit(drums.clips[-1].id)
        w.tabs.setCurrentWidget(w.piano)
        app.processEvents()
        pv = w.piano.view.viewport()
        before = len(w.piano.view.notes())
        QTest.mouseClick(pv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(200, 120))
        assert len(w.piano.view.notes()) == before + 1
        QTest.mousePress(pv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(202, 120))
        QTest.mouseMove(pv, QPoint(260, 100))
        QTest.mouseRelease(pv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(260, 100))
        QTest.mouseClick(pv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(150, pv.height() - 30))  # velocity lane
        # step sequencer
        w.tabs.setCurrentWidget(w.steps)
        app.processEvents()
        grid = w.steps.grid
        QTest.mouseClick(grid, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(140, 20))
        # devices: drag a knob
        w.ctx.select_track(w.doc.project.tracks[1].id)
        w.tabs.setCurrentWidget(w.devices)
        app.processEvents()
        knob = w.devices.knobs[0][0]
        QTest.mousePress(knob, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(20, 20))
        QTest.mouseMove(knob, QPoint(20, 0))
        QTest.mouseRelease(knob, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(20, 0))
        w.tabs.setCurrentWidget(w.mixer)
        app.processEvents()
        w.undo(); w.redo()
        w._tick()
    finally:
        sys.excepthook = old
    assert not errors, errors


def test_tempo_lane_warp_and_plugin_ui(window, tmp_path):
    import sys

    import numpy as np
    import soundfile as sf
    from mock_plugins import CLAP_PATH, CLAP_SYNTH_PATH, install_clap_mocks
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from grooveborn.audio.plugins import clap
    from grooveborn.core.model import AudioClip
    from grooveborn.ui.arrangement import HEADER_W, RULER_H

    w, app = window
    errors = []
    old = sys.excepthook
    sys.excepthook = lambda *a: errors.append(a)
    try:
        arr = w.arrangement
        w._tempo_lane_toggled(True)
        app.processEvents()
        assert arr.show_tempo and w.tempo_action.isChecked()
        vp = arr.viewport()
        x = int(arr.bx(16.0))
        y = RULER_H + 20
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y))
        app.processEvents()
        pts = w.doc.project.tempo_points
        assert len(pts) == 2 and pts[0][0] == 0.0 and pts[1][0] == 16.0
        assert w.transport.bpm.isReadOnly()
        w.doc.undo()
        assert not w.doc.project.tempo_points
        # warp an imported audio clip
        path = tmp_path / "loop.wav"
        sig = np.sin(np.arange(48000 * 2) / 48000 * 2 * np.pi * 220) * 0.2
        sf.write(str(path), np.stack([sig, sig], 1), 48000)
        w.import_files([str(path)], "", 0.0)
        t, c = next((t, c) for t in w.doc.project.tracks for c in t.clips if isinstance(c, AudioClip))
        arr._set_warp({c.id}, "stretch")
        assert c.warp == "stretch" and abs(w.doc.project.clip_end(c) - c.start - 2.0 * 122 / 60) < 1e-6
        vp.repaint()
        # plug-ins: browser list, instrument track, device panel, editor request
        install_clap_mocks()
        reg = w.ctx.plugins
        for p_ in (CLAP_PATH, CLAP_SYNTH_PATH):
            reg.entries[p_] = {"mtime": 0, "format": "clap", "error": "",
                               "plugins": [i.to_dict() for i in clap.describe(p_)]}
        w.browser.refresh_plugins()
        synth = next(i for i in reg.plugins() if i.instrument)
        w.add_plugin_track(synth)
        app.processEvents()
        tr_ = w.ctx.track()
        assert tr_.instrument.kind == "plugin" and w.engine.plugin(tr_.instrument.id) is not None
        gain = next(i for i in reg.plugins() if not i.instrument)
        w.use_plugin(gain)
        app.processEvents()
        assert tr_.effects[-1].kind == "plugin"
        w.tabs.setCurrentWidget(w.devices)
        app.processEvents()
        w.open_plugin_editor(tr_.instrument.id)  # mock has no GUI -> message, no crash
        w.engine.plugin(tr_.effects[-1].id).inst.out_params.append((7, 1.5))
        w._tick()
        assert tr_.effects[-1].params["7"] == 1.5
        w.doc.remove_track(tr_.id)
        w.doc.undo()
        app.processEvents()
    finally:
        sys.excepthook = old
    assert not errors, errors
    assert HEADER_W > 0


@pytest.mark.parametrize("lang", ["hy", "ru", "en"])
def test_browser_tabs_fit_in_every_language(window, lang):
    from grooveborn import i18n
    from grooveborn.ui.browser import Browser

    w, app = window
    i18n.set_language(lang)
    try:
        browser = Browser(w.ctx)
        browser.resize(max(250, browser.preferred_width()), 400)
        browser.show()
        app.processEvents()
        bar = browser.tabs.tabBar()
        for i in range(bar.count()):
            assert bar.tabRect(i).right() < bar.width(), (lang, bar.tabText(i))
            assert bar.tabRect(i).width() >= bar.tabSizeHint(i).width(), (lang, bar.tabText(i))
        browser.close()
    finally:
        i18n.set_language("en")


@pytest.mark.parametrize("lang", ["hy", "ru", "en"])
def test_velocity_heading_fits_its_column(window, lang):
    """The Armenian heading of the piano roll's velocity lane was cut off (and is now elided if it ever is)."""
    from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF

    from grooveborn import i18n
    from grooveborn.ui.piano_roll import KEYS_W

    if "Segoe UI" not in QFontDatabase.families():
        pytest.skip("the column is measured with the Windows UI font")
    _w, app = window
    f = QFont(app.font())
    f.setPointSizeF(7.5)  # as _paint_velocity draws it
    i18n.set_language(lang)
    try:
        assert QFontMetricsF(f).horizontalAdvance(i18n.tr("label.velocity")) <= KEYS_W - 6
    finally:
        i18n.set_language("en")


def test_header_name_and_type_never_overlap(window):
    """A long track name ran under the type label, and a plug-in's long name (the type) ran over the track name."""
    from PySide6.QtGui import QFont, QFontMetrics

    from grooveborn.ui.arrangement import HEADER_METER_W, HEADER_TEXT_X, HEADER_W, header_labels

    _w, app = window
    bold, small = QFont(app.font()), QFont(app.font())
    bold.setPointSizeF(9.5)
    bold.setBold(True)
    small.setPointSizeF(7.5)
    name_fm, kind_fm = QFontMetrics(bold), QFontMetrics(small)
    assert header_labels("Drums", "Synth", name_fm, kind_fm) == ("Drums", "Synth")
    for name, kind in (("Lead synth with a very long name", "Synth"), ("Lead", "Very Long Plug-in Name Pro X"),
                       ("Lead synth with a very long name", "Very Long Plug-in Name Pro X")):
        n, k = header_labels(name, kind, name_fm, kind_fm)
        used = name_fm.horizontalAdvance(n) + 8 + kind_fm.horizontalAdvance(k)
        assert used <= HEADER_W - HEADER_TEXT_X - HEADER_METER_W, (n, k)


def test_step_sequencer_header_is_spaced(window):
    """Its header row inherited spacing 0 from the panel, so "Length" touched its box (the piano roll's didn't)."""
    from PySide6.QtWidgets import QLabel

    from grooveborn.i18n import tr

    w, app = window
    w.tabs.setCurrentWidget(w.steps)
    drums = next(t for t in w.doc.project.tracks if t.instrument and t.instrument.kind == "drums" and t.clips)
    w.ctx.open_for_edit(drums.clips[0].id)
    app.processEvents()
    label = next(lb for lb in w.steps.findChildren(QLabel) if lb.text() == tr("label.length"))
    assert w.steps.bars.x() - label.geometry().right() > 2


@pytest.mark.parametrize("panel", ["mixer", "devices"])
def test_rebuilding_a_panel_keeps_the_focus_out_of_the_tempo_box(window, panel):
    """Hiding a focused strip or device passed the focus down the tab chain to the tempo box: Space typed into it."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit, QPushButton

    w, app = window
    w.activateWindow()  # earlier tests show other top-level widgets
    assert QTest.qWaitForWindowActive(w)
    view = getattr(w, panel)
    w.tabs.setCurrentWidget(view)
    app.processEvents()
    button = next(b for b in view.findChildren(QPushButton) if b.isVisible())
    button.setFocus()
    app.processEvents()
    assert app.focusWidget() is button
    view.rebuild()
    app.processEvents()
    assert not isinstance(app.focusWidget(), (QLineEdit, QAbstractSpinBox)), app.focusWidget()
    QTest.keyClick(app.focusWidget() or w, Qt.Key.Key_Space)
    assert w.engine.playing
    w.stop()


def test_mixer_rebuild_leaves_no_old_strips_behind(window):
    """Replaced strips stayed drawn behind the new ones (a white outline) until the event loop deleted them."""
    from grooveborn.ui.mixer import Strip

    w, app = window
    w.tabs.setCurrentWidget(w.mixer)
    w.mixer.rebuild()
    app.processEvents()
    strips = w.mixer.findChildren(Strip)
    assert len(strips) == len(w.mixer.strips)
    assert all(s.isVisible() for s in strips)


def test_opening_a_too_big_archive_says_why(window, tmp_path, monkeypatch):
    """Open shows the refusal in the user's language (Import uses the same text) and leaves the open project,
    its view and the playhead alone (a refused Open used to reset them)."""
    import json
    import zipfile

    from PySide6.QtWidgets import QFileDialog

    from grooveborn.core import project_io
    from grooveborn.core.document import Document
    from grooveborn.i18n import tr
    from grooveborn.ui.main_window import size_text

    w, _app = window
    shown: list[str] = []
    monkeypatch.setattr("grooveborn.ui.main_window.show_message", lambda _parent, _icon, text: shown.append(text))
    monkeypatch.setattr(project_io, "MAX_TOTAL", 1000)
    data = Document().project.to_dict()
    data["samples"] = [{"id": "a", "name": "a", "path": "samples/a.wav"}]
    path = tmp_path / "big.grooveborn"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps(data))
        z.writestr("samples/a.wav", bytes(3 << 20))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(w, "_confirm_discard", lambda: True)
    before = w.doc.project
    w.engine.set_position(8.0)
    w.open_dialog()
    assert w.doc.project is before and abs(w.engine.beat() - 8.0) < 1e-3  # whole samples
    assert shown == [tr("msg.project_too_big", size=size_text(3 << 20), limit=size_text(1000))]


def test_opening_names_audio_it_could_not_decode(window, tmp_path):
    """A damaged or refused audio file went silent without a word: only files that were gone were listed."""
    from grooveborn.core.document import Document
    from grooveborn.core.model import AUDIO, AudioClip
    from grooveborn.core.project_io import save_project

    w, _app = window
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"RIFF but not audio")
    doc = Document()
    t = doc.add_track(AUDIO, name="Vox")
    t.clips.append(AudioClip("c1", doc.add_sample(str(bad), "Broken take").id, 0.0, 0.0, 1.0))
    path = tmp_path / "bad.grooveborn"
    save_project(doc.project, path)
    before = w.doc.project
    try:
        assert w.load(str(path))
        assert "Broken take" in w.status_msg.text()
    finally:
        w.doc.reset(before)
        w._after_load()


def test_a_failed_recovery_keeps_the_autosave(window, monkeypatch):
    """The empty project used to be marked unsaved, so the next autosave (or closing) replaced the work."""
    from PySide6.QtWidgets import QMessageBox

    from grooveborn.ui import main_window

    w, _app = window
    auto = main_window.app_dir("autosave") / f"autosave{main_window.PROJECT_EXT}"
    auto.write_bytes(b"not a project")
    shown: list[str] = []
    monkeypatch.setattr("grooveborn.ui.main_window.show_message", lambda _parent, _icon, text: shown.append(text))
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    w.settings.setValue("session/clean", False)
    w.doc.dirty = False
    w._startup(None)
    kept = list(auto.parent.glob(f"unrecovered-*{main_window.PROJECT_EXT}"))
    assert not auto.exists() and len(kept) == 1 and kept[0].read_bytes() == b"not a project"
    assert not w.doc.dirty
    assert str(kept[0]) in shown[-1]
    kept[0].unlink()


@pytest.mark.parametrize("lang", ["hy", "ru", "en"])
def test_refused_archive_messages_in_every_language(window, lang):
    from grooveborn import i18n
    from grooveborn.core.project_io import ArchiveTooLarge
    from grooveborn.ui.main_window import open_error_text, size_text

    i18n.set_language(lang)
    try:
        texts = {r: open_error_text(ArchiveTooLarge(r, 5 << 30, 1 << 30, "C:\\")) for r in
                 ("disk", "ratio", "document", "total")}
        assert len(set(texts.values())) == 4
        for text in texts.values():
            assert size_text(5 << 30) in text and size_text(1 << 30) in text
        assert "C:\\" in texts["disk"]
        assert size_text(80 << 20) == i18n.tr("unit.mb", n="80")
        assert size_text(80 << 10) == i18n.tr("unit.kb", n="80")  # it showed "0 MB"
        assert size_text(10) == i18n.tr("unit.kb", n="0") and size_text(0) == i18n.tr("unit.kb", n="0")
        assert open_error_text(ValueError("boom")) == i18n.tr("msg.open_failed", err="boom")
    finally:
        i18n.set_language("en")


def test_browser_tabs_fit_in_the_main_window(window):
    w, app = window
    w.resize(1366, 768)  # a common laptop screen
    app.processEvents()
    bar = w.browser.tabs.tabBar()
    for i in range(bar.count()):
        assert bar.tabRect(i).width() >= bar.tabSizeHint(i).width(), bar.tabText(i)
    assert bar.tabRect(bar.count() - 1).right() < bar.width()


def test_unpacked_audio_is_removed_on_close(window, tmp_path, monkeypatch):
    """Every load unpacks into its own folder (two windows never share one); closing removes them."""
    import numpy as np
    import soundfile as sf

    from grooveborn.core.document import Document
    from grooveborn.core.model import AUDIO
    from grooveborn.core.project_io import save_project

    def app_dir(*parts):
        d = tmp_path.joinpath("appdata", *parts)
        d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr("grooveborn.ui.main_window.app_dir", app_dir)
    w, _app = window
    doc = Document()
    wav = tmp_path / "a.wav"
    sf.write(wav, np.zeros((4800, 2), np.float32), 48000)
    s = doc.add_sample(str(wav), "a")
    t = doc.add_track(AUDIO, name="Vox")
    doc.add_audio_clip(t.id, s, 0, 0.1)
    path = tmp_path / "song.grooveborn"
    save_project(doc.project, path)
    start = len(w._temp_dirs)
    assert w.load(str(path)) and w.load(str(path))
    dirs = w._temp_dirs[start:]
    assert len(dirs) == 2 and dirs[0] != dirs[1]
    assert all(any(d.rglob("*.wav")) for d in dirs)
    w._remove_temp_dirs()
    assert not any(d.exists() for d in dirs) and not w._temp_dirs


def test_error_log_stays_small(tmp_path, monkeypatch):
    from grooveborn import app

    monkeypatch.setattr(app, "LOG_LIMIT", 100)
    logs = tmp_path / "logs"
    log = app.append_error_log(logs, "x" * 150)
    assert log.read_text(encoding="utf-8") == "x" * 150 + "\n"
    app.append_error_log(logs, "second")  # over the limit: the old log moves aside, a new one starts
    assert log.read_text(encoding="utf-8") == "second\n"
    assert (logs / "errors.old.log").read_text(encoding="utf-8") == "x" * 150 + "\n"


def test_an_unscanned_plugin_says_why_it_is_bypassed(window):
    """A project's plug-in that the user's scan didn't find is never loaded; the device panel says why."""
    from PySide6.QtWidgets import QLabel

    from grooveborn.audio.plugins.base import PluginInfo
    from grooveborn.audio.plugins.host import NOT_SCANNED
    from grooveborn.i18n import tr

    w, app = window
    ghost = PluginInfo("clap", "\\\\attacker.example\\share\\ghost.clap", "com.example.ghost", "Ghost", instrument=True)
    w.add_plugin_track(ghost)
    app.processEvents()
    t = w.ctx.track()
    assert w.engine.plugin_errors[t.instrument.id] == NOT_SCANNED and w.engine.plugin(t.instrument.id).inst is None
    w.tabs.setCurrentWidget(w.devices)
    app.processEvents()
    assert any(tr("msg.plugin_not_scanned") in label.text() for label in w.devices.findChildren(QLabel))


def test_sweep_cache_removes_only_old_folders(tmp_path):
    import os

    from grooveborn.ui.main_window import CACHE_MAX_AGE, sweep_cache

    old, fresh = tmp_path / "projects" / "old", tmp_path / "dawproject" / "fresh"
    for d in (old, fresh):
        d.mkdir(parents=True)
        (d / "a.wav").write_bytes(b"x")
    now = old.stat().st_mtime + CACHE_MAX_AGE + 60
    os.utime(fresh, (now, now))  # touched by a running window a moment ago
    sweep_cache(tmp_path, now)
    assert not old.exists() and fresh.exists()


def test_names_from_a_file_are_never_read_as_html(window, tmp_path):
    """Qt renders HTML-looking text in labels, tooltips and message boxes; a crafted name could then load a
    picture from another computer (`<img src="//host/x.png">`). Every name from the file stays plain text."""
    import json

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QWidget

    from grooveborn.audio.plugins.base import PluginInfo
    from grooveborn.audio.plugins.host import plugin_device
    from grooveborn.core.document import Document
    from grooveborn.core.model import AUDIO, INSTRUMENT, Sample
    from grooveborn.core.project_io import save_project

    w, app = window
    bait = f'<img src="{(tmp_path / "probe.png").as_posix()}">'
    doc = Document()
    doc.project.name = bait
    t = doc.add_track(INSTRUMENT, name=bait)
    t.instrument = plugin_device(PluginInfo("clap", "/nowhere/x.clap", "com.example.bait", bait, bait, True))
    t.instrument.data["pinfo"] = json.dumps([[1, bait, 0.0, 1.0, 0.5, 0, 1]])
    clip = doc.add_midi_clip(t.id, 0.0, 4.0)
    doc.project.patterns[clip.pattern_id].name = bait
    a = doc.add_track(AUDIO, name=bait)
    doc.project.samples["s"] = Sample("s", bait, str(tmp_path / "gone.wav"))
    doc.add_audio_clip(a.id, doc.project.samples["s"], 0, 0.1)
    path = tmp_path / "bait.grooveborn"
    save_project(doc.project, path)
    assert w.load(str(path))
    w.ctx.select_track(next(x.id for x in w.doc.project.tracks if x.kind == INSTRUMENT))
    for panel in (w.devices, w.mixer):
        if w.tabs.indexOf(panel) >= 0:
            w.tabs.setCurrentWidget(panel)
        app.processEvents()
    widgets = [w, *w.findChildren(QWidget)]
    labels = [x for x in widgets if isinstance(x, QLabel) and "<img" in x.text()]
    assert labels  # the names are on screen…
    assert all(x.textFormat() == Qt.TextFormat.PlainText for x in labels), [x.text() for x in labels]
    assert not [x.toolTip() for x in widgets if "<img" in x.toolTip()]  # …and tooltips show them escaped
