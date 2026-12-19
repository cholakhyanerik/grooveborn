"""Saving/loading `.grooveborn` projects.

A project file is a zip archive:
    project.json        the Project as JSON (sample paths relative: samples/<file>)
    samples/<id>.<ext>  every audio file the project uses (self-contained projects)
"""

import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath

from grooveborn.core.model import AUDIO_EXTENSIONS, AudioClip, Project


def local_file_path(text: object) -> str | None:
    """`text` if it is an absolute path on a local drive, else None; decided from the text alone.

    Paths in project and DAWproject files are untrusted (`core.md`). A UNC or device path (`\\\\host\\a.wav`,
    `//host/a.wav`, `\\\\?\\UNC\\…`) makes Windows connect to that host as soon as anything looks at the file,
    even `os.path.isfile`, and a relative or `..` path points somewhere the file doesn't name. So nothing here
    touches the file system.
    """
    if not isinstance(text, str) or not text or "\0" in text or "://" in text:
        return None
    if text[:2].replace("\\", "/") == "//" or ".." in re.split(r"[\\/]", text):
        return None
    if os.name == "nt":
        win = PureWindowsPath(text)
        return text if re.fullmatch(r"[A-Za-z]:", win.drive) and win.root else None
    if text.startswith(("/net/", "/Network/")):  # automounted network shares on Linux and macOS
        return None
    return text if text.startswith("/") else None


def local_audio_path(text: object) -> str | None:
    """`local_file_path(text)`, and only for an audio file: a file named in a project gets embedded in it on the
    next save, so it must never be `/proc/self/environ` or a document the sharer wants back."""
    path = local_file_path(text)
    return path if path and Path(path).suffix.lower() in AUDIO_EXTENSIONS else None


def referenced_sample_ids(p: Project) -> set[str]:
    ids = {c.sample_id for t in p.tracks for c in t.clips if isinstance(c, AudioClip)}
    for t in p.all_tracks():
        if t.instrument:
            ids.update(v for k, v in t.instrument.data.items() if v and (k == "sample" or k.startswith("pad")))
    return {i for i in ids if i in p.samples}


def save_project(p: Project, path: str | os.PathLike) -> list[str]:
    """Write the project atomically. Returns names of samples whose files were missing."""
    path = Path(path)
    data = p.to_dict()
    used = referenced_sample_ids(p)
    missing: list[str] = []
    samples_out = []
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".grooveborn-", suffix=".tmp", dir=path.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for sid in sorted(used):
                s = p.samples[sid]
                src = Path(s.path)
                arc = f"samples/{s.id}{src.suffix.lower() or '.wav'}"
                try:
                    if src.suffix.lower() not in AUDIO_EXTENSIONS or not src.is_file():
                        raise FileNotFoundError(src)
                    # audio is already compressed or large; store it without deflate
                    z.write(src, arc, compress_type=zipfile.ZIP_STORED)
                except OSError:  # gone, unreadable, or not audio: saved without it, and the user is told
                    missing.append(s.name)
                samples_out.append({"id": s.id, "name": s.name, "path": arc})
            data["samples"] = samples_out
            z.writestr("project.json", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return missing


def load_project(path: str | os.PathLike, cache_root: str | os.PathLike) -> Project:
    """Load a project, extracting its samples into ``cache_root``."""
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        data = json.loads(z.read("project.json").decode("utf-8"))
        dest = Path(cache_root)  # a new folder for every load (the caller's), never shared
        dest.mkdir(parents=True, exist_ok=True)
        names = set(z.namelist())
        for s in data.get("samples", []):
            arc = s["path"]
            if arc in names:
                target = dest / Path(arc).name
                with z.open(arc) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
                s["path"] = str(target)
            else:  # every save stores its audio inside; a path outside comes from a crafted file: "missing"
                s["path"] = ""
    p = Project.from_dict(data)
    return p
