"""Saving/loading `.grooveborn` projects.

A project file is a zip archive:
    project.json        the Project as JSON (sample paths relative: samples/<file>)
    samples/<id>.<ext>  every audio file the project uses (self-contained projects)
"""

import contextlib
import errno
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath

from grooveborn.core.model import AUDIO_EXTENSIONS, AudioClip, Project
from grooveborn.core.validate import MAX_SAMPLES, InvalidProject, read_project

# Limits for unpacking a project archive (.grooveborn, .dawproject), a file from anywhere (`core.md`). No single
# audio file is limited (RF64 WAV and long FLAC pass 4 GB): the total, the ratio and the free space bound what a
# crafted file can make Grooveborn write.
MAX_DOCUMENT = 1 << 30  # project.json read into memory (plug-in states make some large); project.xml: MAX_XML
DOCUMENT_FLOOR = 4 << 20  # song data smaller than this is never refused for its ratio
MAX_VALUES = 20_000_000  # values in project.json (a note is a few): bounds its memory whatever padding surrounds it
MAX_TOTAL = 64 << 30  # everything one load unpacks: about 50 hours of 32-bit stereo audio at 48 kHz
MAX_RATIO = 200  # unpacked / the archive's real size; a zip bomb's zeros reach about 1000, stored audio 1
RATIO_FLOOR = 64 << 20  # less than this can't hurt, whatever its ratio
DISK_RESERVE = 1 << 30  # free space kept on the cache's drive: as much as is unpacked, up to this
MAX_DEFLATED = 8 << 30  # deflated members together: padding can buy ratio, never this
MAX_MEMBERS = MAX_SAMPLES  # audio files one project may unpack
METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)  # all that Grooveborn and DAWproject writers use


class ArchiveTooLarge(ValueError):
    """A project archive Grooveborn refuses to unpack; nothing was written. `reason`, `size` and `limit`:
    "document": the song data (project.json / project.xml) is `size` bytes, more than `limit`;
    "total": everything to unpack is `size`, more than `limit`;
    "ratio": `size` would unpack from only `limit` bytes of archive, a zip bomb's signature;
    "disk": unpacking needs `size` free on `drive` (with the reserve), which has `limit`."""

    def __init__(self, reason: str, size: int, limit: int, drive: str = "") -> None:
        super().__init__(f"{reason}: {size} bytes, limit {limit}" + (f" on {drive}" if drive else ""))
        self.reason, self.size, self.limit, self.drive = reason, size, limit, drive


@contextlib.contextmanager
def file_content(where: str):
    """Reading a file's content: whatever is wrong with it raises InvalidProject, at `where` (`ZIP`, `project.json`…)
    if nothing closer is known. What isn't the content's fault passes: a disk error, too little memory."""
    try:
        yield
    except InvalidProject as exc:
        raise exc if exc.where else exc.inside(where) from None
    except (ArchiveTooLarge, MemoryError):
        raise
    except OSError as exc:
        if exc.errno == errno.EINVAL:  # an archive whose directory points before its beginning
            raise InvalidProject(where, str(exc)) from exc
        raise
    except Exception as exc:  # zipfile, zlib, json, the XML parser and conversions each raise their own
        raise InvalidProject(where, f"{type(exc).__name__}: {exc}") from exc


def _archive_size(z: zipfile.ZipFile) -> int:
    """The archive's real size on disk: a member's declared packed size is the file's word, never trusted."""
    return os.fstat(z.fp.fileno()).st_size if z.fp is not None else 0


def _check_method(info: zipfile.ZipInfo) -> None:
    if info.compress_type not in METHODS:  # bzip2, lzma and zstd pack a bomb 1000 times smaller
        raise InvalidProject("ZIP", f"compression method {info.compress_type} is not supported")


def read_document(z: zipfile.ZipFile, name: str, max_size: int | None = None) -> bytes:
    """The archive's project.json or project.xml, checked before any of it is read: at most `max_size`
    (MAX_DOCUMENT) and, above DOCUMENT_FLOOR, at most MAX_RATIO times the archive's real size. Grooveborn's own
    project.json packs up to 35:1 (duplicated patterns); its memory is bounded by `check_json_size()`."""
    info = z.getinfo(name)
    _check_method(info)
    limit = MAX_DOCUMENT if max_size is None else max_size
    if info.file_size > limit:
        raise ArchiveTooLarge("document", info.file_size, limit)
    archive = _archive_size(z)
    if info.file_size > DOCUMENT_FLOOR and info.file_size > MAX_RATIO * archive:
        raise ArchiveTooLarge("ratio", info.file_size, archive)
    with z.open(info) as f:
        return f.read(info.file_size)  # zipfile cuts a member at its declared size; read(n) never inflates more


