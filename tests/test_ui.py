import sys
from pathlib import Path

import pytest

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

    from grooveborn.core.model import Project
    from grooveborn.ui.dialogs import EXPORT_FORMATS, RenderWorker

    w, _app = window
    project = Project.from_dict(w.doc.project.to_dict())
    project.loop_start, project.loop_end = 0.0, 8.0  # two bars of the demo: enough to hear every track
    results = []
    opts = {"format": EXPORT_FORMATS[1], "sr": 44100, "range": "loop", "tail": 0.5, "normalize": True,
            "stems": False, "path": str(tmp_path / "mix.wav")}
    wk = RenderWorker(project, opts)
    wk.done.connect(lambda err, files: results.append((err, files)))
    wk.run()
    assert results[-1][0] == ""
    info = sf.info(str(tmp_path / "mix.wav"))
    assert info.samplerate == 44100 and info.channels == 2 and abs(info.duration - (8 * 60 / 122 + 0.5)) < 0.001
    opts.update(stems=True, path=str(tmp_path / "song.flac"), format=EXPORT_FORMATS[3])
    wk = RenderWorker(project, opts)
    wk.done.connect(lambda err, files: results.append((err, files)))
    wk.run()
    err, files = results[-1]
    assert err == "" and len(files) >= 4 and all(f.endswith(".flac") for f in files)
    # A bus has no file of its own (it was always silent): each track's file has its reverb and delay in it
    assert len(files) == sum(bool(t.clips) for t in project.tracks) and not any("Reverb" in f for f in files)


def test_stems_have_what_a_plugin_plays_by_itself(window, tmp_path):
    """A groove box needs no clips. It was in the mix, but had no stem."""
    from mock_plugins import CLAP_SYNTH_PATH, install_clap_mocks

    from grooveborn.audio.plugins import clap
    from grooveborn.audio.plugins.base import find_scanned
    from grooveborn.audio.plugins.host import plugin_device
    from grooveborn.core.document import Document
    from grooveborn.core.model import INSTRUMENT, Note
    from grooveborn.ui.dialogs import EXPORT_FORMATS, RenderWorker

    mock = install_clap_mocks()[CLAP_SYNTH_PATH]
    synth = clap.describe(CLAP_SYNTH_PATH)[0]
    doc = Document()
    drums, box = doc.add_track(INSTRUMENT, "drums", "Drums"), doc.add_track(INSTRUMENT, name="Box")
    doc.add_midi_clip(drums.id, 0, 1, [Note(36, 0, 0.25)])
    box.instrument = plugin_device(synth)
    opts = {"format": EXPORT_FORMATS[1], "sr": 44100, "range": "song", "tail": 0.0, "normalize": False, "stems": True,
            "path": str(tmp_path / "song.wav")}
    results = []
    for level in (0.3, 0.0):  # it plays; and one that waits for notes gets no empty file
        mock.groove = level
        wk = RenderWorker(doc.project, opts, lambda wanted: find_scanned([synth], wanted))
        wk.done.connect(lambda err, files: results.append((err, [Path(f).stem for f in files])))
        wk.run()
    assert results == [("", ["01 Drums", "02 Box"]), ("", ["01 Drums"])]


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


@pytest.mark.parametrize("lang", ["hy", "ru", "en"])
def test_factory_sound_fits_its_column(window, lang):
    """The Armenian text was cut in the middle of a word on every drum pad."""
    from grooveborn import i18n
    from grooveborn.ui.widgets import ElidedLabel

    w, app = window
    drums = next(t for t in w.doc.project.tracks if t.instrument and t.instrument.kind == "drums")
    i18n.set_language(lang)
    try:
        w.ctx.select_track(drums.id)
        w.devices.rebuild()
        app.processEvents()
        labels = [x for x in w.devices.findChildren(ElidedLabel) if x.isVisibleTo(w.devices)]
        assert len(labels) >= 8 and {x.text() for x in labels[-8:]} == {i18n.tr("label.factory")}
        assert all(x.fontMetrics().horizontalAdvance(x.text()) <= x.width() for x in labels)
    finally:
        i18n.set_language("en")
        w.devices.rebuild()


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
    button = next(b for b in view.findChildren(QPushButton) if b.isVisible() and b.isEnabled())
    button.setFocus()
    app.processEvents()
    assert app.focusWidget() is button
    view.rebuild()
    app.processEvents()
    assert not isinstance(app.focusWidget(), (QLineEdit, QAbstractSpinBox)), app.focusWidget()
    QTest.keyClick(app.focusWidget() or w, Qt.Key.Key_Space)
    assert w.engine.playing
    w.stop()


def test_deleting_the_track_of_the_focused_strip_keeps_the_focus_out_of_the_tempo_box(window):
    """The strip goes, and its focus went down the tab chain to the tempo box."""
    from PySide6.QtTest import QTest

    w, app = window
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    w.tabs.setCurrentWidget(w.mixer)
    t = w.doc.add_track("audio", name="Short-lived")
    app.processEvents()
    w.mixer.strips[t.id].btns["S"].setFocus()
    assert app.focusWidget() is w.mixer.strips[t.id].btns["S"]
    w.doc.remove_track(t.id)
    app.processEvents()
    assert app.focusWidget() is w.mixer


def test_bypass_is_the_same_in_the_mixer_and_the_devices(other_project, window):
    """Each showed only its own clicks: switched off in one of them, the effect was still ticked in the other, where the
    first click then did nothing."""
    from PySide6.QtCore import Qt

    w, app = other_project, window[1]
    t = w.doc.add_track("instrument", "synth", "Lead")
    w.ctx.select_track(t.id)
    effect = w.doc.add_effect(t.id, "eq3")
    w.tabs.setCurrentWidget(w.mixer)
    app.processEvents()
    (box, _device), item = w.devices.switches[0], w.mixer.strips[t.id].inserts.item(0)
    assert box.isChecked() and item.checkState() == Qt.CheckState.Checked
    box.click()
    assert not effect.enabled and item.checkState() == Qt.CheckState.Unchecked
    item.setCheckState(Qt.CheckState.Checked)
    assert effect.enabled and box.isChecked()
    w.undo()
    assert not w.devices.switches[0][0].isChecked()


def test_an_ampersand_in_a_name_is_shown(other_project, window, tmp_path):
    """Qt takes "&" for the mark of a shortcut key: "Drums & Bass" lost it, and Alt+Space clicked its button."""
    import json
    import re
    from types import SimpleNamespace

    from PySide6.QtWidgets import QMenu

    from grooveborn.audio.plugins.base import PluginInfo
    from grooveborn.audio.plugins.host import plugin_device
    from grooveborn.ui.plugins_ui import fill_plugin_menu

    w, app = other_project, window[1]
    w.tabs.setCurrentWidget(w.mixer)
    t = w.doc.add_track("instrument", "synth", "R&B")  # short: with a wide font a long name ends in "…"
    device = plugin_device(PluginInfo("clap", "/nowhere/x.clap", "com.example.eq", "EQ & Co", "", False), "effect")
    device.data["pinfo"] = json.dumps([[1, "Dry & Wet", 0.0, 1.0, 0.5, 0, 1]])
    w.doc.insert_device(t.id, device)
    w.ctx.select_track(t.id)
    app.processEvents()

    def shown(text: str) -> str:
        return re.sub(r"&(.)", r"\1", text)  # what is left of it on the screen

    def entries(menu: QMenu) -> list[str]:
        subs = [e for a in menu.actions() if a.menu() for e in entries(a.menu())]
        return [shown(a.text()) for a in menu.actions()] + subs

    button = w.mixer.strips[t.id].name
    assert shown(button.text()) == "R&B" and button.shortcut().isEmpty()
    assert shown(w.devices.switches[0][0].text()) == "EQ & Co  ·  CLAP"
    menu = QMenu()
    w.arrangement._fill_automation_menu(menu, t)
    assert {"EQ & Co", "Dry & Wet"} <= set(entries(menu))
    menu = QMenu()
    many = [PluginInfo("vst3", f"/{i}.vst3", str(i), f"Rock & Roll {i}", "Smith & Sons", False) for i in range(15)]
    fill_plugin_menu(menu, SimpleNamespace(plugins=lambda: many), False, print)
    assert {"Smith & Sons", "Rock & Roll 3  (VST3)"} <= set(entries(menu))
    song = tmp_path / "Rhythm & Blues.grooveborn"
    song.write_bytes(b"")
    recent = w.settings.value("recent", []) or []
    w.settings.setValue("recent", [str(song)])
    w._fill_recent()
    w.settings.setValue("recent", recent)
    assert entries(w.recent_menu) == ["Rhythm & Blues.grooveborn"]


def _open_small_song(w, app):
    """A song with Lead (one long note), Drums (an empty clip) and an empty audio track, opened in the window."""
    from grooveborn.core.document import Document
    from grooveborn.core.model import AUDIO, INSTRUMENT, Note

    doc = Document()
    lead = doc.add_track(INSTRUMENT, "synth", "Lead")
    note = doc.add_midi_clip(lead.id, 0.0, 4.0, [Note(60, 0.0, 4.0)])
    drums = doc.add_track(INSTRUMENT, "drums")
    beat = doc.add_midi_clip(drums.id, 0.0, 4.0)
    doc.add_track(AUDIO, name="Vocals")
    w.doc.reset(doc.project)
    w._after_load()
    app.processEvents()
    return note, beat


