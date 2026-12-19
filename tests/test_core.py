import json
import os
import zipfile

import pytest

from grooveborn.core.dawproject import export_dawproject, import_dawproject
from grooveborn.core.document import Document, quantize_notes
from grooveborn.core.midifile import project_to_midi, read_midi
from grooveborn.core.model import AUDIO, INSTRUMENT, MidiClip, Note, Pattern, Project, safe_color, safe_file_stem
from grooveborn.core.presets import build_demo
from grooveborn.core.project_io import load_project, local_audio_path, local_file_path, save_project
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
