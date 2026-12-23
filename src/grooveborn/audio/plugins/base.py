"""Common plug-in API shared by the CLAP and VST3 hosts."""

from collections import deque
from collections.abc import Iterable
from dataclasses import asdict, dataclass

import numpy as np


@dataclass(slots=True)
class PluginInfo:
    format: str  # "clap" | "vst3"
    path: str  # file/bundle that was loaded
    uid: str  # CLAP plugin id or VST3 class id (hex)
    name: str
    vendor: str = ""
    instrument: bool = False
    version: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> PluginInfo:
        return cls(d["format"], d["path"], d["uid"], d.get("name", "?"), d.get("vendor", ""),
                   bool(d.get("instrument", False)), d.get("version", ""))

    @property
    def key(self) -> str:
        return f"{self.format}:{self.path}:{self.uid}"


def find_scanned(scanned: Iterable[PluginInfo], wanted: PluginInfo) -> PluginInfo | None:
    """The scanned plug-in a device stands for: same format and uid, the same file when it is there.

    A project file only says which plug-in it uses. The binary that gets loaded is always one the user's own
    scan found, so a path written in a (possibly hostile) project file is never loaded (`audio.md`).
    """
    same = [i for i in scanned if wanted.uid and i.format == wanted.format and i.uid == wanted.uid]
    return next((i for i in same if i.path == wanted.path), same[0] if same else None)


@dataclass(slots=True)
class ParamInfo:
    id: int
    name: str
    lo: float
    hi: float
    default: float
    steps: int = 0  # 0 = continuous
    automatable: bool = True
    hidden: bool = False


@dataclass(slots=True)
class Transport:
    playing: bool = False
    beat: float = 0.0
    seconds: float = 0.0
    bpm: float = 120.0
    numerator: int = 4
    denominator: int = 4
    loop: bool = False
    loop_start: float = 0.0
    loop_end: float = 0.0
    bar_start: float = 0.0
    sample_pos: int = 0


class PluginError(RuntimeError):
    pass


class PluginInstance:
    """A loaded, activated plug-in. Subclasses implement one plug-in format.

    Threading: construction, params(), param_text(), state and editor calls run on
    the UI thread; process() and reset() run on the audio (or offline render) thread.
    """

    info: PluginInfo

    def __init__(self) -> None:
        self.out_params: deque = deque()  # (param id, value) edited inside the plug-in's own GUI
        self.latency = 0
        self.needs_main_callback = False
        self.editor_resize = None  # callable(w, h) set by the editor window
        self.editor_open = False

    # audio thread
    def process(self, inp: np.ndarray | None, n: int, notes: list, params: list, transport: Transport) -> np.ndarray:
        raise NotImplementedError

    def reset(self) -> None:
        """Clear the buffers and tails between two renders."""

    # UI thread
    def params(self) -> list[ParamInfo]:
        return []

    def get_param(self, pid: int) -> float:
        return 0.0

    def param_text(self, pid: int, value: float) -> str:
        return f"{value:.3f}"

    def set_param_ui(self, pid: int, value: float) -> None:
        """Mirror a host-side change into the plug-in's controller/GUI (UI thread)."""

    def get_state(self) -> bytes:
        return b""

    def set_state(self, data: bytes) -> None:
        pass

    def has_editor(self) -> bool:
        return False

    def open_editor(self, handle: int, api: str) -> tuple[int, int] | None:
        return None

    def editor_set_size(self, w: int, h: int) -> None:
        pass

    def close_editor(self) -> None:
        pass

    def idle(self) -> None:
        """Main-thread housekeeping (CLAP request_callback, param flush)."""

    def destroy(self) -> None:
        pass


def mac_bundle_binary(bundle) -> str:
    """Executable inside a macOS bundle (Info.plist CFBundleExecutable, else the bundle name)."""
    import plistlib
    from pathlib import Path

    b = Path(bundle)
    name = b.stem
    try:
        with open(b / "Contents" / "Info.plist", "rb") as f:
            name = plistlib.load(f).get("CFBundleExecutable", name)
    except (OSError, ValueError):
        pass
    return str(b / "Contents" / "MacOS" / name)


def window_api() -> str:
    import sys

    if sys.platform == "win32":
        return "win32"
    if sys.platform == "darwin":
        return "cocoa"
    return "x11"