@pytest.mark.parametrize("by", ["dialog", "system dialog", "menu"])
@pytest.mark.parametrize("what", ["fader", "note", "piano key", "pad", "loop", "clips"])
def test_a_drag_ends_when_its_release_goes_elsewhere(other_project, window, what, by):
    """F1 or Ctrl+S with the mouse button held: the dialog got the release, and the edit stayed open. Nothing that was
    done after it was shown, played or undone. Other drags went on without a button, and a piano key kept sounding."""
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog, QMenu

    from grooveborn.ui.arrangement import HEADER_W, RULER_H

    w, app = other_project, window[1]
    left, no = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    note, beat = _open_small_song(w, app)
    arr, piano, grid = w.arrangement, w.piano.view, w.steps.grid
    w.tabs.setCurrentWidget({"fader": w.mixer, "pad": w.steps}.get(what, w.piano))
    w.ctx.open_for_edit(beat.id if what == "pad" else note.id)
    if what == "fader":
        w.tabs.setCurrentWidget(w.mixer)
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    app.processEvents()
    control, spot = {
        "fader": lambda: (next(iter(w.mixer.strips.values())).fader, QPoint(12, 40)),
        "note": lambda: (piano.viewport(), piano.note_rect(piano.notes()[0]).center().toPoint()),
        "piano key": lambda: (piano.viewport(), QPoint(10, 90)),
        "pad": lambda: (grid, QPoint(20, 10)),
        "loop": lambda: (arr.viewport(), QPoint(HEADER_W + 40, RULER_H // 2)),
        "clips": lambda: (arr.viewport(), QPoint(HEADER_W + 300, arr.ry(arr.rows[2]) + 20)),  # a frame around them
    }[what]()
    screen, spot = w.windowHandle(), control.mapTo(w, spot)  # through the window: a dialog blocks it

    def held() -> list:
        return [d for d in (arr._drag, piano._drag) if d] + [1] * (grid._pressed_pad >= 0) + [1] * w.doc.in_transaction

    def move_and_look() -> tuple:
        QTest.mouseMove(screen, spot + QPoint(120, 12 + 20 * len(moves)))
        moves.append(1)
        app.processEvents()
        return w.doc.project.to_dict(), set(w.ctx.selected_clips), piano._preview_pitch

    moves: list = []
    QTest.mousePress(screen, left, no, spot)
    move_and_look()
    w._tick()
    assert held()  # as long as the button is
    sounding = piano._preview_pitch
    assert (sounding is not None) == (what in ("note", "piano key"))
    other = QMenu(w) if by == "menu" else QDialog(w)
    if by == "menu":
        other.addAction("Entry")

    def release_and_close() -> None:
        app.processEvents()
        active.append(w.isActiveWindow())
        if by != "system dialog":  # that one never tells Qt that the button is up
            QTest.mouseRelease(screen, left, no, spot)
        other.close()

    active: list = []
    QTimer.singleShot(0, release_and_close)
    other.exec()
    if by != "menu" or sys.platform != "darwin":  # there, Qt makes the menu the active window
        assert active == [by == "menu"]
    if by != "system dialog":
        w._tick()
    assert not held() and piano._preview_pitch is None
    if sounding is not None:
        assert w.engine.live[-1][1] == 0 and w.engine.live[-1][3] == sounding  # its note-off
    assert move_and_look() == move_and_look()
    QTest.mouseRelease(screen, left, no, spot)
    rows = len(arr.rows)
    w.doc.add_track("audio")
    assert len(arr.rows) == rows + 1 and w.doc.undo() == "undo.add_track"


def test_dragging_the_loop_can_be_undone(other_project, window):
    """The project changed before the edit began: no step to undo, and closing didn't ask to save it."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from grooveborn.i18n import tr
    from grooveborn.ui.arrangement import HEADER_W, RULER_H

    w, app = other_project, window[1]
    _open_small_song(w, app)
    left, no, vp, y = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, w.arrangement.viewport(), RULER_H // 2

    def loop() -> tuple:
        p = w.doc.project
        return p.loop_enabled, p.loop_start, p.loop_end

    before = loop()
    QTest.mouseClick(vp, left, no, QPoint(HEADER_W + 100, y))  # moves only the playhead
    assert w.engine.beat() > 0 and loop() == before and not w.doc.dirty
    QTest.mousePress(vp, left, no, QPoint(HEADER_W + 100, y))
    QTest.mouseMove(vp, QPoint(HEADER_W + 400, y))
    QTest.mouseRelease(vp, left, no, QPoint(HEADER_W + 400, y))
    assert loop() != before and w.doc.dirty and w.doc.undo_label() == tr("undo.loop") and w.actions_["loop"].isChecked()
    w.undo()
    assert loop() == before


@pytest.mark.parametrize("what", ["header", "clip", "copy of a clip", "copy of a note"])
def test_deleting_what_is_being_dragged(other_project, window, slot_errors, what):
    """Shortcuts work while the mouse holds something. The next move looked for what they had deleted."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    w, app = other_project, window[1]
    note, _beat = _open_small_song(w, app)
    arr, piano = w.arrangement, w.piano.view
    view, spot = arr.viewport(), QPoint(int(arr.bx(2.0)), arr.ry(arr.rows[0]) + 30)
    if what == "header":
        spot = QPoint(60, arr.ry(arr.rows[0]) + 10)
    elif what == "copy of a note":
        w.ctx.open_for_edit(note.id)
        app.processEvents()
        view, spot = piano.viewport(), piano.note_rect(piano.notes()[0]).center().toPoint()
    left, no, ctrl = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier
    QTest.mousePress(view, left, ctrl if what.startswith("copy") else no, spot)
    assert (arr._drag or piano._drag)["mode"] in ("reorder", "move")
    w.delete_track()
    for i in range(3):
        QTest.mouseMove(view, spot + QPoint(30, 40 * i))  # over what is still painted of it, then over the others
    QTest.mouseRelease(view, left, no, spot + QPoint(30, 80))
    assert [t.name for t in w.doc.project.tracks] == ["Drums", "Vocals"] and not w.doc.in_transaction
    assert len(arr.rows) == 2


@pytest.mark.parametrize("what", ["M", "name", "effect", "fader", "send"])
def test_what_is_held_in_a_hidden_mixer_changes_nothing(other_project, window, slot_errors, what):
    """Alt+1 hides the mixer while the button is held, Ctrl+Z or losing the focus brings another state of the song: the
    strip has no track until the mixer is shown again."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    w, app = other_project, window[1]
    _open_small_song(w, app)
    lead = w.doc.project.tracks[0].id
    w.doc.add_effect(lead, "eq3")
    w.doc.add_track("bus", name="Room")
    w.doc.add_track("audio", name="Choir")  # for Undo
    w.tabs.setCurrentWidget(w.mixer)
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    app.processEvents()
    s = w.mixer.strips[lead]
    control, spot = {"M": (s.btns["M"], QPoint(20, 10)), "name": (s.name, QPoint(50, 10)),
                     "effect": (s.inserts.viewport(), QPoint(12, 12)), "fader": (s.fader, QPoint(12, 40)),
                     "send": (next(iter(s.send_knobs.values())), QPoint(26, 12))}[what]
    screen, spot = w.windowHandle(), control.mapTo(w, spot)
    left, no = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mousePress(screen, left, no, spot)
    w._show_tab(0)
    app.processEvents()
    dialog = QDialog(w)
    if what in ("fader", "send"):  # their edit is open: Undo waits for its end
        assert w.doc.in_transaction
        dialog.show()
        app.processEvents()
    else:
        w.undo()
    now = w.doc.project.to_dict()
    assert not w.doc.in_transaction and s.track not in w.doc.project.tracks
    QTest.mouseMove(screen, spot + QPoint(2, 2))
    QTest.mouseRelease(screen, left, no, spot + QPoint(2, 2))
    app.processEvents()
    dialog.close()
    assert w.doc.project.to_dict() == now and not w.doc.in_transaction


def test_a_panel_forgets_the_focus_of_what_it_loses(other_project, window):
    """When the mixer was shown again, it gave the focus back to a button of the deleted strip. Soon nothing had it, and
    after the next dialog Space typed into the tempo box."""
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton

    w, app = other_project, window[1]
    _open_small_song(w, app)
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    w.tabs.setCurrentWidget(w.mixer)
    app.processEvents()
    w.mixer.strips[w.doc.project.tracks[0].id].btns["M"].setFocus()
    w.tabs.setCurrentWidget(w.devices)
    next(b for b in w.devices.findChildren(QPushButton) if b.isVisible() and b.isEnabled()).setFocus()
    w.delete_track()
    w.tabs.setCurrentWidget(w.mixer)
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    focused = app.focusWidget()
    assert focused is not None and focused.isVisible() and (focused is w.mixer or w.mixer.isAncestorOf(focused))
    QTest.keyClick(focused, Qt.Key.Key_Space)
    assert w.engine.playing
    w.stop()


def test_a_held_piano_key_ends_when_undo_takes_its_clip(other_project, window):
    """The note was ended on the track of the open clip, and there was none any more: it went on for good."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    w, app = other_project, window[1]
    _open_small_song(w, app)
    lead = w.doc.project.tracks[0].id
    w.ctx.open_for_edit(w.doc.add_midi_clip(lead, 8.0, 4.0).id)
    app.processEvents()
    vp = w.piano.view.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(10, 90))
    track, on, _key, pitch, _velocity = w.engine.live[-1]
    assert track == lead and on
    w.undo()
    assert w.ctx.edit_target() is None
    track, on, _key, ended, _velocity = w.engine.live[-1]
    assert (track, on, ended) == (lead, 0, pitch)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(10, 90))


def test_ctrl_z_works_after_the_edit_menu_was_open(other_project, window):
    """The menu greys Undo out when there is nothing to undo, and the shortcut stayed dead until it was opened again."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    w, app = other_project, window[1]
    _open_small_song(w, app)
    menu = next(a.menu() for a in w.menuBar().actions() if w.actions_["undo"] in a.menu().actions())
    menu.popup(w.mapToGlobal(QPoint(60, 40)))
    assert not w.actions_["undo"].isEnabled() and not w.actions_["redo"].isEnabled()
    menu.close()
    w.doc.add_track("audio", name="Choir")
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    w.arrangement.setFocus()
    QTest.keyClick(w.arrangement, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert "Choir" not in [t.name for t in w.doc.project.tracks]
    QTest.keyClick(w.arrangement, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert "Choir" in [t.name for t in w.doc.project.tracks]


def test_a_menu_without_entries_is_freed(other_project, window):
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint
    from PySide6.QtWidgets import QMenu

    w, app = other_project, window[1]
    _open_small_song(w, app)
    w.ctx.clipboard = []
    w.arrangement._empty_menu(w.arrangement.rows[2], 0.0, QPoint(0, 0))  # nothing to paste onto the audio track
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not w.arrangement.findChildren(QMenu)


@pytest.mark.parametrize("panel", ["mixer", "devices"])
def test_a_panel_takes_the_focus_behind_a_dialog(other_project, window, panel):
    """Ctrl+N, "Save changes?", Discard: the new project's strips replaced the one with the focus while the question had
    just closed. The focus came back in the tempo box, and Space didn't play."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog, QPushButton

    w, app = other_project, window[1]
    _open_small_song(w, app)
    view = getattr(w, panel)
    w.tabs.setCurrentWidget(view)
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    app.processEvents()
    place = w.mixer.strips[w.doc.project.tracks[0].id] if panel == "mixer" else view
    next(b for b in place.findChildren(QPushButton) if b.isVisible() and b.isEnabled()).setFocus()
    dialog = QDialog(w)
    dialog.open()
    app.processEvents()
    assert not w.isActiveWindow()
    w.doc.remove_track(w.doc.project.tracks[0].id)
    dialog.close()
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    assert app.focusWidget() is view


