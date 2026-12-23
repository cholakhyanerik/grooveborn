"""Qt without a screen, for every test: it has to be set before the first QApplication, whichever file creates it."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Windows and macOS: the offscreen platform finds no fonts by itself, and text sizes (layouts) would be wrong.
# Linux uses fontconfig and needs nothing.
_FONT_DIRS = {"win32": Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", "darwin": Path("/System/Library/Fonts")}
if sys.platform in _FONT_DIRS and _FONT_DIRS[sys.platform].is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", str(_FONT_DIRS[sys.platform]))
