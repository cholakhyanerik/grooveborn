import json
import os
import zipfile

import pytest

from grooveborn.core import project_io
from grooveborn.core.dawproject import export_dawproject, import_dawproject
from grooveborn.core.document import Document, quantize_notes
from grooveborn.core.midifile import project_to_midi, read_midi
from grooveborn.core.model import AUDIO, INSTRUMENT, MidiClip, Note, Pattern, Project, safe_color, safe_file_stem
from grooveborn.core.presets import build_demo
from grooveborn.core.project_io import ArchiveTooLarge, load_project, local_audio_path, local_file_path, save_project
from grooveborn.core.timeline import clip_notes, format_position


def test_clip_notes_loops_pattern():
    pat = Pattern("p", "P", 1.0, [Note(60, 0.0, 0.5), Note(62, 0.5, 0.5)])
    clip = MidiClip("c", "p", 4.0, 2.5, 0.0)
    notes = clip_notes(clip, pat)
    assert [round(n[0], 3) for n in notes] == [4.0, 4.5, 5.0, 5.5, 6.0]
    assert notes[-1][1] == 0.5


def test_clip_notes_offset_and_truncation():
    pat = Pattern("p", "P", 4.0, [Note(60, 0.0, 4.0), Note(64, 2.0, 1.0)])
    clip = MidiClip("c", "p", 0.0, 2.5, 1.5)  # starts at pattern beat 1.5
    notes = clip_notes(clip, pat)
    assert notes == [(0.5, 1.0, 64, 0.8)]


def test_undo_redo_roundtrip():
    doc = Document()
    t = doc.add_track(INSTRUMENT, "synth")
    c = doc.add_midi_clip(t.id, 0, 4, [Note(60, 0, 1)])
    assert doc.can_undo()
    doc.undo()
    assert not doc.project.track(t.id).clips
    doc.redo()
    assert doc.project.track(t.id).clips[0].id == c.id
    doc.undo(); doc.undo()
    assert doc.project.tracks == []


def test_noop_edit_not_recorded():
    doc = Document()
    with doc.edit("nothing"):
        pass
    assert not doc.can_undo()


def test_duplicate_links_and_make_unique():
    doc = Document()
    t = doc.add_track(INSTRUMENT, "drums")
    c = doc.add_midi_clip(t.id, 0, 4, [Note(36, 0, 0.25)])
    [d] = doc.duplicate_clips([c.id])
    dup = doc.project.find_clip(d)[1]
    assert dup.start == 4 and dup.pattern_id == c.pattern_id
    doc.make_unique(d)
    assert doc.project.find_clip(d)[1].pattern_id != c.pattern_id


def test_split_clip():
    doc = Document()
    t = doc.add_track(INSTRUMENT, "synth")
    c = doc.add_midi_clip(t.id, 0, 8)
    rid = doc.split_clip(c.id, 3)
    left, right = doc.project.find_clip(c.id)[1], doc.project.find_clip(rid)[1]
    assert (left.length, right.start, right.length, right.offset) == (3, 3, 5, 3)


def test_quantize():
    notes = [Note(60, 0.13, 0.2), Note(60, 0.49, 0.3)]
    quantize_notes(notes, 0.25, ends=True)
    assert [n.start for n in notes] == [0.25, 0.5]
    assert [n.length for n in notes] == [0.25, 0.25]


def test_save_load(tmp_path):
    doc = Document()
    build_demo(doc)
    wav = tmp_path / "a.wav"
    import numpy as np
    import soundfile as sf
    sf.write(wav, np.zeros((4800, 2), np.float32), 48000)
    s = doc.add_sample(str(wav), "a")
    vt = next(t for t in doc.project.tracks if t.kind == AUDIO)
    doc.add_audio_clip(vt.id, s, 2, 0.1)
    path = tmp_path / "song.grooveborn"
    assert save_project(doc.project, path) == []
    p2 = load_project(path, tmp_path / "cache")
    assert p2.to_dict()["tracks"] == doc.project.to_dict()["tracks"]
    assert len(p2.samples) == 1 and next(iter(p2.samples.values())).path.startswith(str(tmp_path / "cache"))



