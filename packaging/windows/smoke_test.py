"""Does the app in an MSIX work? `store.yml` asks before it sends the package to the Store.

    uv run python packaging/windows/smoke_test.py dist/Grooveborn-X.Y.Z.0-x64.msix

It unpacks the package and separates three seconds of sound with the real network, which needs Python, NumPy, libsndfile
and the model inside the build. Then, only on GitHub's computers, it opens the window (on yours, it would use your own
settings).
"""

import ctypes
import os
import re
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np
import soundfile as sf

from grooveborn import APP_NAME
from grooveborn.audio.stems import job

WINDOW_AFTER_S, CLOSED_AFTER_S = 90, 60
WM_CLOSE = 0x0010


def unpack(package: Path, folder: Path) -> Path:
    """The package's program, unpacked as Windows does it."""
    kits = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits" / "10" / "bin"
    tool = max(kits.glob("*/x64/makeappx.exe"))
    subprocess.run([str(tool), "unpack", "/p", str(package), "/d", str(folder)], check=True, stdout=subprocess.DEVNULL)
    manifest = (folder / "AppxManifest.xml").read_text(encoding="utf-8-sig")
    version = re.search(r'<Identity[^>]*\sVersion="([^"]+)"', manifest)
    if version is None or package.name != f"Grooveborn-{version[1]}-x64.msix":
        raise SystemExit(f"{package.name} says that it is {version and version[1]}")
    missing = [name for name in re.findall(r'"(Assets\\[^"]+)"', manifest)
               if not list((folder / "Assets").glob(f"{Path(name).stem}*.png"))]
    if missing:
        raise SystemExit(f"not in the package: {missing}")
    return folder / re.search(r'Executable="([^"]+)"', manifest)[1]


def separate(exe: Path) -> None:
    job.command = lambda: [str(exe), job.FLAG]
    t = np.arange(3 * job.RATE) / job.RATE
    sound = np.stack([0.3 * np.sin(2 * np.pi * 220 * t), 0.3 * np.sin(2 * np.pi * 330 * t)], 1).astype(np.float32)
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "sound.wav"
        sf.write(source, sound, job.RATE, subtype="FLOAT")
        began = time.monotonic()
        files = job.Job(job.Request(str(source), folder, "two")).run(lambda _share: None)
        together = sum(sf.read(path, dtype="float32")[0] for path in files.values())
    if np.abs(together - sound).max() > 1e-4:
        raise SystemExit("the parts together aren't the sound")
    print(f"{', '.join(files)}: separated in {time.monotonic() - began:.0f} s")


def windows_of(pid: int) -> dict[int, str]:
    """The visible windows of a process: handle -> title"""
    user32, found = ctypes.WinDLL("user32"), {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window: int, _data: int) -> bool:
        owner, title = wintypes.DWORD(), ctypes.create_unicode_buffer(200)
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(window) and user32.GetWindowTextW(window, title, 200):
            found[window] = title.value
        return True

    user32.EnumWindows(look, 0)
    return found


def open_window(exe: Path) -> None:
    app = subprocess.Popen([str(exe)])
    try:
        end = time.monotonic() + WINDOW_AFTER_S
        while not (window := next((w for w, title in windows_of(app.pid).items() if APP_NAME in title), None)):
            if app.poll() is not None or time.monotonic() > end:
                raise SystemExit(f"no window (exit code {app.poll()}), only {list(windows_of(app.pid).values())}")
            time.sleep(0.5)
        print(f"window: {windows_of(app.pid)[window]}")
        time.sleep(5)  # it paints, looks for a sound card and starts its timers
        ctypes.WinDLL("user32").PostMessageW(wintypes.HWND(window), WM_CLOSE, 0, 0)
        try:
            code = app.wait(CLOSED_AFTER_S)
        except subprocess.TimeoutExpired:
            raise SystemExit(f"it doesn't close; its windows: {list(windows_of(app.pid).values())}") from None
        if code:
            raise SystemExit(f"it ended with the code {code}")
    finally:
        app.kill()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as unpacked:
        program = unpack(Path(sys.argv[1]).resolve(strict=True), Path(unpacked))
        separate(program)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            open_window(program)
