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
    from grooveborn.ui import theme
    from grooveborn.ui.context import Context
    from grooveborn.ui.main_window import MainWindow

    theme.apply(app)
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


def test_browser_tabs_fit_in_the_main_window(window):
    w, app = window
    w.resize(1366, 768)  # a common laptop screen
    app.processEvents()
    bar = w.browser.tabs.tabBar()
    for i in range(bar.count()):
        assert bar.tabRect(i).width() >= bar.tabSizeHint(i).width(), bar.tabText(i)
    assert bar.tabRect(bar.count() - 1).right() < bar.width()