@pytest.mark.parametrize("lang", ["hy", "ru", "en"])
def test_undo_names_the_step_in_the_users_language(other_project, lang):
    """"Add track" and the document's other steps were English in every language."""
    from grooveborn import i18n

    w = other_project
    i18n.set_language(lang)
    try:
        w.doc.add_track("audio")
        w._update_undo_texts()
        what = i18n.tr("undo.add_track")
        assert what != "undo.add_track" and w.actions_["undo"].text() == i18n.tr("menu.undo_what", what=what)
        w.undo()
        assert what in w.status_msg.text()
        w.redo()
        assert what in w.status_msg.text()
        w.undo()
    finally:
        i18n.set_language("en")
        w._update_undo_texts()


def test_a_removed_strip_is_gone_at_once(window):
    """Old strips stayed drawn behind the others (a white outline) until the event loop deleted them."""
    from grooveborn.ui.mixer import Strip

    w, app = window
    w.tabs.setCurrentWidget(w.mixer)
    t = w.doc.add_track("audio")
    app.processEvents()
    w.doc.remove_track(t.id)
    assert {s for s in w.mixer.findChildren(Strip) if s.isVisible()} == set(w.mixer.strips.values())


def test_selecting_a_track_lights_only_its_strip(window, monkeypatch):
    """Every strip was styled again with each click: 0.4 s in a song with 100 tracks."""
    from grooveborn.ui import theme
    from grooveborn.ui.mixer import Strip

    w, _app = window
    w.tabs.setCurrentWidget(w.mixer)
    styled, real = [], Strip.light
    monkeypatch.setattr(Strip, "light", lambda self, on: styled.append(self.track.id) or real(self, on))
    a, b = w.doc.project.tracks[0].id, w.doc.project.tracks[1].id
    w.ctx.select_track(a)
    styled.clear()
    w.ctx.select_track(b)
    assert sorted(styled) == sorted([a, b])
    assert [tid for tid, s in w.mixer.strips.items() if theme.BG3 in s.styleSheet()] == [b]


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


# ---- hostile projects in the window (rule 9) ----------------------------------------------------------------------

@pytest.fixture
def shown(monkeypatch):
    """Texts of the message boxes the window would open."""
    texts: list[str] = []
    monkeypatch.setattr("grooveborn.ui.main_window.show_message", lambda _parent, _icon, text: texts.append(text))
    return texts


@pytest.fixture
def other_project(window):
    """The window for a test that opens projects of its own; the one that was open comes back afterwards."""
    w, app = window
    before, path = w.doc.project, w.doc.path
    yield w
    w.doc.reset(before, path)
    w._after_load()
    app.processEvents()


@pytest.fixture
def slot_errors(monkeypatch):
    """Exceptions raised in slots and paint events: Qt doesn't pass them to the caller, and some end the app."""
    errors: list = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: errors.append(a))
    yield errors
    assert not errors, errors


def _write_project(path, **changes):
    import json
    import zipfile

    from grooveborn.core.document import Document
    from grooveborn.core.presets import new_project_template

    doc = Document()
    new_project_template(doc)
    data = {**doc.project.to_dict(), **changes}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps(data))
        z.writestr("samples/a.wav", b"not audio")
    return str(path)


@pytest.mark.parametrize("lang", ["hy", "ru", "en"])
def test_invalid_files_are_explained_in_every_language(window, lang):
    """They showed Python's own words ("'int' object has no attribute 'get'"); now only the place is technical."""
    from grooveborn import i18n
    from grooveborn.core.validate import InvalidProject, NewerProject
    from grooveborn.ui.main_window import open_error_text

    i18n.set_language(lang)
    try:
        bad = InvalidProject("tracks[1].kind", "unknown: 'foo'")
        ours, theirs = open_error_text(bad), open_error_text(bad, "DAWproject")
        assert "tracks[1].kind" in ours and "foo" not in ours and "Grooveborn" in ours
        assert "DAWproject" in theirs and "Grooveborn" not in theirs
        texts = {ours, open_error_text(NewerProject("version", "2")), open_error_text(MemoryError())}
        assert len(texts) == 3 and not [t for t in texts if t.startswith("msg.")]
    finally:
        i18n.set_language("en")


@pytest.mark.parametrize("changes", [{"tracks": 5}, {"bpm": 0}, {"tracks": [{"id": "t", "kind": "video"}]}, {"version": 2}])
def test_a_refused_project_leaves_the_open_one_alone(window, tmp_path, shown, changes):
    w, _app = window
    before, path, dirs = w.doc.project, w.doc.path, list(w._temp_dirs)
    assert not w.load(_write_project(tmp_path / "bad.grooveborn", **changes))
    assert len(shown) == 1 and w.doc.project is before and w.doc.path == path and w._temp_dirs == dirs


def test_a_project_too_big_for_memory_leaves_the_open_one_alone(window, tmp_path, shown, monkeypatch):
    """The window switched to the new project first: when the engine then failed, neither project was usable."""
    from grooveborn.i18n import tr

    w, _app = window
    before, path, dirs = w.doc.project, w.doc.path, list(w._temp_dirs)
    real = w.engine.rebuild

    def rebuild(p) -> None:
        if p is not before:
            raise MemoryError
        real(p)

    monkeypatch.setattr(w.engine, "rebuild", rebuild)
    folders, temp_dir = [], w._temp_dir
    monkeypatch.setattr(w, "_temp_dir", lambda kind: folders.append(temp_dir(kind)) or folders[-1])
    samples = [{"id": "a", "name": "a", "path": "samples/a.wav"}]
    assert not w.load(_write_project(tmp_path / "big.grooveborn", samples=samples))
    assert shown == [tr("msg.no_memory")] and w.doc.project is before and w.doc.path == path
    assert w._temp_dirs == dirs and len(folders) == 1 and not folders[0].exists()  # nor its unpacked audio