# ---- hostile paths in project files (rule 9) ---------------------------------------------------------------
NETWORK_OR_ODD_PATHS = [
    "", "\\\\attacker.example\\share\\a.wav", "//attacker.example/share/a.wav", "\\/attacker.example/a.wav",
    "\\\\?\\UNC\\attacker.example\\a.wav", "\\\\.\\pipe\\x", "\\\\?\\C:\\a.wav", "file://attacker.example/a.wav",
    "smb://attacker.example/a.wav", "a.wav", "samples/../../a.wav", "C:\\music\\..\\..\\a.wav", "C:a.wav",
    "/music/../etc/a.wav", "C:\\x\0.wav", None, 7, "\\??\\C:\\a.wav", "\\\\.\\C:\\a.wav", "//?/C:/a.wav",
    "/net/attacker.example/share/a.wav", "/Network/attacker.example/a.wav",
]


@pytest.mark.parametrize("text", NETWORK_OR_ODD_PATHS)
def test_local_file_path_refuses_network_relative_and_odd_paths(text):
    assert local_file_path(text) is None


def test_local_file_path_keeps_a_local_absolute_path(tmp_path):
    path = str(tmp_path / "a.wav")
    assert local_file_path(path) == path == local_audio_path(path)
    assert local_audio_path(str(tmp_path / "notes.txt")) is None  # only audio may be embedded on the next save
    assert local_audio_path(str(tmp_path / "environ")) is None


@pytest.mark.parametrize("value", ["red", "#ff7a59; background-image: url(//attacker.example/x.png)", "#fff",
                                   "#ff7a5", None, 3, "#ff7a59 "])
def test_safe_color_refuses_anything_but_rrggbb(value):
    assert safe_color(value, "#123456") == "#123456"
    assert safe_color("#Ab12eF", "#123456") == "#Ab12eF"


@pytest.mark.parametrize(("name", "stem"), [
    ("\\\\attacker.example\\share\\mix", "attacker.examplesharemix"),
    ("C:\\Windows\\x", "CWindowsx"), ("../../x", "x"), ("Song (v2)", "Song (v2)"), ("Երգ", "Երգ"),
    ("", "Untitled"), ("...", "Untitled"), (None, "Untitled"), ("a\nb", "ab"),
])
def test_safe_file_stem_is_only_a_file_name(name, stem):
    assert safe_file_stem(name) == stem


def test_a_hostile_project_cant_pick_its_color_or_save_path(tmp_path):
    data = Document().project.to_dict()
    data["name"] = "\\\\attacker.example\\share\\mix"
    data["tracks"] = [{"id": "t", "name": "x", "kind": AUDIO, "color": "#fff; background-image: url(//h/x.png)"}]
    p = Project.from_dict(data)
    assert p.name == "attacker.examplesharemix" and p.tracks[0].color.startswith("#")
    assert len(p.tracks[0].color) == 7


def test_save_embeds_only_audio(tmp_path):
    """A crafted project names a document: the next save must not copy it into the file it sends back."""
    import numpy as np
    import soundfile as sf

    doc = Document()
    wav, secret = tmp_path / "a.wav", tmp_path / "secret.txt"
    sf.write(wav, np.zeros((480, 2), np.float32), 48000)
    secret.write_text("password", encoding="utf-8")
    t = doc.add_track(AUDIO, name="Vox")
    for path in (wav, secret):
        doc.add_audio_clip(t.id, doc.add_sample(str(path), path.stem), 0, 0.01)
    out = tmp_path / "song.grooveborn"
    assert save_project(doc.project, out) == ["secret"]
    with zipfile.ZipFile(out) as z:
        assert not [n for n in z.namelist() if n.endswith(".txt")]


