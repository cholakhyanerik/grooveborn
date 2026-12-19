"""Saving/loading `.grooveborn` projects.

A project file is a zip archive:
    project.json        the Project as JSON (sample paths relative: samples/<file>)
    samples/<id>.<ext>  every audio file the project uses (self-contained projects)
"""

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from grooveborn.core.model import AudioClip, Project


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
                if src.is_file():
                    # audio is already compressed or large; store it without deflate
                    z.write(src, arc, compress_type=zipfile.ZIP_STORED)
                else:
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
        digest = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:16]
        dest = Path(cache_root) / digest
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
        names = set(z.namelist())
        for s in data.get("samples", []):
            arc = s["path"]
            if arc in names:
                target = dest / Path(arc).name
                with z.open(arc) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
                s["path"] = str(target)
            # else: absolute path from an older/external save – keep as is
    p = Project.from_dict(data)
    return p
