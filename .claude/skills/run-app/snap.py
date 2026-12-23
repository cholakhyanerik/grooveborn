"""Render Grooveborn's main window headless and save PNGs per language (rules 14, 15).

    uv run python .claude/skills/run-app/snap.py --out <folder> [--lang hy ru en] [--tab 0..3] [--size 1456x940]
    uv run python .claude/skills/run-app/snap.py --store --out store/screenshots [--lang hy ru en]

Uses its own temporary QSettings and app-data folder (removed at the end), so the user's settings and files
are never touched, and never opens an audio device. Prints the paths of the written files.

--store renders the Microsoft Store pictures at 1920x1080 into <out>/<lang>/: the demo mid-song with the Lead
melody open, a filter sweep on the Pad, meter levels and CPU load measured by rendering the demo, and the
browser on its Instruments tab (never the user's own folders).
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The offscreen platform has no font database of its own: point it at the system fonts, or text renders as boxes.
FONT_DIRS = {"win32": Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", "darwin": Path("/System/Library/Fonts")}
os.environ.setdefault("QT_QPA_FONTDIR", str(FONT_DIRS.get(sys.platform, Path("/usr/share/fonts"))))

STORE_SIZE = (1920, 1080)  # the Store's recommended screenshot size
STORE_SHOTS = (("01-arrangement", 0), ("02-step-sequencer", 1), ("03-mixer", 2), ("04-instrument-effects", 3))
PLAYHEAD = 21.0  # bar 6, beat 2: every demo track is playing
PAD_SWEEP = [(0.0, 350.0), (8.0, 4000.0), (16.0, 900.0), (24.0, 9000.0), (32.0, 1500.0)]  # (beat, cutoff Hz)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--lang", nargs="+", default=["hy", "ru", "en"], choices=["hy", "ru", "en"])
    parser.add_argument("--tab", type=int, default=0, help="bottom panel: 0 piano roll, 1 step sequencer, 2 mixer, 3 devices")
    parser.add_argument("--size", default="1456x940")
    parser.add_argument("--store", action="store_true", help="the four Store pictures per language, 1920x1080")
    args = parser.parse_args()
    size = STORE_SIZE if args.store else tuple(int(v) for v in args.size.lower().split("x"))

    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    tmp = Path(tempfile.mkdtemp(prefix="grooveborn-snap-"))
    QCoreApplication.setOrganizationName("GroovebornSnap")
    QCoreApplication.setApplicationName("GroovebornSnap")
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp / "settings"))
    app = QApplication.instance() or QApplication([])

    from grooveborn import i18n
    from grooveborn.ui import main_window, theme

    def app_dir(*parts: str) -> Path:
        p = tmp.joinpath("appdata", *parts)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def no_audio(win) -> None:  # stands in for MainWindow.start_audio
        win.status_dev.setText(f"{win.engine.sr} Hz  ·  {win.engine.block}")

    main_window.app_dir = app_dir
    main_window.MainWindow.start_audio = no_audio
    theme.apply(app)
    # The system finds a missing glyph in another font; the offscreen platform doesn't, and a symbol next to
    # Armenian text ("↳ Սինթեզատոր") came out as a box that the real window never shows.
    for family in app.font().families():
        QFont.insertSubstitution(family, "Segoe UI Symbol")
    try:
        for lang in args.lang:
            i18n.set_language(lang)
            win = open_window(lang, size)
            app.processEvents()
            if args.store:
                win.timer.stop()  # meters and CPU come from render_until(), not from the idle engine
                stage_scene(win)
                for name, tab in STORE_SHOTS:
                    print(grab(win, app, tab, args.out / lang / f"{name}.png", store=True))
            else:
                print(grab(win, app, args.tab, args.out / f"grooveborn-{lang}-tab{args.tab}.png"))
            if win.engine.stream is not None:
                raise SystemExit("snap.py opened an audio device: it must never do that")
            win.doc.dirty = False
            win.close()
            win.ctx.settings.sync()  # written later, they would bring the removed folder back
            win.engine.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


def open_window(lang: str, size: tuple[int, int]):
    from PySide6.QtCore import QSettings

    from grooveborn.audio.engine import Engine
    from grooveborn.audio.samples import SampleStore
    from grooveborn.core.document import Document
    from grooveborn.ui.context import Context
    from grooveborn.ui.main_window import MainWindow

    store = SampleStore(48000)
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "snap", lang)
    # A real-time engine measures its CPU load; no stream is opened, the script calls process() itself.
    ctx = Context(Document(), Engine(store, 48000, 512), store, settings)
    win = MainWindow(ctx)
    win.resize(*size)
    win.show()
    return win


def demo_track(win, name: str):
    t = next((t for t in win.doc.project.tracks if t.name == name), None)
    if t is None:
        raise SystemExit(f"the demo project has no track {name!r}: update snap.py's Store scene")
    return t


def stage_scene(win) -> None:
    """The Store scene: the browser shows the built-in instruments, the Pad's filter sweeps."""
    from grooveborn.core.model import AutomationLane, new_id

    win.browser.tabs.setCurrentIndex(1)
    pad = demo_track(win, "Pad")
    with win.doc.edit("store scene", "content", "structure"):
        pad.automation.append(AutomationLane(new_id(), f"dev:{pad.instrument.id}:cutoff", list(PAD_SWEEP)))


def render_until(win, beat: float) -> None:
    """Play the demo into the meters and the CPU reading, ending at `beat` (two beats of lead-in)."""
    eng = win.engine
    eng.set_position(beat - 2.0)
    eng.play()
    blocks = 0  # a loop that ends before `beat` would never get there
    for until in (beat - 0.1, beat):
        if until == beat:
            eng.meters()  # the meters show only the last few blocks, like a live window
        while eng.beat() < until:
            eng.process(eng.block)
            blocks += 1
            if blocks * eng.block > 10 * eng.sr:
                raise SystemExit(f"the demo never reached beat {beat}: is it inside the loop? (snap.py PLAYHEAD)")
    eng.stop()
    win._tick()


def grab(win, app, tab: int, path: Path, store: bool = False) -> Path:
    if store:
        lead, drums = demo_track(win, "Lead"), demo_track(win, "Drums")
        if tab == 1:  # a drum clip opens in the step sequencer when it is the current tab
            win.tabs.setCurrentIndex(tab)
            win.ctx.open_for_edit(drums.clips[0].id)
        else:
            win.ctx.open_for_edit(lead.clips[0].id)
            win.tabs.setCurrentIndex(tab)
        app.processEvents()
        render_until(win, PLAYHEAD)
    else:
        win.tabs.setCurrentIndex(tab)
    app.processEvents()
    path.parent.mkdir(parents=True, exist_ok=True)
    win.grab().save(str(path))
    return path


if __name__ == "__main__":
    sys.exit(main())