def _zip(path, members: dict[str, str | bytes]) -> None:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)


def test_load_project_drops_network_and_relative_sample_paths(tmp_path):
    """A shared project can't make the app reach another computer or any file outside it: every save stores
    its audio inside, so a path outside can only come from a crafted file."""
    local = str(tmp_path / "old.wav")
    data = Document().project.to_dict()
    data["samples"] = [
        {"id": "a", "name": "net", "path": "\\\\attacker.example\\share\\a.wav"},
        {"id": "b", "name": "rel", "path": "../../secret.wav"},
        {"id": "c", "name": "local", "path": local},
    ]
    path = tmp_path / "hostile.grooveborn"
    _zip(path, {"project.json": json.dumps(data)})
    p = load_project(path, tmp_path / "cache")
    assert {s.id: s.path for s in p.samples.values()} == {"a": "", "b": "", "c": ""}


def _crafted_project(path, samples: list[dict], members: dict[str, bytes], compression=zipfile.ZIP_STORED,
                     **extra) -> None:
    data = Document().project.to_dict()
    data["samples"] = samples
    data.update(extra)
    with zipfile.ZipFile(path, "w", compression) as z:
        z.writestr("project.json", json.dumps(data))
        for name, blob in members.items():
            z.writestr(name, blob)


def _free_space(monkeypatch, free: int) -> None:
    real = project_io.shutil.disk_usage
    monkeypatch.setattr(project_io.shutil, "disk_usage", lambda p: real(p)._replace(free=free))


def test_load_project_refuses_a_zip_bomb_before_unpacking(tmp_path):
    """With the real limits: 80 MB of zeros packs to about 80 KB, a ratio no audio file has."""
    path = tmp_path / "bomb.grooveborn"
    data = Document().project.to_dict()
    data["samples"] = [{"id": "a", "name": "bomb", "path": "samples/a.wav"}]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", json.dumps(data))
        with z.open("samples/a.wav", "w") as f:
            for _ in range(80):
                f.write(bytes(1 << 20))
    cache = tmp_path / "cache"
    with pytest.raises(ArchiveTooLarge) as e:
        load_project(path, cache)
    assert e.value.reason == "ratio" and e.value.size == 80 << 20 and e.value.limit < 1 << 20
    assert not any(cache.iterdir())


@pytest.mark.parametrize(("limit", "value", "reason"), [("MAX_TOTAL", 3000, "total"), ("MAX_DOCUMENT", 100, "document")])
def test_load_project_checks_sizes_before_unpacking(tmp_path, monkeypatch, limit, value, reason):
    monkeypatch.setattr(project_io, limit, value)
    path = tmp_path / "big.grooveborn"
    samples = [{"id": i, "name": i, "path": f"samples/{i}.wav"} for i in ("a", "b")]
    _crafted_project(path, samples, {s["path"]: os.urandom(2000) for s in samples})
    cache = tmp_path / "cache"
    with pytest.raises(ArchiveTooLarge) as e:
        load_project(path, cache)
    assert e.value.reason == reason and e.value.limit == value
    assert not cache.exists() or not any(cache.iterdir())


def test_load_project_checks_the_ratio_against_the_archive_size(tmp_path, monkeypatch):
    """Each member is small, together they are a bomb: the total is weighed against the file's real size."""
    monkeypatch.setattr(project_io, "RATIO_FLOOR", 10_000)
    path = tmp_path / "many.grooveborn"
    samples = [{"id": str(i), "name": str(i), "path": f"samples/{i}.wav"} for i in range(5)]
    _crafted_project(path, samples, {s["path"]: bytes(200_000) for s in samples}, zipfile.ZIP_DEFLATED)
    with pytest.raises(ArchiveTooLarge) as e:
        load_project(path, tmp_path / "cache")
    assert (e.value.reason, e.value.size, e.value.limit) == ("ratio", 1_000_000, path.stat().st_size)


