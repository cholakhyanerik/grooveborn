# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec — one-folder build (fast start, LGPL-friendly: Qt stays as separate DLLs).
#   uv run pyinstaller packaging/grooveborn.spec --noconfirm --clean
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent  # noqa: F821 (SPECPATH is provided by PyInstaller)
sys.path.insert(0, str(ROOT / "src"))
from grooveborn import __version__  # noqa: E402
from PyInstaller.utils.hooks import collect_data_files  # noqa: E402

# PortAudio and libsndfile ship inside these packages
extra_datas = []
for pkg in ("_sounddevice_data", "_soundfile_data"):
    try:
        extra_datas += collect_data_files(pkg, include_py_files=False)
    except Exception:  # not present on this platform (e.g. Linux uses the system PortAudio)
        pass

# The network of "Separate into Tracks": the app never downloads anything, so no build may go out without it
sys.path.insert(0, str(ROOT / "packaging"))
from stem_model import MODEL_FILE, MODEL_SHA256, sha256  # noqa: E402

MODEL = ROOT / "models" / MODEL_FILE
if not MODEL.is_file() or sha256(MODEL) != MODEL_SHA256:
    raise SystemExit(f"{MODEL} is missing or isn't the right one: uv run python packaging/stem_model.py")
extra_datas.append((str(MODEL), "models"))
extra_datas += [(str(ROOT / name), ".") for name in ("LICENSE", "THIRD_PARTY_NOTICES.md")]

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT / "src")],
    datas=extra_datas,
    hiddenimports=[
        # imported with Python 3.15 `lazy import` or inside functions; listed so the analyser never misses them
        "sounddevice", "_sounddevice_data", "soundfile", "_soundfile_data", "scipy.signal",
        "grooveborn.audio.plugins.clap", "grooveborn.audio.plugins.vst3", "grooveborn.audio.plugins.scan",
        "grooveborn.audio.stems.job", "grooveborn.audio.stems.song", "grooveborn.audio.stems.network",
    ],
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore"],
    noarchive=False,
    optimize=1,
)
# Steinberg's licence for ASIO isn't signed, so its PortAudio libraries stay out (THIRD_PARTY_NOTICES.md); PyInstaller's
# own hook for sounddevice collects them too, so they are removed from the result
a.datas = [entry for entry in a.datas if not entry[0].lower().endswith("-asio.dll")]
a.binaries = [entry for entry in a.binaries if not entry[0].lower().endswith("-asio.dll")]
pyz = PYZ(a.pure)  # noqa: F821

icon = ROOT / "packaging" / "windows" / "grooveborn.ico"
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Grooveborn",
    console=False,
    icon=str(icon if sys.platform == "win32" else ROOT / "packaging" / "icon.png"),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Grooveborn", upx=False)  # noqa: F821

if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821
        coll,
        name="Grooveborn.app",
        icon=str(ROOT / "packaging" / "icon.png"),
        bundle_identifier="app.grooveborn.Grooveborn",
        version=__version__,
        info_plist={
            "NSMicrophoneUsageDescription": "Grooveborn records audio from your microphone or audio interface.",
            "NSHighResolutionCapable": True,
            "CFBundleDocumentTypes": [{"CFBundleTypeName": "Grooveborn Project", "CFBundleTypeExtensions": ["grooveborn"],
                                       "CFBundleTypeRole": "Editor"}],
        },
    )
