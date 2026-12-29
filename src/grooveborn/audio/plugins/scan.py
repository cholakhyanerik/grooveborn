"""Finding and describing installed CLAP and VST3 plug-ins.

Each plug-in file is described in a separate process (``grooveborn --scan-plugin``)
so a crashing plug-in cannot take the app down. Results are cached by path and
modification time in ``plugins.json`` inside the app data folder.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from grooveborn.audio.plugins.base import PluginInfo, find_scanned

EXTENSIONS = {".clap": "clap", ".vst3": "vst3"}
SCAN_TIMEOUT = 30.0


def default_folders() -> dict[str, list[Path]]:
    home = Path.home()
    if sys.platform == "win32":
        common = Path(os.environ.get("COMMONPROGRAMFILES", r"C:\Program Files\Common Files"))
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "Programs" / "Common"
        out = {"vst3": [common / "VST3", local / "VST3"], "clap": [common / "CLAP", local / "CLAP"]}
    elif sys.platform == "darwin":
        out = {fmt: [Path("/Library/Audio/Plug-Ins") / fmt.upper(), home / "Library/Audio/Plug-Ins" / fmt.upper()]
               for fmt in ("vst3", "clap")}
    else:
        out = {"vst3": [home / ".vst3", Path("/usr/lib/vst3"), Path("/usr/local/lib/vst3")],
               "clap": [home / ".clap", Path("/usr/lib/clap"), Path("/usr/local/lib/clap")]}
    for var, fmt in (("CLAP_PATH", "clap"), ("VST3_PATH", "vst3")):
        for part in filter(None, os.environ.get(var, "").split(os.pathsep)):
            out[fmt].append(Path(part))
    return out


def find_plugin_files(extra_folders: list[str] = ()) -> list[tuple[str, str]]:
    """[(format, path)] of plug-in files/bundles in the default and user folders."""
    roots = [(fmt, p) for fmt, paths in default_folders().items() for p in paths]
    roots += [(None, Path(p)) for p in extra_folders]
    seen, out = set(), []
    for _fmt, root in roots:
        if not root.is_dir():
            continue
        stack = [root]
        while stack:
            d = stack.pop()
            try:
                entries = list(os.scandir(d))
            except OSError:
                continue
            for e in entries:
                ext = Path(e.name).suffix.lower()
                if ext in EXTENSIONS:  # a file, or a bundle folder (macOS, VST3 bundles)
                    key = os.path.normcase(os.path.abspath(e.path))
                    if key not in seen:
                        seen.add(key)
                        out.append((EXTENSIONS[ext], e.path))
                elif e.is_dir(follow_symlinks=False):
                    stack.append(Path(e.path))
    return sorted(out, key=lambda x: x[1].lower())


def describe(fmt: str, path: str) -> list[PluginInfo]:
    """Load a plug-in file in this process and list its plug-ins."""
    if fmt == "clap":
        from grooveborn.audio.plugins import clap

        return clap.describe(path)
    from grooveborn.audio.plugins import vst3

    return vst3.describe(path)


def scan_command(fmt: str, path: str) -> list[str]:
    """-P: from source, Python would first look for its modules in the current folder, which may hold anything."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--scan-plugin", fmt, path]
    return [sys.executable, "-P", "-m", "grooveborn", "--scan-plugin", fmt, path]


def scan_main(argv: list[str]) -> int:
    """Entry for ``grooveborn --scan-plugin <format> <path>``: print JSON, exit."""
    fmt, path = argv[0], argv[1]
    try:
        infos = describe(fmt, path)
        print(json.dumps({"plugins": [i.to_dict() for i in infos]}), flush=True)
        return 0
    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), flush=True)
        return 1


def _mtime(path: str) -> float:
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0.0


class PluginRegistry:
    """Known plug-ins with a per-file cache. Scanning can run in a worker thread."""

    def __init__(self, cache_file: Path | None = None) -> None:
        self.cache_file = cache_file
        self.entries: dict[str, dict] = {}  # path -> {"mtime", "format", "plugins", "error"}
        self.folders: list[str] = []
        self._load()

    def _load(self) -> None:
        if self.cache_file and self.cache_file.exists():
            try:
                data = json.loads(self.cache_file.read_text(encoding="utf-8"))
                self.entries = data.get("entries", {})
                self.folders = list(data.get("folders", []))
            except (OSError, ValueError):
                self.entries = {}

    def save(self) -> None:
        if not self.cache_file:
            return
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(json.dumps({"entries": self.entries, "folders": self.folders}, indent=1),
                                       encoding="utf-8")
        except OSError:
            pass

    def plugins(self) -> list[PluginInfo]:
        out = []
        for e in list(self.entries.values()):  # a copy: a scan in a worker thread may change the dict meanwhile
            for d in e.get("plugins", []) if isinstance(e, dict) else []:
                try:
                    out.append(PluginInfo.from_dict(d))
                except (AttributeError, KeyError, TypeError):
                    continue  # a damaged plugins.json entry: rescanning replaces it
        return sorted(out, key=lambda i: (i.name.lower(), i.format))

    def find(self, wanted: PluginInfo) -> PluginInfo | None:
        """The scanned plug-in for a project's device (`host.find_scanned`): the engine's plug-in lookup."""
        return find_scanned(self.plugins(), wanted)

    def failed(self) -> list[tuple[str, str]]:
        return [(p, e["error"]) for p, e in self.entries.items() if e.get("error")]

    def scan(self, progress=None, in_process: bool = False, force: bool = False) -> int:
        """Scan new/changed files. Returns the number of plug-ins found."""
        files = find_plugin_files(self.folders)
        present = {p for _f, p in files}
        for p in [p for p in self.entries if p not in present]:
            del self.entries[p]
        for i, (fmt, path) in enumerate(files):
            mt = _mtime(path)
            old = self.entries.get(path)
            if old and not force and old.get("mtime") == mt:
                continue
            if progress is not None and not progress(i, len(files), path):
                break
            self.entries[path] = self._scan_one(fmt, path, mt, in_process)
        self.save()
        return len(self.plugins())

    def _scan_one(self, fmt: str, path: str, mt: float, in_process: bool) -> dict:
        entry = {"mtime": mt, "format": fmt, "plugins": [], "error": ""}
        if in_process:
            try:
                entry["plugins"] = [i.to_dict() for i in describe(fmt, path)]
            except Exception as exc:
                entry["error"] = f"{type(exc).__name__}: {exc}"
            return entry
        try:
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            r = subprocess.run(scan_command(fmt, path), capture_output=True, text=True, timeout=SCAN_TIMEOUT,
                               creationflags=flags)
            line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("{")), "")
            data = json.loads(line) if line else {"error": f"scanner exited with code {r.returncode}"}
            # the file is the one scanned here, whatever the child reports: find_scanned() loads exactly that
            entry["plugins"] = [dict(d, path=path) for d in data.get("plugins", []) if isinstance(d, dict)]
            entry["error"] = str(data.get("error", ""))
        except subprocess.TimeoutExpired:
            entry["error"] = "timeout"
        except (OSError, ValueError) as exc:
            entry["error"] = str(exc)
        return entry