def test_plan_unpack_never_trusts_declared_packed_sizes(tmp_path, monkeypatch):
    """A crafted central directory can claim any packed size: a 1.3 KB file unpacked 180 MB that way."""
    monkeypatch.setattr(project_io, "RATIO_FLOOR", 10_000)
    path = tmp_path / "lying.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(3):
            z.writestr(f"a{i}.wav", bytes(100_000))
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            info.compress_size = 1 << 30
        with pytest.raises(ArchiveTooLarge) as e:
            project_io.plan_unpack(z, set(z.namelist()), tmp_path)
    assert e.value.reason == "ratio" and e.value.limit == path.stat().st_size


@pytest.mark.parametrize("member", ["project.json", "samples/a.wav"])
def test_load_project_accepts_only_stored_and_deflated_members(tmp_path, member):
    """bzip2, lzma and zstd pack a bomb a thousand times smaller; no Grooveborn or DAWproject writer uses them."""
    data = Document().project.to_dict()
    data["samples"] = [{"id": "a", "name": "a", "path": "samples/a.wav"}]
    blobs = {"project.json": json.dumps(data).encode(), "samples/a.wav": os.urandom(100)}
    path = tmp_path / "bz.grooveborn"
    with zipfile.ZipFile(path, "w") as z:
        for name, blob in blobs.items():
            z.writestr(name, blob, zipfile.ZIP_BZIP2 if name == member else zipfile.ZIP_STORED)
    cache = tmp_path / "cache"
    with pytest.raises(zipfile.BadZipFile, match="compression method"):
        load_project(path, cache)
    assert not cache.exists() or not any(cache.iterdir())


def test_load_project_refuses_song_data_packed_like_a_bomb(tmp_path, monkeypatch):
    """project.json packs 3-6:1; a few KB that inflate to megabytes of tiny objects cost 25 times that in memory."""
    monkeypatch.setattr(project_io, "DOCUMENT_FLOOR", 100_000)
    path = tmp_path / "doc.grooveborn"
    _crafted_project(path, [], {}, zipfile.ZIP_DEFLATED, pad=[{}] * 1_000_000)
    with pytest.raises(ArchiveTooLarge) as e:
        load_project(path, tmp_path / "cache")
    assert e.value.reason == "ratio" and e.value.limit == path.stat().st_size


def test_load_project_bounds_the_values_in_project_json(tmp_path, monkeypatch):
    """Padding the archive buys ratio, never this: `[0.5,…]` and `[{},…]` take 6 and 25 times their size."""
    monkeypatch.setattr(project_io, "MAX_VALUES", 1000)
    path = tmp_path / "many.grooveborn"
    _crafted_project(path, [], {}, pad=[0.5] * 2000)
    with pytest.raises(ValueError, match="values"):
        load_project(path, tmp_path / "cache")


def test_plan_unpack_bounds_deflated_members_whatever_pads_the_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(project_io, "MAX_DEFLATED", 1000)
    path = tmp_path / "padded.grooveborn"
    samples = [{"id": "a", "name": "a", "path": "samples/a.wav"}]
    _crafted_project(path, samples, {"samples/a.wav": os.urandom(2000)}, zipfile.ZIP_DEFLATED)
    with pytest.raises(ArchiveTooLarge) as e:
        load_project(path, tmp_path / "cache")
    assert (e.value.reason, e.value.size, e.value.limit) == ("total", 2000, 1000)


def test_load_project_limits_how_many_files_it_unpacks(tmp_path, monkeypatch):
    monkeypatch.setattr(project_io, "MAX_MEMBERS", 1)
    samples = [{"id": i, "name": i, "path": f"samples/{i}.wav"} for i in ("a", "b")]
    path = tmp_path / "two.grooveborn"
    _crafted_project(path, samples, {s["path"]: b"" for s in samples})
    with pytest.raises(ValueError, match="at most 1"):
        load_project(path, tmp_path / "cache")


