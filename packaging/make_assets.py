"""Render the Grooveborn logo into every icon/tile size the stores need.

    uv run python packaging/make_assets.py

Writes packaging/windows/Assets/*.png (MSIX tiles), packaging/windows/grooveborn.ico,
packaging/icon.png and the website's favicons (web/public/favicon.svg, favicon-32.png).
Uses Qt only (no extra dependencies).
"""

import os
import re
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgGenerator

from grooveborn.ui.widgets import draw_logo

TILES = {  # name: (width, height, logo size)
    "StoreLogo.png": (50, 50, 50),
    "Square44x44Logo.png": (44, 44, 44),
    "Square71x71Logo.png": (71, 71, 56),
    "Square150x150Logo.png": (150, 150, 96),
    "Square310x310Logo.png": (310, 310, 200),
    "Wide310x150Logo.png": (310, 150, 96),
    "SplashScreen.png": (620, 300, 180),
}


def render(w: int, h: int, logo: int, bg: str | None = None) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(bg) if bg else Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate((w - logo) / 2, (h - logo) / 2)
    draw_logo(p, logo)
    p.end()
    return img


def png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba.data())


def write_ico(path: Path, sizes=(16, 24, 32, 48, 64, 128, 256)) -> None:
    blobs = [png_bytes(render(s, s, s)) for s in sizes]
    out = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    for s, b in zip(sizes, blobs, strict=True):
        out += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(b), offset)
        offset += len(b)
    path.write_bytes(out + b"".join(blobs))


def logo_svg() -> str:
    """The logo as SVG, painted by the same draw_logo() as every PNG (sizes in px, not Qt's mm)."""
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    gen = QSvgGenerator()
    gen.setOutputDevice(buf)
    gen.setSize(QSize(256, 256))
    gen.setViewBox(QRect(0, 0, 256, 256))
    gen.setTitle("Grooveborn")
    p = QPainter(gen)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_logo(p, 256)
    p.end()
    svg, n = re.subn(r'width="[^"]*" height="[^"]*"', 'width="256" height="256"', bytes(ba.data()).decode(), count=1)
    if n != 1:
        raise RuntimeError("QSvgGenerator's output changed: set the SVG's size another way")
    return svg


def main() -> None:
    QGuiApplication([])
    assets = ROOT / "packaging" / "windows" / "Assets"
    assets.mkdir(parents=True, exist_ok=True)
    for name, (w, h, logo) in TILES.items():
        render(w, h, logo).save(str(assets / name))
    write_ico(ROOT / "packaging" / "windows" / "grooveborn.ico")
    render(1024, 1024, 1024).save(str(ROOT / "packaging" / "icon.png"))
    web = ROOT / "web" / "public"
    (web / "favicon.svg").write_text(logo_svg(), encoding="utf-8", newline="\n")
    render(32, 32, 32).save(str(web / "favicon-32.png"))
    print("assets written to", assets)


if __name__ == "__main__":
    _ = QRectF
    main()