def check_json_size(data: bytes) -> None:
    """At most MAX_VALUES values (commas and brackets count them from above): `[0.5,0.5,…]` takes 6 times its
    size in memory and `[{},{},…]` 25 times, so the byte limits alone don't bound what json.loads needs."""
    values = data.count(b",") + data.count(b"[") + data.count(b"{")
    if values > MAX_VALUES:
        raise InvalidProject("project.json", f"more than {MAX_VALUES} values")


def plan_unpack(z: zipfile.ZipFile, names: set[str], dest: Path) -> dict[str, zipfile.ZipInfo]:
    """The members `names` to unpack into `dest`, checked before a byte is written: how many, their methods,
    their total against MAX_TOTAL and against the archive's real size, and the free space on `dest`'s drive."""
    if len(names) > MAX_MEMBERS:
        raise InvalidProject("samples", f"{len(names)} audio files, at most {MAX_MEMBERS}")
    infos = {n: z.getinfo(n) for n in sorted(names)}
    for info in infos.values():
        _check_method(info)
    total = sum(i.file_size for i in infos.values())
    if total > MAX_TOTAL:
        raise ArchiveTooLarge("total", total, MAX_TOTAL)
    deflated = sum(i.file_size for i in infos.values() if i.compress_type == zipfile.ZIP_DEFLATED)
    if deflated > MAX_DEFLATED:  # Grooveborn stores audio as it is; only other DAWs' files deflate it
        raise ArchiveTooLarge("total", deflated, MAX_DEFLATED)
    archive = _archive_size(z)
    if total > RATIO_FLOOR and total > MAX_RATIO * archive:
        raise ArchiveTooLarge("ratio", total, archive)
    if total:  # a project without audio opens even on a full disk
        need, free = total + min(DISK_RESERVE, total), shutil.disk_usage(dest).free
        if need > free:
            raise ArchiveTooLarge("disk", need, free, dest.anchor or str(dest))
    return infos


def unpack_member(z: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path) -> None:
    """Copy one planned member to `target` in 1 MB pieces (zipfile stops at its declared size)."""
    with z.open(info) as src, open(target, "wb") as out:
        while chunk := src.read(1 << 20):
            out.write(chunk)


def unpacked_name(stem: str, member: str) -> str:
    """A name of ours for an unpacked member: `stem` plus the member's suffix in lower case if it is an audio
    one. Never the archive's own name: it could be `..`, a Windows device (`CON.wav`) or another sample's."""
    suffix = Path(member).suffix.lower()
    return stem + (suffix if suffix in AUDIO_EXTENSIONS else "")


def remove_unpacked(paths) -> None:
    """Remove what a failed load unpacked; a file that can't be removed now is left to `sweep_cache()`, and
    the load's own error is what the user sees."""
    for path in paths:
        with contextlib.suppress(OSError):
            Path(path).unlink(missing_ok=True)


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
            text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            z.writestr("project.json", text.encode("utf-8", "replace"))  # half an emoji in a name can't stop a save
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return missing


def load_project(path: str | os.PathLike, cache_root: str | os.PathLike) -> Project:
    """Load a project, unpacking its samples into ``cache_root`` (the caller's new folder, never shared).

    Raises InvalidProject if the content isn't a project this version can open and ArchiveTooLarge if it would unpack
    too much, both before anything is unpacked. Whatever fails later, what was unpacked is removed again."""
    dest = Path(cache_root)
    with file_content("ZIP"), zipfile.ZipFile(path) as z:
        with file_content("project.json"):
            raw = read_document(z, "project.json")
            check_json_size(raw)
            p = read_project(json.loads(raw.decode("utf-8")))
        dest.mkdir(parents=True, exist_ok=True)
        # Every version saved a sample's audio inside, as samples/<id><suffix>: a path that names no member comes from
        # a crafted file (or the audio was missing on save), and the sample is missing.
        plan = plan_unpack(z, {s.path for s in p.samples.values()} & set(z.namelist()), dest)
        targets: dict[str, Path] = {}  # each member once, however many samples name it
        try:
            for s in p.samples.values():
                if s.path not in plan:
                    s.path = ""
                    continue
                if s.path not in targets:
                    targets[s.path] = dest / unpacked_name(str(len(targets)), s.path)
                    unpack_member(z, plan[s.path], targets[s.path])
                s.path = str(targets[s.path])
        except BaseException:
            remove_unpacked(targets.values())
            raise
    return p