@pytest.mark.parametrize("xml", [
    b'<?xml version="1.0"?><!DOCTYPE p [<!ENTITY a "<x/><x/><x/>">]><Project>&a;</Project>',
    b"<Project>" + b"<x/>" * 20 + b"</Project>",
])
def test_dawproject_import_refuses_xml_that_explodes_in_memory(tmp_path, monkeypatch, xml):
    """Entities multiply a small file in memory and DAWproject never uses a DTD; elements are counted first."""
    from grooveborn.core import dawproject

    monkeypatch.setattr(dawproject, "MAX_ELEMENTS", 10)
    path = tmp_path / "x.dawproject"
    _zip(path, {"project.xml": xml})
    with pytest.raises(ValueError, match="DTD|elements"):
        import_dawproject(str(path), str(tmp_path / "ex"))


def test_load_project_keeps_free_disk_space(tmp_path, monkeypatch):
    """It needs the audio's size free, plus as much again up to DISK_RESERVE, on the cache's own drive."""
    _free_space(monkeypatch, 3999)
    path = tmp_path / "big.grooveborn"
    _crafted_project(path, [{"id": "a", "name": "a", "path": "samples/a.wav"}], {"samples/a.wav": os.urandom(2000)})
    cache = tmp_path / "cache"
    with pytest.raises(ArchiveTooLarge) as e:
        load_project(path, cache)
    assert (e.value.reason, e.value.size, e.value.limit, e.value.drive) == ("disk", 4000, 3999, cache.anchor)


def test_load_project_opens_small_projects_on_a_nearly_full_disk(tmp_path, monkeypatch):
    """With less than DISK_RESERVE free every project was refused, even one without audio (crash recovery too)."""
    _free_space(monkeypatch, 4000)
    small = tmp_path / "small.grooveborn"
    _crafted_project(small, [{"id": "a", "name": "a", "path": "samples/a.wav"}], {"samples/a.wav": os.urandom(2000)})
    assert load_project(small, tmp_path / "c1").samples["a"].path
    _free_space(monkeypatch, 0)
    midi_only = tmp_path / "midi.grooveborn"
    _crafted_project(midi_only, [], {})
    assert load_project(midi_only, tmp_path / "c2").samples == {}


def test_load_project_unpacks_each_member_once_under_its_own_names(tmp_path):
    """Two samples on one member get one file; the archive's names (a Windows device name, "..") never reach
    the disk; a member without an audio suffix (old versions saved any file the user imported) loads without one."""
    audio = os.urandom(3000)
    samples = [{"id": "a", "name": "a", "path": "samples/x.wav"}, {"id": "b", "name": "b", "path": "samples/x.wav"},
               {"id": "c", "name": "c", "path": "samples/CON.wav"}, {"id": "d", "name": "d", "path": "../evil.WAV"},
               {"id": "e", "name": "e", "path": "samples/old.caf"}, {"id": "f", "name": "f", "path": "samples/gone.wav"}]
    path = tmp_path / "names.grooveborn"
    _crafted_project(path, samples, {"samples/x.wav": audio, "samples/CON.wav": audio, "../evil.WAV": audio,
                                     "samples/old.caf": audio})
    cache = tmp_path / "cache"
    p = load_project(path, cache)
    paths = {s.id: s.path for s in p.samples.values()}
    assert paths["a"] == paths["b"] == str(cache / "0.wav")
    assert [paths[k] for k in "cdef"] == [str(cache / "1.wav"), str(cache / "2.wav"), str(cache / "3"), ""]
    assert sorted(f.name for f in cache.iterdir()) == ["0.wav", "1.wav", "2.wav", "3"]
    assert (cache / "0.wav").read_bytes() == audio


