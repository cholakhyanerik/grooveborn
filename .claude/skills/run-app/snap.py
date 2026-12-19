"""Render Grooveborn's main window headless and save a PNG per language (rules 14, 15).

    uv run python .claude/skills/run-app/snap.py --out <folder> [--lang hy ru en] [--tab 0..3] [--size 1456x940]

Uses its own temporary QSettings, so the user's settings are never touched, and an offline engine,
so no audio device is opened. Prints the paths of the written files.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The offscreen platform has no font database of its own: point it at the system fonts, or text renders as boxes.
FONT_DIRS = {"win32": Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", "darwin": Path("/System/Library/Fonts")}
os.environ.setdefault("QT_QPA_FONTDIR", str(FONT_DIRS.get(sys.platform, Path("/usr/share/fonts"))))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--lang", nargs="+", default=["hy", "ru", "en"], choices=["hy", "ru", "en"])
    parser.add_argument("--tab", type=int, default=0, help="bottom panel: 0 piano roll, 1 step sequencer, 2 mixer, 3 devices")
    parser.add_argument("--size", default="1456x940")
    args = parser.parse_args()
    width, height = (int(v) for v in args.size.lower().split("x"))

    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtWidgets import QApplication

    QCoreApplication.setOrganizationName("GroovebornSnap")
    QCoreApplication.setApplicationName("GroovebornSnap")
    cfg = tempfile.mkdtemp(prefix="grooveborn-snap-")
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, cfg)
    app = QApplication.instance() or QApplication([])

    from grooveborn import i18n
    from grooveborn.audio.engine import Engine
    from grooveborn.audio.samples import SampleStore
    from grooveborn.core.document import Document
    from grooveborn.ui import theme
    from grooveborn.ui.context import Context
    from grooveborn.ui.main_window import MainWindow

    theme.apply(app)
    args.out.mkdir(parents=True, exist_ok=True)
    for lang in args.lang:
        i18n.set_language(lang)
        store = SampleStore(48000)
        settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "snap", lang)
        ctx = Context(Document(), Engine(store, 48000, 512, realtime=False), store, settings)
        win = MainWindow(ctx)
        win.resize(width, height)
        win.show()
        win.tabs.setCurrentIndex(args.tab)
        app.processEvents()
        path = args.out / f"grooveborn-{lang}-tab{args.tab}.png"
        win.grab().save(str(path))
        print(path)
        win.doc.dirty = False
        win.close()
        ctx.engine.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
