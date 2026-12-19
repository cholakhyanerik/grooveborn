import json

from grooveborn.core.dawproject import export_dawproject, import_dawproject
from grooveborn.core.document import Document, quantize_notes
from grooveborn.core.midifile import project_to_midi, read_midi
from grooveborn.core.model import AUDIO, INSTRUMENT, MidiClip, Note, Pattern, Project
from grooveborn.core.presets import build_demo
from grooveborn.core.project_io import load_project, save_project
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