def test_load_project_removes_what_it_unpacked_when_it_fails(tmp_path, monkeypatch):
    real, calls = project_io.unpack_member, []

    def failing(z, info, target):
        calls.append(target)
        if len(calls) == 2:
            raise OSError("disk error")
        real(z, info, target)

    monkeypatch.setattr(project_io, "unpack_member", failing)
    samples = [{"id": i, "name": i, "path": f"samples/{i}.wav"} for i in ("a", "b")]
    path = tmp_path / "two.grooveborn"
    _crafted_project(path, samples, {s["path"]: os.urandom(100) for s in samples})
    cache = tmp_path / "cache"
    with pytest.raises(OSError, match="disk error"):
        load_project(path, cache)
    assert not any(cache.iterdir())


def test_load_project_removes_a_half_written_file(tmp_path):
    """A damaged member is written out before its checksum fails; it must not stay behind."""
    path = tmp_path / "bad.grooveborn"
    _crafted_project(path, [{"id": "a", "name": "a", "path": "samples/a.wav"}], {"samples/a.wav": b"A" * 5000})
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("samples/a.wav")
    raw = bytearray(path.read_bytes())
    raw[info.header_offset + 30 + len(info.filename) + len(info.extra) + 100] ^= 0xFF
    path.write_bytes(raw)
    cache = tmp_path / "cache"
    with pytest.raises(zipfile.BadZipFile):
        load_project(path, cache)
    assert not any(cache.iterdir())


def test_load_project_removes_its_audio_when_the_project_data_is_broken(tmp_path):
    path = tmp_path / "broken.grooveborn"
    _crafted_project(path, [{"id": "a", "name": "a", "path": "samples/a.wav"}], {"samples/a.wav": os.urandom(100)},
                     tracks=[{"broken": True}])
    cache = tmp_path / "cache"
    with pytest.raises((KeyError, TypeError, ValueError)):  # GB-7 gives this a translated message
        load_project(path, cache)
    assert not any(cache.iterdir())


def _dawproject(tmp_path, clips: int, samples: int = 1):
    import numpy as np
    import soundfile as sf

    doc = Document()
    t = doc.add_track(AUDIO, name="Vox")
    for i in range(samples):
        wav = tmp_path / f"{i}.wav"
        sf.write(wav, np.full((4800, 2), i / 10, np.float32), 48000)
        s = doc.add_sample(str(wav), str(i))
        for j in range(clips):
            doc.add_audio_clip(t.id, s, i * clips + j, 0.1)
    path = tmp_path / "shared.dawproject"
    export_dawproject(doc.project, str(path), {})
    return path


def test_dawproject_import_unpacks_shared_audio_once(tmp_path):
    """Every clip used to write its own copy of the member, read whole into memory, and get its own sample."""
    ex = tmp_path / "ex"
    p = import_dawproject(str(_dawproject(tmp_path, 3)), str(ex))
    assert len(list(ex.iterdir())) == 1
    assert len(p.samples) == 1 and len(p.tracks[0].clips) == 3


def test_dawproject_import_checks_sizes_before_unpacking(tmp_path, monkeypatch):
    path = _dawproject(tmp_path, 2)
    monkeypatch.setattr(project_io, "MAX_TOTAL", 100)
    ex = tmp_path / "ex"
    with pytest.raises(ArchiveTooLarge) as e:
        import_dawproject(str(path), str(ex))
    assert e.value.reason == "total"
    assert not any(ex.iterdir())
    from grooveborn.core import dawproject

    monkeypatch.setattr(dawproject, "MAX_XML", 10)
    with pytest.raises(ArchiveTooLarge, match="document"):
        import_dawproject(str(path), str(ex))