def test_a_project_at_the_limits_paints_everywhere(window, tmp_path, slot_errors):
    """Bars, repeats and points outside the view cost nothing, and no coordinate leaves Qt's 32 bits."""
    from grooveborn.core.validate import MAX_BEATS, MAX_POINTS

    w, app = window
    before = w.doc.project
    far = float(MAX_BEATS)
    points = [[i * 9.0, (i % 60) - 54.0] for i in range(MAX_POINTS // 4)]
    path = _write_project(
        tmp_path / "limits.grooveborn", numerator=1, denominator=64, loop=[True, 0.0, far],
        tempo=[[i * 9.0, 20.0 + i % 380] for i in range(MAX_POINTS // 4)],
        patterns=[{"id": "p", "name": "P", "length": far, "notes": [[36, 0.0, 1.0, 1.0], [38, far - 1, 1.0, 1.0]]},
                  {"id": "q", "name": "Q", "length": 0.0625, "notes": [[60, 0.0, 0.01, 1.0]]}],
        tracks=[{"id": "t1", "name": "Drums", "kind": "instrument", "instrument": {"id": "d1", "kind": "drums"},
                 "clips": [{"kind": "midi", "id": "c1", "pattern_id": "p", "start": 0.0, "length": far}],
                 "automation": [{"id": "l1", "target": "volume", "points": points}]},
                {"id": "t2", "name": "Loop", "kind": "instrument", "instrument": {"id": "d2", "kind": "synth"},
                 "clips": [{"kind": "midi", "id": "c2", "pattern_id": "q", "start": -5.0, "length": 20_000.0}]}])
    try:
        assert w.load(path)
        w._after_load()
        for clip in ("c1", "c2"):
            w.ctx.open_for_edit(clip)
            for i in range(w.tabs.count()):
                w.tabs.setCurrentIndex(i)
                app.processEvents()
        for factor in (1e9, 1e-9):  # to the deepest and the widest zoom
            w.arrangement.zoom(factor)
            for beat in (0.0, far - 2):
                w.arrangement.ensure_visible(beat)
                w.arrangement.viewport().repaint()
        w._tick()
    finally:
        w.doc.reset(before)
        w._after_load()
        app.processEvents()


@pytest.mark.parametrize("bpm", [1.0, 20.0, 390.0, 480.0, 510.0, 10_000.0])
def test_any_tempo_paints_in_the_tempo_lane(other_project, slot_errors, bpm):
    """A song at exactly 510 BPM (a MIDI file can bring it) ended the program when the tempo lane was shown."""
    w = other_project
    w.doc.reset(type(w.doc.project)(bpm=bpm))
    w.arrangement.set_tempo_visible(True)
    try:
        w.arrangement.grab()
    finally:
        w.arrangement.set_tempo_visible(False)


@pytest.mark.parametrize("value", [-1e300, 0, 1, 1e300])
def test_a_project_of_extremes_paints_everywhere(other_project, window, slot_errors, value):
    """Every number of the file at its lowest or highest accepted value at once, except the ones that are refused."""
    import json

    from test_validate import few_knobs, full_project, holder, places, saved

    from grooveborn.core.validate import InvalidProject, read_project

    w, app = other_project, window[1]
    text = saved(few_knobs(full_project()))
    data = json.loads(text)
    for path in places(json.loads(text)):
        place = holder(data, path)
        old = place[path[-1]]
        if type(old) in (int, float) and path[0] != "version":
            place[path[-1]] = value
            try:
                read_project(json.loads(json.dumps(data)))
            except InvalidProject:
                place[path[-1]] = old
    assert data != json.loads(text)
    w.doc.reset(read_project(data))
    w._after_load()
    w.arrangement.set_tempo_visible(True)
    for t in w.doc.project.tracks:
        w.ctx.select_track(t.id)
        for c in t.clips[:1]:
            w.ctx.open_for_edit(c.id)
        for i in range(w.tabs.count()):
            w.tabs.setCurrentIndex(i)
            app.processEvents()
        w.grab()
    w._tick()
    w.arrangement.set_tempo_visible(False)


def test_the_quick_look_at_clips_misses_none(window):
    """Painting and the mouse skip clips by a cheap guess of their end: it may only err on the safe side."""
    import random

    from grooveborn.core.model import AUDIO, AudioClip, MidiClip, Track
    from grooveborn.ui.arrangement import HEADER_W, Row

    w, _app = window
    arr, proj, r = w.arrangement, w.doc.project, random.Random(5)
    tempo, zoom = proj.tempo_points, arr.ppb
    clips = [r.choice([
        MidiClip("m", "p", r.uniform(-9, 300), r.choice([0.0, r.uniform(0, 60)])),
        AudioClip("a", "s", r.uniform(-9, 300), 0.0, r.choice([0.0, r.uniform(0, 40)])),
        AudioClip("w", "s", r.uniform(-9, 300), 0.0, r.uniform(0, 9), warp="repitch", source_bpm=r.uniform(20, 900)),
    ]) for _ in range(400)]
    row = Row(Track("t", "T", AUDIO, clips=clips), 0, 62)
    try:
        for proj.tempo_points in ([], [(0.0, 60.0), (50.0, 400.0), (120.0, 20.0)]):
            tm = proj.tempo_map()
            for arr.ppb in (1.5, 22.0, 400.0):
                for _ in range(40):
                    x0 = r.uniform(HEADER_W, 3000.0)
                    x1 = x0 + r.choice([0.0, 900.0])
                    near = {id(c) for c in arr._reaching(row, x0, x1, tm)}
                    rects = [(c, arr.clip_rect(row, c)) for c in clips]
                    assert not [c for c, q in rects if q.right() >= x0 and q.left() <= x1 and id(c) not in near]
    finally:
        proj.tempo_points, arr.ppb = tempo, zoom


def test_a_pile_of_clips_paints_only_its_top(window, slot_errors, monkeypatch):
    """Thousands of clips on one spot took seconds a repaint; clips side by side are all painted, however many."""
    from grooveborn.core.model import INSTRUMENT, MidiClip, Pattern
    from grooveborn.ui.arrangement import MAX_LAYERS

    w, app = window
    arr, painted = w.arrangement, []
    real = arr._paint_clip
    t = w.doc.add_track(INSTRUMENT, "synth", "Pile")
    monkeypatch.setattr(arr, "_paint_clip", lambda p, r, c, *rest: (painted.append(c.id), real(p, r, c, *rest)))
    try:
        w.doc.project.patterns["pile"] = Pattern("pile", "P", 4.0)
        for clips, most in (([MidiClip(f"c{i}", "pile", 0.0, 1e5) for i in range(3000)], MAX_LAYERS + 1),
                            ([MidiClip(f"c{i}", "pile", i * 0.5, 0.5) for i in range(1000)], 1000)):
            t.clips = clips
            w.ctx.live_update("content")
            arr.zoom(1e-9)
            arr.ensure_visible(0.0)
            app.processEvents()
            arr.verticalScrollBar().setValue(arr.verticalScrollBar().maximum())
            painted.clear()
            arr.grab()
            shown = [i for i in painted if i in {c.id for c in clips}]
            assert shown[-1] == clips[-1].id and len(shown) == len(set(shown)) and len(shown) <= most
            assert most < 1000 or len(shown) == 1000
    finally:
        w.doc.remove_track(t.id)


def test_the_piano_roll_looks_only_at_notes_in_view(other_project, window, slot_errors, monkeypatch):
    """Every repaint and every mouse move measured all notes of the pattern: seconds for a big MIDI file."""
    from PySide6.QtCore import QPointF, QRectF

    from grooveborn.core.model import INSTRUMENT, Note, Project
    from grooveborn.ui.piano_roll import KEYS_W, RULER_H, VEL_H

    w, app = other_project, window[1]
    w.doc.reset(Project())
    t = w.doc.add_track(INSTRUMENT, "synth")
    notes = [Note(i % 128, i / 50, 0.01 if i % 3 else 2.0, 0.5) for i in range(20_000)]
    w.ctx.open_for_edit(w.doc.add_midi_clip(t.id, 0.0, 400.0, notes).id)
    w.tabs.setCurrentWidget(w.piano)
    app.processEvents()
    view, measured = w.piano.view, []
    real = view.note_rect
    view.horizontalScrollBar().setValue(int(200 * view.ppb))
    app.processEvents()
    size = view.viewport().size()
    grid = QRectF(KEYS_W, RULER_H, size.width() - KEYS_W, size.height() - RULER_H - VEL_H)
    seen = {id(n) for n in notes if real(n).intersects(grid)}
    monkeypatch.setattr(view, "note_rect", lambda n: measured.append(id(n)) or real(n))
    view.grab()
    assert seen and seen <= set(measured) and len(measured) < 3000
    spots = [real(n).center() for n in notes[10_000:10_300]] + [QPointF(300.5, y) for y in range(30, 200, 7)]
    measured.clear()
    found = [view.hit(p) for p in spots]
    assert len(measured) < 5 * len(spots)
    slow = [next((n for n in reversed(notes) if real(n).contains(p)), None) for p in spots[::15]]
    assert [f[0] if f else None for f in found[::15]] == slow


def test_long_names_take_neither_the_window_nor_the_time(other_project, window, tmp_path):
    """A name of 32,767 letters made the window that wide, and every clip of a repaint measured it again."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontMetrics

    from grooveborn.ui.widgets import elided

    w, app = other_project, window[1]
    long = "mm mm" * 9000
    width = w.minimumSizeHint().width()
    path = _write_project(
        tmp_path / "long.grooveborn", patterns=[{"id": "p", "name": long, "length": 4.0, "notes": [[36, 0, 1, 1]]}],
        tracks=[{"id": "t", "name": long, "kind": "instrument", "instrument": {"id": "d", "kind": "drums"},
                 "clips": [{"kind": "midi", "id": "c", "pattern_id": "p", "start": 0, "length": 4}]}])
    assert w.load(path)
    w._after_load()
    w.ctx.open_for_edit("c")
    for i in range(w.tabs.count()):
        w.tabs.setCurrentIndex(i)
        app.processEvents()
        assert w.minimumSizeHint().width() <= width + 1
    assert w.piano.title.text().endswith("…") and "mm mm" in w.piano.title.toolTip()

    class Measured(QFontMetrics):
        longest = 0

        def elidedText(self, text, *rest):
            Measured.longest = max(Measured.longest, len(text))
            return super().elidedText(text, *rest)

    fm = Measured(app.font())
    assert elided(fm, long, 100).endswith("…") and Measured.longest < 80
    for text in ("", "a", "Lead", "iiiiiiiiiiiiiiii", "ՏԱՐԲԵՐԱԿ", "Очень длинное название дорожки"):
        for room in (0, 13, 40, 77, 300):
            assert elided(fm, text, room) == QFontMetrics(app.font()).elidedText(text, Qt.TextElideMode.ElideRight, room)


def test_a_waveform_ends_with_its_clip(other_project, window, slot_errors, monkeypatch):
    """Its last column showed the loudest place in all of the file after the clip, and took as long to find it."""
    import numpy as np

    from grooveborn.core.model import AUDIO, AudioClip, Project, Sample
    from grooveborn.ui import arrangement

    w = other_project
    w.doc.reset(Project())
    t = w.doc.add_track(AUDIO)
    w.doc.project.samples["s"] = Sample("s", "take", "take.wav")
    audio = np.full((48000 * 4, 2), 0.1, np.float32)
    audio[48000 * 3:] = 1.0  # loud, a second after the clip's end
    w.ctx.store.put("take.wav", audio)
    t.clips = [AudioClip("a", "s", 0.0, 0.0, 2.0)]
    monkeypatch.setattr(w.arrangement, "ppb", 22.0)
    w.ctx.live_update("content")
    w.arrangement.horizontalScrollBar().setValue(0)
    shapes = []
    real = arrangement.QPolygonF
    monkeypatch.setattr(arrangement, "QPolygonF", lambda points: shapes.append(points) or real(points))
    w.arrangement.grab()
    wave = max(shapes, key=len)
    ys = [p.y() for p in wave]
    assert len(wave) > 20 and max(ys) - min(ys) < 10  # a tenth of the height all along


def test_a_clip_beside_a_pile_is_still_painted(window):
    """One budget for the whole row made an intro clip vanish once ten takes lay on each other further right."""
    from PySide6.QtCore import QRectF

    from grooveborn.ui.arrangement import HEADER_W, MAX_LAYERS

    arr = window[0].arrangement
    intro, takes = ("intro", QRectF(HEADER_W, 0, 50, 58)), [(f"take {i}", QRectF(400, 0, 800, 58)) for i in range(12)]
    shown = [c for c, _ in arr._on_top([intro, *takes], 1200)]
    assert shown == ["intro", *(f"take {i}" for i in range(12 - MAX_LAYERS, 12))]
    for left in (-500.0, 0.0, 1199.5, 1200.0, 1201.0, 5000.0):  # partly or fully beside the view: never an error
        arr._on_top([(i, QRectF(left, 0, 3, 58)) for i in range(20)], 1200)


def test_long_patterns_paint_only_the_steps_on_screen(window, slot_errors, monkeypatch):
    """An imported drum track has thousands of steps; painting them all took half a second, 30 times a second."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPainter

    from grooveborn.core.devices import DRUM_PADS
    from grooveborn.core.model import INSTRUMENT, Note
    from grooveborn.ui import step_seq

    w, app = window
    cells = []

    class CountingPainter(QPainter):
        def drawRoundedRect(self, *args) -> None:
            cells.append(1)
            super().drawRoundedRect(*args)

    t = w.doc.add_track(INSTRUMENT, "drums", "Long")
    try:
        notes = [Note(36 + i % 14, i * 0.31, 0.25) for i in range(400)] + [Note(36, 0.02, 0.25), Note(36, 0.125, 0.25)]
        clip = w.doc.add_midi_clip(t.id, 0.0, 4000.0, notes)
        w.ctx.open_for_edit(clip.id)
        w.tabs.setCurrentWidget(w.steps)
        app.processEvents()
        grid, pat = w.steps.grid, w.doc.project.patterns[clip.pattern_id]
        assert grid.steps() == 16_000
        monkeypatch.setattr(step_seq, "QPainter", CountingPainter)
        grid.grab(QRect(5000, 0, 280, grid.height()))
        assert 0 < len(cells) <= 8 * 12 + 8  # ten columns and the ones cut by the edges, and the pad names
        by_cell = grid._by_cell(pat)
        for _key, pitch in DRUM_PADS:
            for step in range(600):
                assert by_cell.get((pitch, step)) is grid._find(pat, pitch, step), (pitch, step)
    finally:
        w.doc.remove_track(t.id)


def test_the_transport_shows_an_imported_songs_own_tempo_and_signature(window, tmp_path):
    """5/32 at 500 BPM showed as 5/2 at 300, and the next change of the numerator wrote the 2 into the song."""
    w, app = window
    before, bar = w.doc.project, w.transport
    try:
        assert w.load(_write_project(tmp_path / "odd.grooveborn", numerator=17, denominator=32, bpm=500.0))
        assert (bar.bpm.value(), bar.num.value(), bar.den.currentData()) == (500.0, 17, 32)
        bar.num.setValue(5)
        assert (w.doc.project.numerator, w.doc.project.denominator, w.doc.project.bpm) == (5, 32, 500.0)
        assert w.load(_write_project(tmp_path / "plain.grooveborn", bpm=90.0))  # the boxes narrow again, silently
        assert (bar.bpm.maximum(), bar.num.maximum(), w.doc.project.bpm, w.doc.dirty) == (300.0, 16, 90.0, False)
    finally:
        w.doc.reset(before)
        w._after_load()
        app.processEvents()


# ---- clipboard ----------------------------------------------------------------------------------------------------

def test_cut_and_paste_keeps_the_notes(window):
    """Cutting the only clip of a pattern removed the pattern, and pasting then did nothing: the notes were gone."""
    from grooveborn.core.document import Document
    from grooveborn.core.model import INSTRUMENT, Note
    from grooveborn.core.presets import new_project_template

    w, _app = window
    before = w.doc.project
    t = w.doc.add_track(INSTRUMENT, "synth", "Cut")
    c = w.doc.add_midi_clip(t.id, 0.0, 4.0, [Note(60, 0.0, 1.0), Note(64, 1.0, 1.0)])
    w.ctx.select_clips({c.id}, t.id)
    w.arrangement.cut()
    assert not t.clips
    w.arrangement.paste(4.0)
    w.arrangement.paste(8.0)
    first, second = w.doc.project.track(t.id).clips
    assert (first.start, second.start) == (4.0, 8.0) and first.pattern_id == second.pattern_id  # still linked
    assert [n.pitch for n in w.doc.project.patterns[first.pattern_id].notes] == [60, 64]
    w.doc.undo(); w.doc.undo(); w.doc.undo()
    assert len(w.doc.project.track(t.id).clips) == 1
    # into another project: the clipboard holds what the clips play
    other = Document()
    new_project_template(other)
    try:
        w.doc.reset(other.project)
        synth = next(x for x in other.project.tracks if x.instrument and x.instrument.kind == "synth")
        w.ctx.select_track(synth.id)
        w.arrangement.paste(0.0)
        [pasted] = synth.clips
        assert len(other.project.patterns[pasted.pattern_id].notes) == 2
    finally:
        w.doc.reset(before)
        w._after_load()


def _two_tracks(w):
    """Two synth tracks with a clip each, both clips selected; returns the tracks."""
    from grooveborn.core.model import INSTRUMENT, Note

    tracks = [w.doc.add_track(INSTRUMENT, "synth", name) for name in ("Bass", "Lead")]
    clips = [w.doc.add_midi_clip(t.id, i * 2.0, 4.0, [Note(40 + i, 0.0, 1.0)]) for i, t in enumerate(tracks)]
    w.ctx.select_clips({c.id for c in clips}, tracks[1].id)
    return tracks


def test_clips_of_several_tracks_are_pasted_onto_their_own_tracks(other_project):
    """The clips came out of a set in any order, and those of the first track went to the selected one."""
    from grooveborn.core.model import Project

    w = other_project
    w.doc.reset(Project())
    for _ in range(6):
        bass, lead = _two_tracks(w)
        w.arrangement.copy()
        w.arrangement.paste(8.0)
        assert [[c.start for c in t.clips] for t in (bass, lead)] == [[0.0, 8.0], [2.0, 10.0]]


def test_clips_of_several_tracks_paste_into_another_project(other_project):
    from grooveborn.core.model import Project

    w = other_project
    w.doc.reset(Project())
    _two_tracks(w)
    w.arrangement.copy()
    w.doc.reset(Project())
    w.arrangement.paste(0.0)
    p = w.doc.project
    assert [t.name for t in p.tracks] == ["Bass", "Lead"]
    assert [p.patterns[t.clips[0].pattern_id].notes[0].pitch for t in p.tracks] == [40, 41]
    w.doc.undo()
    assert not w.doc.project.tracks


def test_a_new_track_for_pasted_clips_sounds_like_the_old_one(other_project):
    """Drums pasted into another project were played by a synth."""
    from grooveborn.core.model import INSTRUMENT, Note, Project, Sample

    w = other_project
    w.doc.reset(Project())
    drums = w.doc.add_track(INSTRUMENT, "drums", "Beat")
    drums.instrument.params["vol0"] = -12.0
    drums.instrument.data["pad1"] = "snare"
    w.doc.project.samples["snare"] = Sample("snare", "My snare", "snare.wav")
    lead = w.doc.add_track(INSTRUMENT, "synth", "Lead")
    for t in (drums, lead):
        w.doc.add_midi_clip(t.id, 0.0, 4.0, [Note(36, 0.0, 1.0)])
    w.arrangement.select_all()
    w.arrangement.copy()
    w.doc.reset(Project())
    w.arrangement.paste(0.0)
    beat, second = w.doc.project.tracks
    assert (beat.name, beat.instrument.kind, beat.instrument.params["vol0"]) == ("Beat", "drums", -12.0)
    assert beat.instrument.id != drums.instrument.id and second.instrument.kind == "synth"
    assert w.doc.project.samples[beat.instrument.data["pad1"]].name == "My snare"


def test_a_clip_pasted_into_another_version_of_the_song_keeps_its_notes(other_project):
    """The pattern has the same id there but other notes: the pasted clip played those."""
    from grooveborn.core.model import Project

    w = other_project
    w.doc.reset(Project())
    bass, _lead = _two_tracks(w)
    older = w.doc.project.to_dict()
    w.ctx.select_clips({bass.clips[0].id}, bass.id)
    w.arrangement.copy()
    w.doc.reset(Project.from_dict(older))
    p = w.doc.project
    p.patterns[p.tracks[0].clips[0].pattern_id].notes[0].pitch = 99
    w.ctx.select_track(p.tracks[0].id)
    w.arrangement.paste(8.0)
    assert [p.patterns[c.pattern_id].notes[0].pitch for c in p.tracks[0].clips] == [99, 40]


# ---- opening while something is going on ---------------------------------------------------------------------------

def test_opening_a_project_lets_go_of_a_held_clip(other_project, tmp_path):
    """The edit stayed open: the next edits didn't reach the engine and closing didn't ask to save them."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from grooveborn.core.model import Project

    w = other_project
    w.doc.reset(Project())
    _two_tracks(w)
    arr = w.arrangement
    arr.horizontalScrollBar().setValue(0)
    row = arr.rows[0]
    QTest.mousePress(arr.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(arr.bx(1.0)), arr.ry(row) + 30))
    assert w.doc.in_transaction and arr._drag
    assert w.load(_write_project(tmp_path / "new.grooveborn"))
    assert not w.doc.in_transaction and arr._drag is None
    before = len(w.doc.project.tracks)
    w.add_audio_track()
    assert w.doc.dirty and w.doc.can_undo() and len(w.engine.runtimes) == before + 1


def test_a_recording_ends_before_another_project_opens(window, monkeypatch):
    """It went on, and its take landed in the new project; closing the window lost it without a word."""
    w, _app = window
    finished = []
    monkeypatch.setattr(w.recorder, "finish", lambda: (finished.append(w.doc.project), setattr(w.engine, "recording", False)))
    w.doc.dirty = False
    w.engine.recording = True
    assert w._confirm_discard() and finished == [w.doc.project] and not w.engine.playing


def test_each_opened_project_gets_the_whole_audio_allowance(other_project, tmp_path, monkeypatch):
    """The last project's share was given back only after the new one had loaded: its silent file was refused."""
    import numpy as np
    import soundfile as sf

    from grooveborn.audio import samples
    from grooveborn.core.document import Document
    from grooveborn.core.model import AUDIO
    from grooveborn.core.project_io import save_project

    monkeypatch.setattr(samples, "SHARED_ALLOWANCE", 40 << 20)  # room for one of these files
    w, paths = other_project, []
    for name in ("a", "b"):
        flac = tmp_path / f"{name}.flac"
        sf.write(flac, np.zeros((48000 * 20, 1), np.float32), 48000, format="FLAC")
        doc = Document()
        t = doc.add_track(AUDIO, name="Vox")
        doc.add_audio_clip(t.id, doc.add_sample(str(flac), name), 0.0, 1.0)
        paths.append(tmp_path / f"{name}.grooveborn")
        save_project(doc.project, paths[-1])
    for path in (*paths, paths[0]):
        assert w.load(str(path))
        [s] = w.doc.project.samples.values()
        assert w.ctx.store.cached(s.path) is not None


def test_new_while_playing_stops_the_play_button_too(other_project, monkeypatch):
    w, shown = other_project, []
    monkeypatch.setattr(w, "_confirm_discard", lambda: True)
    w.toggle_play()
    monkeypatch.setattr(w.transport, "set_playing", lambda on, _action: shown.append(on))
    w.new_project()
    assert not w.engine.playing and shown == [False]


# ---- limits a user can reach ---------------------------------------------------------------------------------------

def test_an_import_that_would_lock_the_project_is_taken_back(other_project, tmp_path, monkeypatch):
    """A MIDI file with hundreds of tracks made a project that saved fine and then never opened again."""
    from test_core import NOTE_OFF, NOTE_ON, _midi_file

    from grooveborn.core import validate
    from grooveborn.i18n import tr

    w = other_project
    path = _midi_file(tmp_path / "x.mid", NOTE_ON + NOTE_OFF)
    before = w.doc.project.to_dict()
    monkeypatch.setattr(validate, "MAX_TRACKS", len(before["tracks"]))
    w.import_files([path], "", 0.0)
    assert w.doc.project.to_dict() == before
    assert w.status_msg.text() == tr("msg.import_too_big", where="tracks")
    monkeypatch.undo()
    w.import_files([path], "", 0.0)
    assert len(w.doc.project.tracks) == len(before["tracks"]) + 1


def test_a_save_that_would_not_open_again_says_so(other_project, tmp_path, shown, monkeypatch):
    """It replaced the last file that opened. Now it goes beside it, and the project stays unsaved: closing asks."""
    from grooveborn.core import validate
    from grooveborn.core.presets import new_project_template
    from grooveborn.i18n import tr
    from grooveborn.ui import main_window

    w = other_project
    new_project_template(w.doc)
    path = tmp_path / "song.grooveborn"
    assert w._save_to(str(path)) and shown == [] and not w.doc.dirty
    good = path.read_bytes()
    w.add_audio_track()
    with monkeypatch.context() as m:
        m.setattr(validate, "MAX_TRACKS", 3)
        for _ in range(2):  # the second time into the same file
            assert not w._save_to(str(path))
            assert shown.pop() == tr("msg.saved_too_big", where="tracks", name="song (2).grooveborn")
        w._autosave()
    assert sorted(f.name for f in tmp_path.glob("*.grooveborn")) == ["song (2).grooveborn", "song.grooveborn"]
    assert path.read_bytes() == good and w.doc.dirty and w.doc.path == str(path) and shown == []
    assert not (main_window.app_dir("autosave") / "autosave.grooveborn").exists()
    w.doc.undo()
    assert w._save_to(str(path)) and not w.doc.dirty


# ---- boxes show what the project has, and write only what the user typed -------------------------------------------

def test_looking_at_a_long_pattern_doesnt_shorten_it(other_project, window):
    """The length boxes end at 256 bars and two decimals (piano roll) and at 16 bars (step sequencer): leaving the first
    cut a longer pattern, one step down in the second turned 120 bars into 15."""
    from grooveborn.core.model import INSTRUMENT, Project

    w, app = other_project, window[1]
    w.doc.reset(Project())
    t = w.doc.add_track(INSTRUMENT, "drums")
    for beats in (1280.0, 5.3333, 0.1):
        clip = w.doc.add_midi_clip(t.id, 0.0, beats)
        w.ctx.open_for_edit(clip.id)
        app.processEvents()
        w.piano.length.editingFinished.emit()  # clicking into the box and out again
        assert w.doc.project.patterns[clip.pattern_id].length == beats
    long = w.doc.add_midi_clip(t.id, 0.0, 480.0)
    w.ctx.open_for_edit(long.id)
    assert w.steps.bars.value() == 120
    w.steps.bars.stepDown()
    assert w.doc.project.patterns[long.pattern_id].length == 119 * 4.0
    w.piano.length.setValue(2.0)
    w.piano.length.editingFinished.emit()
    assert w.doc.project.patterns[long.pattern_id].length == 8.0


def test_the_tempo_box_follows_another_project_while_it_has_the_focus(other_project, window):
    from grooveborn.core.model import Project

    w, app = other_project, window[1]
    w.activateWindow()
    w.transport.bpm.setFocus()
    app.processEvents()
    w.doc.reset(Project(bpm=90.0))
    assert w.transport.bpm.value() == 90.0
    w.transport.bpm.stepUp()
    assert w.doc.project.bpm == 91.0
    w.arrangement.setFocus()


def test_only_the_keyboard_piano_looks_at_every_event(window):
    """Each event of each widget went through Python all the time: with a big song everything took a third longer."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from grooveborn.ui.main_window import MainWindow

    w, _app = window

    def filtered() -> int:
        """How many events the window's filter gets for a key and a repaint."""
        calls, code = [], MainWindow.eventFilter.__code__
        sys.setprofile(lambda frame, what, _arg: calls.append(what) if frame.f_code is code else None)
        try:
            QTest.keyClick(w.arrangement, Qt.Key.Key_F13)
            w.arrangement.viewport().repaint()
        finally:
            sys.setprofile(None)
        return calls.count("call")

    assert filtered() == 0
    w.set_piano(True)
    try:
        assert filtered() > 2
    finally:
        w.set_piano(False)
    assert filtered() == 0


def test_the_computer_keyboard_ends_with_midi(window):
    """The top octave's upper keys went up to note 136: a synth played them, a saved project can't hold them."""
    from PySide6.QtTest import QTest

    w, _app = window
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    w.arrangement.setFocus()
    octave, w.octave = w.octave, 108
    w.set_piano(True)
    try:
        w.engine.live.clear()
        QTest.keyClicks(w.arrangement, "QUIP")  # 120, 131, 132, 136
        assert {e[3] for e in w.engine.live} == {120}
    finally:
        w.set_piano(False)
        w.octave = octave


# ---- too little memory for warped audio ---------------------------------------------------------------------------

def test_an_export_without_memory_says_so_in_the_users_words(window, shown, monkeypatch):
    """numpy's "Unable to allocate 176. GiB for an array with shape…" reached the user, or nothing did."""
    from grooveborn.core.model import Project
    from grooveborn.i18n import tr
    from grooveborn.ui import main_window
    from grooveborn.ui.dialogs import EXPORT_FORMATS, RenderWorker

    w, _app = window

    def no_memory(*_a, **_k) -> None:
        raise MemoryError("Unable to allocate 176. GiB")

    results = []
    worker = RenderWorker(Project(), {"format": EXPORT_FORMATS[1], "sr": 44100, "range": "song", "tail": 0.0,
                                      "normalize": False, "stems": False, "path": "never written"})
    worker.done.connect(lambda err, files: results.append((err, files)))
    monkeypatch.setattr(worker.renderer, "render", no_memory)
    worker.run()
    assert results == [(tr("msg.no_memory"), [])]
    monkeypatch.setattr(main_window, "ExportDialog", type("Dialog", (), {
        "__init__": lambda self, *_a: None, "exec": lambda self: True, "values": lambda self: {}}))
    monkeypatch.setattr(main_window, "RenderWorker", no_memory)
    w.export_audio()
    assert shown == [tr("msg.export_failed", err=tr("msg.no_memory"))]


def test_a_damaged_midi_file_is_named_without_pythons_words(window, tmp_path):
    from grooveborn.i18n import tr

    w, _app = window
    (tmp_path / "bad.mid").write_bytes(b"MThd\x00\x00")
    w.import_files([str(tmp_path / "bad.mid")], "", 0.0)
    assert w.status_msg.text() == tr("msg.cant_read", name="bad.mid")


def test_clips_that_cant_be_warped_are_named(window, shown, monkeypatch):
    from grooveborn.audio.engine import WarpMemoryError
    from grooveborn.i18n import tr
    from grooveborn.ui import main_window

    w, _app = window
    text = tr("msg.warp_memory", names="take")
    monkeypatch.setattr(w.engine, "_sample_names", {"take.wav": "take"})
    monkeypatch.setattr(w.engine.warp, "starved", {"take.wav"})
    w._tick()
    assert w.status_msg.text() == text

    class Dialog:
        def __init__(self, *_a) -> None: ...
        def exec(self) -> bool:
            return True
        def values(self) -> dict:
            return {}

    def worker(*_a) -> None:
        raise WarpMemoryError(["take"])

    monkeypatch.setattr(main_window, "ExportDialog", Dialog)
    monkeypatch.setattr(main_window, "RenderWorker", worker)
    w.export_audio()
    assert shown == [tr("msg.export_failed", err=text)]


@pytest.mark.parametrize("available", [True, False])
def test_the_asio_setting_shows_only_where_asio_is_there(window, monkeypatch, available):
    from PySide6.QtWidgets import QFormLayout

    from grooveborn.ui.dialogs import AudioSettingsDialog

    w, _app = window
    monkeypatch.setattr("grooveborn.audio.asio.asio_available", lambda: available)
    monkeypatch.setattr("grooveborn.audio.engine.list_devices", lambda kind="output": [])
    dialog = AudioSettingsDialog(w.ctx, w.midi, w)
    try:
        assert (dialog.findChild(QFormLayout).indexOf(dialog.asio) >= 0) is available
        assert dialog.values()["asio"] is False
    finally:
        dialog.deleteLater()


@pytest.mark.parametrize("lang", ["hy", "ru", "en"])
def test_the_buttons_that_qt_names_are_translated(window, lang):
    """"Save", "Discard" and "Cancel" were English in every language: in all questions, and in most dialogs."""
    from PySide6.QtWidgets import QDialogButtonBox, QMessageBox

    from grooveborn import i18n

    w, _app = window
    before = i18n.language()
    i18n.set_language(lang)
    try:
        for box in (QMessageBox(w), QDialogButtonBox(w)):
            kinds = type(box).StandardButton
            for kind, key in ((kinds.Ok, "btn.ok"), (kinds.Cancel, "btn.cancel"), (kinds.Yes, "btn.yes"), (kinds.No, "btn.no"),
                              (kinds.Save, "btn.save"), (kinds.Discard, "btn.discard"), (kinds.Close, "btn.close")):
                assert box.addButton(kind).text().replace("&", "") == i18n.tr(key)
            box.deleteLater()
    finally:
        i18n.set_language(before)


def test_the_progress_of_a_separation_fits_its_place(window):
    """The bar was drawn over the time that is left."""
    from grooveborn.i18n import tr

    w, app = window
    panel = w.separation
    panel.label.setText(tr("status.separating", name="A song with a name that is much too long for it", n=99))
    panel.show()
    app.processEvents()
    places = [x.geometry() for x in (panel.label, panel.bar, panel.cancel_button)]
    assert all(a.right() < b.left() for a, b in zip(places, places[1:]))
    assert "99" in panel.label.text() and panel.cancel_button.width() < 160
    assert panel.label.fontMetrics().horizontalAdvance(panel.label.text()) <= panel.label.contentsRect().width()
    panel.hide()


@pytest.mark.parametrize("focused", [False, True])
def test_cancelling_a_separation_leaves_the_keys_to_the_arrangement(window, monkeypatch, focused):
    """The focus went on to the tempo box: Space no longer played, and digits changed the tempo."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from grooveborn.core.model import AudioClip, Sample
    from grooveborn.ui import separation

    w, app = window
    monkeypatch.setattr(separation.SeparationWorker, "start", lambda self: None)
    w.arrangement.setFocus()
    w.separation.start(AudioClip("c", "s", 0.0, 0.0, 4.0), Sample("s", "Song", "song.wav"), "two", (0.0, 4.0))
    task = w.separation._task
    try:
        app.processEvents()
        if focused:  # with the Tab key
            w.separation.cancel_button.setFocus()
        QTest.mouseClick(w.separation.cancel_button, Qt.MouseButton.LeftButton)
        assert task.worker.job.cancelled and w.focusWidget() is w.arrangement
    finally:
        w.separation.stop()  # or closing the window would ask, and wait
    assert w.focusWidget() is w.arrangement and not task.folder.exists() and task.folder not in w._temp_dirs


def test_separating_starts_from_the_clip_menu_and_from_edit(window, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QMenu

    from grooveborn.core.model import AUDIO, AudioClip, Sample
    from grooveborn.i18n import tr
    from grooveborn.ui import arrangement

    w, _app = window
    asked = []
    monkeypatch.setattr(w.separation, "ask", asked.append)
    w.ctx.separationRequested.disconnect()  # the real question, connected when the window was built
    w.ctx.separationRequested.connect(asked.append)

    class Menu(QMenu):
        def exec(self, *_):
            next(a for a in self.actions() if a.text() == tr("menu.separate")).trigger()

    monkeypatch.setattr(arrangement, "context_menu", lambda parent: Menu())
    t = w.doc.add_track(AUDIO, name="Song")
    with w.doc.edit("undo.add_clip", "content") as p:
        p.samples["sep"] = Sample("sep", "Song", "gone.wav")
        t.clips.append(AudioClip("sep-clip", "sep", 0.0, 0.0, 4.0))
    row = next(r for r in w.arrangement.rows if r.track.id == t.id)
    w.arrangement._clip_menu(row, t.clips[0], QPoint(0, 0))
    assert asked == ["sep-clip"]

    w.ctx.select_clips({"sep-clip"}, t.id)
    w.actions_["separate"].trigger()
    assert asked == ["sep-clip"] * 2
    w.ctx.select_clips(set())
    w.actions_["separate"].trigger()
    assert len(asked) == 2 and w.status_msg.text() == tr("hint.select_audio_clip")
    w.undo(); w.undo()


def test_another_project_waits_for_the_answer_and_ends_the_separation(window, monkeypatch):
    w, _app = window
    stopped = []
    monkeypatch.setattr(w.separation, "stop", lambda: stopped.append(True))
    monkeypatch.setattr(w.separation, "may_stop", lambda: False)
    project, w.doc.dirty = w.doc.project, False
    w.new_project()
    assert w.doc.project is project and not stopped
    monkeypatch.setattr(w.separation, "may_stop", lambda: True)
    w.new_project()
    assert w.doc.project is not project and stopped


def test_what_a_crash_left_of_a_separation_is_swept(tmp_path):
    import os

    from grooveborn.ui.main_window import sweep_cache

    old, new = tmp_path / "stems" / "old", tmp_path / "stems" / "new"
    for d in (old, new):
        d.mkdir(parents=True)
        (d / "vocals.flac").write_bytes(b"x")
    os.utime(old, (1.0, 1.0))
    sweep_cache(tmp_path)
    assert not old.exists() and new.exists()


@pytest.fixture
def studio(other_project, monkeypatch, slot_errors):
    """(window, sound card) with a song of one audio and one synth track, both with a clip of eight bars, at 120 BPM."""
    import numpy as np
    from sound_card import SoundCard

    from grooveborn.core.document import Document
    from grooveborn.core.model import AUDIO, INSTRUMENT, Note

    w = other_project
    monkeypatch.setattr(w.engine, "latency", 0.0)
    card = SoundCard(w.engine, monkeypatch)
    song = Document()
    song.add_track(AUDIO, name="Voice")
    synth = song.add_track(INSTRUMENT, "synth", name="Keys")
    song.add_midi_clip(synth.id, 0.0, 32.0, [Note(48, float(k), 0.5) for k in range(32)])
    w.doc.reset(song.project)
    w._after_load()
    w.ctx.store.put("old.wav", np.full((16 * w.engine.sr, 2), 0.1, np.float32))
    voice = w.doc.project.tracks[0]
    w.doc.add_audio_clip(voice.id, w.doc.add_sample("old.wav", "old"), 0.0, 16.0)
    yield w, card
    if w.engine.recording:
        w.recorder.finish()
    w.stop()
    w.actions_["punch"].setChecked(False)
    w.ctx.punch = False
    w.recorder.set_count_in(0)


def _set_region(w, first: float, last: float) -> None:
    with w.doc.edit("undo.loop", "transport"):
        w.doc.project.loop_start, w.doc.project.loop_end = first, last


def test_a_punched_take_replaces_the_region_and_one_undo_brings_it_back(studio):
    w, card = studio
    voice, keys = w.doc.project.tracks
    with w.doc.edit("undo.edit_clips", "structure"):
        voice.arm = keys.arm = True
    _set_region(w, 4.0, 8.0)
    w.actions_["punch"].trigger()
    before = w.doc.project.to_dict()
    w.actions_["record"].trigger()
    assert w.engine.recording and w.engine.playing
    card.run_to(5.0)
    w.engine.note(keys.id, True, 72, 0.5)
    card.run_to(6.0)
    w.engine.note(keys.id, False, 72)
    w._tick()
    w.grab()  # the take grows on both tracks
    assert w.engine.recording
    card.run_to(9.0)
    w._tick()
    assert not w.engine.recording and not w.actions_["record"].isChecked()
    assert w.engine.playing, "the song goes on behind the punch-out"

    voice, keys = w.doc.project.tracks
    old, new, rest = sorted(voice.clips, key=lambda c: c.start)
    assert [round(w.doc.project.clip_end(c), 4) for c in (old, new, rest)] == [4.0, 8.0, 32.0]
    assert (new.start, rest.start, rest.source_offset) == (4.0, 8.0, 4.0) and new.source_offset > 1.9
    assert old.sample_id == rest.sample_id != new.sample_id
    assert Path(w.doc.project.samples[new.sample_id].path).is_file()
    first, played, last = sorted(keys.clips, key=lambda c: c.start)
    assert (first.length, played.start, played.length, last.start, last.offset) == (4.0, 4.0, 4.0, 8.0, 8.0)
    note, = w.doc.project.patterns[played.pattern_id].notes
    assert note.pitch == 72 and note.start == pytest.approx(1.0, abs=0.03) and note.length == pytest.approx(1.0, abs=0.03)

    w.undo()
    assert w.doc.project.to_dict() == before
    w.redo()
    assert len(w.doc.project.tracks[0].clips) == 3


def test_a_take_without_punch_lies_over_the_bars_it_was_played_in(studio):
    w, card = studio
    keys = w.doc.project.tracks[1]
    w.ctx.select_track(keys.id)  # nothing is armed: the selected track is recorded
    w.seek(4.0)
    w.actions_["record"].trigger()
    card.run_to(5.0)
    w.engine.note(keys.id, True, 72)
    card.run_to(9.5)
    w.actions_["record"].trigger()
    assert w.engine.playing and not w.engine.recording
    old, new = w.doc.project.tracks[1].clips
    assert (old.start, old.length) == (0.0, 32.0) and (new.start, new.length) == (4.0, 8.0)
    assert len(w.doc.project.tracks[0].clips) == 1


def test_the_count_in_shows_counts_and_can_be_called_off(studio):
    from grooveborn.i18n import tr

    w, card = studio
    w.ctx.select_track(w.doc.project.tracks[1].id)
    off, one, two = w.recorder.count_menu.actions()
    assert off.isChecked() and w.settings.value("audio/count_in", 0, type=int) == 0
    two.trigger()
    assert w.settings.value("audio/count_in", 0, type=int) == 2
    one.trigger()
    assert one.isChecked() and not two.isChecked() and w.settings.value("audio/count_in", 0, type=int) == 1
    w.actions_["record"].trigger()
    assert w.status_msg.text() == tr("msg.count_in")
    w._tick()
    assert w.transport.pos_label.text() == "– 4" and w.engine.beat() == 0.0
    card.run(3)
    w.actions_["record"].trigger()
    assert not w.engine.playing and not w.engine.recording and w.status_msg.text() == tr("msg.nothing_recorded")
    assert not w.doc.can_undo() or w.doc.undo_label() != "menu.record"
    w._tick()
    assert w.transport.pos_label.text() == "1.1.000"
    w.actions_["play"].trigger()  # playing alone never counts
    assert w.engine.playing and w.engine.count_beats == 0


def test_punch_needs_a_region_and_a_playhead_before_it(studio):
    from grooveborn.i18n import tr

    w, _card = studio
    w.ctx.select_track(w.doc.project.tracks[1].id)
    _set_region(w, 0.0, 0.0)
    w.seek(9.0)
    w.actions_["punch"].trigger()
    assert (w.doc.project.loop_start, w.doc.project.loop_end) == (8.0, 24.0)
    w.seek(24.0)
    w.actions_["record"].trigger()
    assert not w.engine.recording and not w.engine.playing and not w.actions_["record"].isChecked()
    assert w.status_msg.text() == tr("msg.punch_passed")


def test_a_punched_take_waits_for_the_end_of_a_drag(studio):
    """Its edit would become part of the drag's."""
    w, card = studio
    w.ctx.select_track(w.doc.project.tracks[1].id)
    _set_region(w, 0.0, 1.0)
    w.actions_["punch"].trigger()
    w.actions_["record"].trigger()
    card.run_to(1.1)
    w.doc.begin("undo.edit_clips")
    w.recorder.tick()
    assert w.engine.recording
    w.doc.commit("content")
    w.recorder.tick()
    assert not w.engine.recording


def test_new_audio_settings_end_a_recording(studio, monkeypatch):
    """The take went on with another sample rate, and all its positions were wrong."""
    from types import SimpleNamespace

    from grooveborn.ui import main_window

    w, card = studio
    w.ctx.select_track(w.doc.project.tracks[1].id)
    values = {"output": None, "input": None, "sr": w.engine.sr, "block": w.engine.block, "midi": None, "click": 0.5,
              "asio": False}
    monkeypatch.setattr(main_window, "AudioSettingsDialog",
                        lambda *_args: SimpleNamespace(exec=lambda: True, values=lambda: values))
    monkeypatch.setattr(w.engine, "open_stream", lambda *_args: True)
    w.actions_["record"].trigger()
    card.run(5)
    w.audio_settings()
    assert not w.engine.recording and not w.actions_["record"].isChecked()


def test_an_empty_audio_track_says_how_to_record(studio, monkeypatch):
    from grooveborn.core.model import AUDIO
    from grooveborn.ui.arrangement import ArrangementView

    w, card = studio
    hints = []
    paint = ArrangementView._paint_hint
    monkeypatch.setattr(ArrangementView, "_paint_hint",
                        staticmethod(lambda p, y, vw: (hints.append(y), paint(p, y, vw))))
    w.arrangement.viewport().grab()
    assert hints == []  # both tracks have something
    empty = w.doc.add_track(AUDIO, index=0)
    w.arrangement.viewport().grab()
    assert set(hints) == {w.arrangement.ry(w.arrangement.rows[0])}
    hints.clear()
    w.ctx.select_track(empty.id)
    w.actions_["record"].trigger()
    card.run(3)
    w.arrangement.viewport().grab()
    assert hints == []  # it is being recorded


def _record(w, card, first: float, last: float) -> None:
    """A take of the selected track from one beat to another."""
    w.seek(first)
    w.actions_["record"].trigger()
    card.run_to(last)


def test_a_click_on_the_ruler_during_a_punched_take_doesnt_harm_it(studio):
    """The ruler moves the playhead at once. The take was then filled with what came later in the song."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    w, card = studio
    voice = w.doc.project.tracks[0]
    w.ctx.select_track(voice.id)
    _set_region(w, 8.0, 12.0)
    w.actions_["punch"].trigger()
    _record(w, card, 0.0, 1.0)
    w.arrangement.horizontalScrollBar().setValue(0)
    QTest.mouseClick(w.arrangement.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(int(w.arrangement.bx(7.0)) + 1, 20))
    assert w.engine.beat() == pytest.approx(7.0) and w.engine.recording
    while w.engine.recording and w.engine.beat() < 20.0:
        card.run(1)
        w._tick()
    assert w.engine.beat() < 12.3
    old, new, rest = sorted(w.doc.project.tracks[0].clips, key=lambda c: c.start)
    assert (new.start, w.doc.project.clip_end(new), rest.start) == (8.0, pytest.approx(12.0), 12.0)


@pytest.mark.parametrize("bpm", [120.0, 125.0, 140.0, 174.0])
def test_a_punched_take_replaces_exactly_the_notes_of_its_region(studio, bpm):
    """Beats are rounded to samples. At most tempos the old note on the punch-in stayed, or the first one behind the
    punch-out was lost."""
    from grooveborn.core.timeline import clip_notes

    w, card = studio
    with w.doc.edit("tip.tempo", "transport"):
        w.doc.project.bpm = bpm
    keys = w.doc.project.tracks[1].id
    w.ctx.select_track(keys)
    w.actions_["punch"].trigger()
    for first, last in ((1.0, 2.0), (3.0, 5.0), (7.0, 9.0)):
        _set_region(w, first, last)
        _record(w, card, first, first + 0.4)
        w.engine.note(keys, True, 72)
        while w.engine.recording:
            card.run(1)
            w._tick()
        w.stop()
    p = w.doc.project
    old = sorted(round(start, 3) for clip in p.tracks[1].clips
                 for start, _length, pitch, _velocity in clip_notes(clip, p.patterns[clip.pattern_id]) if pitch == 48)
    assert old == [0.0, 2.0, 5.0, 6.0, *map(float, range(9, 32))]


def test_the_tempo_box_doesnt_break_a_take_of_notes_apart(studio):
    """Every step of it began another clip, and only those with new notes replaced the old ones."""
    from grooveborn.core.timeline import clip_notes

    w, card = studio
    keys = w.doc.project.tracks[1].id
    w.ctx.select_track(keys)
    _set_region(w, 4.0, 8.0)
    w.actions_["punch"].trigger()
    _record(w, card, 0.0, 4.5)
    w.engine.note(keys, True, 72)
    card.run_to(6.0)
    w.transport.bpm.setValue(121.0)
    while w.engine.recording:
        card.run(1)
        w._tick()
    p = w.doc.project
    assert [(round(c.start, 6), round(c.length, 6)) for c in sorted(p.tracks[1].clips, key=lambda c: c.start)] == [
        (0.0, 4.0), (4.0, 4.0), (8.0, 24.0)]
    inside = [n for c in p.tracks[1].clips for n in clip_notes(c, p.patterns[c.pattern_id]) if 4.0 <= n[0] < 8.0]
    (_start, length, pitch, _velocity), = inside
    assert pitch == 72 and length == pytest.approx(3.5, abs=0.05)


def test_a_take_whose_track_is_gone_gets_a_new_one(studio):
    """It said "Recording added", but the take was on no track."""
    from grooveborn.core.model import AUDIO, INSTRUMENT

    w, card = studio
    voice, keys = (t.id for t in w.doc.project.tracks)
    for track in w.doc.project.tracks:
        track.arm = True
    _record(w, card, 0.0, 1.0)
    w.engine.note(keys, True, 72)
    card.run_to(2.0)
    w.doc.remove_track(voice)
    w.doc.remove_track(keys)
    w.actions_["record"].trigger()
    tracks = w.doc.project.tracks
    assert [(t.kind, len(t.clips)) for t in tracks] == [(AUDIO, 1), (INSTRUMENT, 1)]
    w.undo()
    assert w.doc.project.tracks == []  # one step


def test_a_take_that_cant_be_written_asks_for_another_place(studio, monkeypatch, tmp_path):
    """On a full disk it was gone, and the song played on after Stop."""
    from grooveborn.i18n import tr
    from grooveborn.ui import recording

    w, card = studio
    w.ctx.select_track(w.doc.project.tracks[0].id)
    said, answers = [], [str(tmp_path / "missing" / "take.wav"), str(tmp_path / "my.song"), ""]
    monkeypatch.setattr(recording, "show_message", lambda _parent, _icon, text: said.append(text))
    monkeypatch.setattr(recording.QFileDialog, "getSaveFileName", lambda *_args: (answers.pop(0), ""))
    monkeypatch.setattr(w.recorder, "folder", lambda: tmp_path / "gone")  # writing there fails
    _record(w, card, 0.0, 1.0)
    w.stop()
    assert said == [tr("msg.take_not_saved")] * 2 and not w.engine.playing
    assert (tmp_path / "my.song.wav").is_file() and len(w.doc.project.tracks[0].clips) == 2
    before = w.doc.project.to_dict()
    _record(w, card, 0.0, 1.0)
    w.stop()  # and now the user gives up
    assert answers == [] and w.doc.project.to_dict() == before and not w.engine.recording


def test_punch_ends_with_the_project_and_waits_for_the_end_of_a_take(studio):
    from grooveborn.core.document import Document

    w, card = studio
    w.ctx.select_track(w.doc.project.tracks[1].id)
    punch = w.actions_["punch"]
    _record(w, card, 0.0, 0.5)
    assert not punch.isEnabled()  # it would have changed only the picture
    w.actions_["record"].trigger()
    assert punch.isEnabled()
    punch.trigger()
    assert w.ctx.punch and punch.isChecked()
    w.doc.reset(Document().project)
    w._after_load()
    assert not w.ctx.punch and not punch.isChecked()


def test_recording_makes_the_region_that_undo_took_away(studio):
    """R said that the playhead was past the region, at the very first beat."""
    w, _card = studio
    w.ctx.select_track(w.doc.project.tracks[1].id)
    _set_region(w, 0.0, 0.0)
    w.actions_["punch"].trigger()
    w.undo()
    assert w.doc.project.loop_end == 0.0
    w.actions_["record"].trigger()
    assert w.engine.recording and w.doc.project.loop_end == 16.0


def test_the_end_of_a_take_isnt_part_of_a_drag(studio):
    w, card = studio
    w.ctx.select_track(w.doc.project.tracks[1].id)
    _record(w, card, 0.0, 1.0)
    w.engine.note(w.doc.project.tracks[1].id, True, 72)
    card.run_to(2.0)
    w.doc.begin("undo.edit_clips")
    w.doc.project.tracks[0].clips[0].start = 1.0
    w.actions_["record"].trigger()
    assert not w.doc.in_transaction and w.doc.undo_label() == "menu.record"
    w.undo()
    assert w.doc.undo_label() == "undo.edit_clips" and w.doc.project.tracks[0].clips[0].start == 1.0


def test_without_a_sound_card_nothing_is_counted(studio, monkeypatch):
    """The count never ended, and the whole recording of the microphone was lost."""
    w, _card = studio
    w.ctx.select_track(w.doc.project.tracks[0].id)
    w.recorder.set_count_in(2)
    monkeypatch.setattr(w.engine, "stream", None)
    w.actions_["record"].trigger()
    assert w.engine.recording and w.engine.count_beats == 0


@pytest.mark.skipif(sys.platform != "win32", reason="the width is that of Windows' own font")
@pytest.mark.parametrize("lang", ["hy", "ru", "en"])
def test_the_whole_transport_bar_fits_on_a_small_laptop(window, lang):
    """In Armenian and Russian the level meter fell off its end on a screen 1366 pixels wide."""
    from grooveborn import i18n
    from grooveborn.ui.transport import TransportBar

    w, _app = window
    before = i18n.language()
    i18n.set_language(lang)
    try:
        bar = TransportBar(w.ctx, w.actions_, w.recorder.count_menu)
        assert bar.sizeHint().width() <= 1366
        w.ctx.changed.disconnect(bar.sync)
        w.ctx.toolChanged.disconnect(bar._tool_changed)
        bar.deleteLater()
    finally:
        i18n.set_language(before)