def test_dawproject_import_counts_only_the_audio_it_uses(tmp_path, monkeypatch):
    """A video in the archive (never imported) no longer counts against the limits."""
    path = _dawproject(tmp_path, 1)
    with zipfile.ZipFile(path) as z:
        members = {n: z.read(n) for n in z.namelist()}
    audio = sum(len(v) for n, v in members.items() if n.startswith("audio/"))
    members["project.xml"] = members["project.xml"].replace(
        b"</Project>", b'<Video><File path="video/clip.mp4"/></Video></Project>')
    members["video/clip.mp4"] = os.urandom(5000)
    _zip(path, members)
    monkeypatch.setattr(project_io, "MAX_TOTAL", audio + 100)
    p = import_dawproject(str(path), str(tmp_path / "ex"))
    assert len(p.samples) == 1


def test_dawproject_import_removes_what_it_unpacked_when_it_fails(tmp_path, monkeypatch):
    from grooveborn.core import dawproject

    real, calls = dawproject.unpack_member, []

    def failing(z, info, target):
        calls.append(target)
        if len(calls) == 2:
            raise OSError("disk error")
        real(z, info, target)

    monkeypatch.setattr(dawproject, "unpack_member", failing)
    ex = tmp_path / "ex"
    with pytest.raises(OSError, match="disk error"):
        import_dawproject(str(_dawproject(tmp_path, 1, samples=2)), str(ex))
    assert not any(ex.iterdir())


def test_dawproject_import_never_touches_a_network_path(tmp_path, monkeypatch):
    import numpy as np
    import soundfile as sf

    doc = Document()
    wav = tmp_path / "a.wav"
    sf.write(wav, np.zeros((4800, 2), np.float32), 48000)
    s = doc.add_sample(str(wav), "a")
    t = doc.add_track(AUDIO, name="Vox")
    doc.add_audio_clip(t.id, s, 0, 0.1)
    path = tmp_path / "x.dawproject"
    export_dawproject(doc.project, str(path), {})
    with zipfile.ZipFile(path) as z:
        members = {n: z.read(n) for n in z.namelist() if not n.startswith("audio/")}  # the file is "elsewhere"
    unc = "\\\\attacker.example\\share\\a.wav"
    members = {n: d.replace(f'path="audio/{s.id}.wav"'.encode(), f'path="{unc}"'.encode()) for n, d in members.items()}
    assert any(unc.encode() in d for d in members.values())
    hostile = tmp_path / "hostile.dawproject"
    _zip(hostile, members)
    seen: list[str] = []
    real_isfile = os.path.isfile
    monkeypatch.setattr(os.path, "isfile", lambda p: seen.append(str(p)) or real_isfile(p))
    p = import_dawproject(str(hostile), str(tmp_path / "ex"))
    assert not [x for x in seen if "attacker" in x]
    assert not [x for x in p.samples.values() if "attacker" in x.path]

def test_midi_roundtrip(tmp_path):
    doc = Document()
    build_demo(doc)
    path = tmp_path / "x.mid"
    n = project_to_midi(doc.project, str(path))
    data = read_midi(str(path))
    assert n == 4 and abs(data.bpm - 122) < 0.01
    total = sum(len(t.notes) for t in data.tracks)
    assert total > 100


def test_dawproject_roundtrip(tmp_path):
    doc = Document()
    build_demo(doc)
    path = tmp_path / "x.dawproject"
    export_dawproject(doc.project, str(path), {})
    p = import_dawproject(str(path), str(tmp_path / "ex"))
    assert p.bpm == 122
    names = [t.name for t in p.tracks]
    assert names[:4] == ["Drums", "Bass", "Pad", "Lead"]
    assert sum(len(pt.notes) for pt in p.patterns.values()) > 100


def test_project_json_is_serialisable():
    doc = Document()
    build_demo(doc)
    json.dumps(doc.project.to_dict())
    p = Project.from_dict(doc.project.to_dict())
    assert p.to_dict() == doc.project.to_dict()


def test_format_position():
    assert format_position(0, 4) == "1.1.000"
    assert format_position(5.5, 4) == "2.2.480"
