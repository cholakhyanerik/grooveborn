"""Hostile and damaged project files (rule 9): whatever a file holds, Grooveborn opens a project it can play and save
again, or says that the file isn't valid. Never a traceback, a hang or gigabytes of memory."""

import json
import math
import os
import re
import zipfile

import numpy as np
import pytest

from grooveborn.audio.engine import Engine
from grooveborn.audio.samples import SampleStore
from grooveborn.core import validate
from grooveborn.core.devices import EFFECT_KINDS, INSTRUMENT_KINDS, SPECS, device_spec, make_device
from grooveborn.core.document import Document
from grooveborn.core.model import (
    AUDIO,
    BUS,
    INSTRUMENT,
    AudioClip,
    Device,
    MidiClip,
    Note,
    Pattern,
    Project,
    Sample,
    Track,
)
from grooveborn.core.presets import SYNTH_PRESETS, build_demo, new_project_template
from grooveborn.core.project_io import load_project, save_project
from grooveborn.core.validate import InvalidProject, NewerProject, read_project

NAN, INF = math.nan, math.inf


def full_project() -> Project:
    """One of everything a project can hold, with a plug-in the way the host stores it."""
    doc = Document()
    p = doc.project
    p.samples = {"s1": Sample("s1", "take", ""), "s2": Sample("s2", "kick", "")}
    p.tempo_points = [(0.0, 120.0), (8.0, 90.0)]
    p.loop_enabled, p.loop_start, p.loop_end = True, 0.0, 4.0
    drums = doc.add_track(INSTRUMENT, "drums", "Drums")
    drums.instrument.data["pad0"] = "s2"
    doc.add_midi_clip(drums.id, 0.0, 4.0, [Note(36, 0.0, 0.25, 1.0), Note(42, 0.5, 0.25, 0.5)])
    synth = doc.add_track(INSTRUMENT, "synth", "Synth")
    clip = doc.add_midi_clip(synth.id, 0.0, 2.0, [Note(60, 0.0, 1.0)])
    clip.length, clip.offset = 6.0, 0.5  # looped, starting inside the pattern
    synth.effects = [make_device("delay"), make_device("comp")]
    for target, points in ((f"dev:{synth.instrument.id}:cutoff", [(0.0, 300.0), (4.0, 5000.0)]),
                           ("volume", [(0.0, -6.0), (2.0, 0.0)]), ("pan", [])):
        doc.automation_lane(synth.id, target).points[:] = points
    plug = doc.add_track(INSTRUMENT, "sampler", "Plug")
    plug.instrument.data["sample"] = "s1"
    plug.effects = [Device("plugin1", "plugin", {"7": 0.5}, {
        "format": "clap", "path": "/x.clap", "uid": "com.example.x", "name": "X", "vendor": "V", "role": "effect",
        "state": "AAAA", "pinfo": json.dumps([[7, "Gain", 0.0, 2.0, 1.0, 0, 1]])})]
    doc.automation_lane(plug.id, "dev:plugin1:7").points[:] = [(0.0, 0.5)]
    vox = doc.add_track(AUDIO, name="Vox")
    vox.clips = [AudioClip("a1", "s1", 0.0, 0.0, 0.5, -3.0, 0.01, 0.02),
                 AudioClip("a2", "s1", 2.0, 0.1, 0.5, warp="stretch", source_bpm=100.0),
                 AudioClip("a3", "s1", 4.0, 0.0, 0.5, warp="repitch")]
    bus = doc.add_track(BUS, name="Reverb")
    synth.sends = {bus.id: 0.5}
    p.master.effects.append(make_device("limiter"))
    return p


def saved(p: Project) -> str:
    return json.dumps(p.to_dict())


def few_knobs(p: Project) -> Project:
    """At most three parameters a device: one rule covers them all, and the fuzzing goes through every place."""
    for t in p.all_tracks():
        for d in ([t.instrument] if t.instrument else []) + t.effects:
            d.params = {k: d.params[k] for k in [*d.params][-3:]}
    return p


def places(data, path=()):
    """Every value inside parsed JSON, as the keys that lead to it."""
    for key, value in data.items() if isinstance(data, dict) else enumerate(data):
        yield (*path, key)
        if isinstance(value, (dict, list)):
            yield from places(value, (*path, key))


def holder(data, path):
    for key in path[:-1]:
        data = data[key]
    return data


def opened(data, seen: set[str] | None = None) -> Project | None:
    """The project; None if the file is refused the way the window can explain, or gave a project `seen` before."""
    try:
        p = read_project(data)
    except InvalidProject as exc:
        assert re.fullmatch(r"[A-Za-z0-9_.?\[\]]*", exc.where), exc.where  # shown to the user: no text from the file
        return None
    text = json.dumps(p.to_dict(), allow_nan=False)
    if seen is not None:
        if text in seen:
            return None
        seen.add(text)
    assert read_project(json.loads(text)).to_dict() == json.loads(text)  # its next save opens again
    return p


HOSTILE = [None, True, "x", "", [], [[]], {}, 5, -1, 0, 0.5, 1e5, -1e300, 1e300, NAN, INF, -INF, 10**400, "dev:x",
           "\ud800", "../../x"]


def test_what_grooveborn_saves_comes_through_unchanged():
    docs = [Document(), Document(), Document(full_project())]
    build_demo(docs[0])
    new_project_template(docs[1])
    for doc in docs:
        text = saved(doc.project)
        assert read_project(json.loads(text)).to_dict() == json.loads(text)


def test_controls_and_presets_stay_inside_the_accepted_ranges():
    """A value the window can set but the check moves would change the sound of a saved song."""
    for kind, spec in SPECS.items():
        for edge in ("lo", "hi", "default"):
            params = {p.id: float(getattr(p, edge)) for p in spec.params}
            assert validate._params(dict(params), kind) == params, (kind, edge)
    for name, preset in SYNTH_PRESETS.items():
        assert validate._params(dict(preset), "synth") == preset, name


def test_any_hostile_value_anywhere_opens_or_is_refused():
    """Every value in the file replaced by every hostile one. Every second project that opens is played, too."""
    rate = 8000  # small delay lines and drum sounds: the test is about the values
    text = saved(few_knobs(full_project()))
    store = SampleStore(rate)
    rng = np.random.default_rng(0)
    for name in ("s1", "s2"):
        store.put(name, rng.uniform(-0.5, 0.5, (rate, 2)).astype(np.float32))
    seen: set[str] = set()
    for path in list(places(json.loads(text))):
        for value in HOSTILE:
            data = json.loads(text)
            holder(data, path)[path[-1]] = value
            p = opened(data, seen)
            if p is None or len(seen) % 2:
                continue
            for s in p.samples.values():
                s.path = s.id
            engine = Engine(store, rate, 64, realtime=False)
            engine.rebuild(p)
            engine.play()
            with np.errstate(all="raise", under="ignore"):
                for beat in (0.0, 1.9, 4.1):
                    engine.set_position(beat)
                    assert np.isfinite(engine.process(64)).all(), (path, value)
            engine.shutdown()
    assert len(seen) > 200


def test_any_missing_key_opens_or_is_refused():
    text = saved(few_knobs(full_project()))
    for path in list(places(json.loads(text))):
        data = json.loads(text)
        del holder(data, path)[path[-1]]
        opened(data)
    for top in (None, 5, "x", [], {}, [{}], True):
        assert opened(top) is None, top


@pytest.mark.parametrize(("slot", "kinds"), [("instrument", (*EFFECT_KINDS, "granular", "", None, 7, [])),
                                             ("effects", (*INSTRUMENT_KINDS, "phaser", "", None, 7, {}))])
def test_unknown_device_kinds_are_refused(slot, kinds):
    """The engine has no class for them: opening raised KeyError in the middle of the switch to the new project."""
    for kind in kinds:
        data = json.loads(saved(full_project()))
        track = data["tracks"][1]
        (track["effects"][0] if slot == "effects" else track["instrument"])["kind"] = kind
        with pytest.raises(InvalidProject) as e:
            read_project(data)
        assert e.value.where == ("tracks[1].effects[0].kind" if slot == "effects" else "tracks[1].instrument.kind")


def test_clips_and_patterns_that_look_empty_are_counted():
    """A clip without length played no note but was painted with all of its pattern's; an empty pattern looped a billion
    times took all the memory with the first note clicked into it."""
    data = json.loads(saved(full_project()))
    data["patterns"][1]["notes"] = [[60, i / 9000, 0.1, 1.0] for i in range(9000)]
    clip = data["tracks"][1]["clips"][0]
    data["tracks"][1]["clips"] = [{**clip, "id": f"c{i}", "length": 0.0} for i in range(600)]
    with pytest.raises(InvalidProject, match="patterns.notes"):
        read_project(data)
    data = json.loads(saved(full_project()))
    data["patterns"][1].update(notes=[], length=0.001)
    data["tracks"][1]["clips"][0]["length"] = 9e5
    with pytest.raises(InvalidProject, match="patterns.notes"):
        read_project(data)


def test_a_newer_format_says_so_whatever_else_it_holds():
    data = {"tracks": [{"kind": "video"}], "version": 2, "format": "grooveborn-project"}
    with pytest.raises(NewerProject):
        read_project(data)
    with pytest.raises(InvalidProject):
        read_project({**data, "format": "other-app"})


def test_values_outside_a_control_are_brought_back():
    """Older versions saved such numbers from imported files; refusing them would lock the work in the file."""
    data = json.loads(saved(full_project()))
    synth = data["tracks"][1]
    synth.update(volume_db=40, pan=-7.5, sends={data["tracks"][4]["id"]: 3.0})
    synth["instrument"]["params"].update(cutoff=1e9, osc2_semi=-999, amp_a=INF)
    synth["automation"][0]["points"] = [[4.0, 1e9], [0.0, -5.0]]
    data["tracks"][3]["clips"][0].update(gain_db=1e9, fade_in=-1.0, duration=-4.0)
    data["tracks"][3]["clips"][1]["source_bpm"] = 0.0
    data.update(bpm=60_000_000, numerator=0, denominator=2**200, loop=[True, -3.0, 4.0], tempo=[[-2.0, 5000.0]])
    data["patterns"][0]["notes"] = [[200, 0.0, -1.0, 9.0]]
    p = read_project(data)
    t = p.tracks[1]
    assert (t.volume_db, t.pan, list(t.sends.values())) == (6.0, -1.0, [1.0])
    assert [t.instrument.params[k] for k in ("cutoff", "osc2_semi", "amp_a")] == [20000.0, -24.0, 5.0]
    assert t.automation[0].points == [(0.0, 20.0), (4.0, 20000.0)]  # in time order, in the knob's range
    first, warped = p.tracks[3].clips[:2]
    assert (first.gain_db, first.fade_in, first.duration, warped.source_bpm) == (24.0, 0.0, 0.0, 1.0)
    assert (p.bpm, p.numerator, p.denominator, p.loop_start) == (10_000.0, 1, 64, 0.0)
    assert p.tempo_points == [(0.0, 400.0)] and p.patterns[data["patterns"][0]["id"]].notes == [Note(120, 0.0, 0.0, 1.0)]


def test_notes_above_127_keep_their_drum_pad_or_their_tone():
    """Up to version 0.1.5 the top octave of the computer keyboard recorded notes up to 136. Cut to 127, seven drum pads
    became one closed hi-hat."""
    from grooveborn.audio.instruments import Drums

    p = full_project()
    high = list(range(120, 137))
    drums, synth = (p.patterns[t.clips[0].pattern_id] for t in p.tracks[:2])
    drums.notes = [Note(k, 0.0, 0.25) for k in high]
    synth.notes = [Note(k, 0.0, 0.25) for k in high]
    q = read_project(json.loads(saved(p)))
    kit = Drums(8000, make_device("drums"), SampleStore(8000), {})
    assert [kit.pad_for(n.pitch) for n in q.patterns[drums.id].notes] == [kit.pad_for(k) for k in high]
    assert [n.pitch % 12 for n in q.patterns[synth.id].notes] == [k % 12 for k in high]
    assert max(n.pitch for pat in q.patterns.values() for n in pat.notes) <= 127


@pytest.mark.parametrize(("change", "where"), [
    (lambda d: d["tracks"][1]["clips"][0].update(start=1e7), "tracks[1].clips[0].start"),
    (lambda d: d["tracks"][3]["clips"][1].update(duration=9e5, source_bpm=9000.0), "tracks.clips"),
    (lambda d: d["tracks"][1].update(id=d["tracks"][0]["id"]), "tracks"),
    (lambda d: d["tracks"][1].update(id="master"), "tracks"),
    (lambda d: d["tracks"][1]["effects"][1].update(id=d["tracks"][1]["effects"][0]["id"]), "tracks.effects"),
    (lambda d: d["samples"][0].update(id="../../evil"), "samples[0].id"),
    (lambda d: d["tracks"][1]["automation"][1].update(target="dev:x"), "tracks[1].automation[1].target"),
    (lambda d: d["patterns"][0]["notes"].append([60, NAN, 1, 1]), "patterns[0].notes[2]"),
    (lambda d: (d["patterns"][1].update(length=0.001), d["tracks"][1]["clips"][0].update(length=9e5)), "patterns.notes"),
])
def test_garbage_is_refused_with_its_place(change, where):
    data = json.loads(saved(full_project()))
    change(data)
    with pytest.raises(InvalidProject) as e:
        read_project(data)
    assert e.value.where == where


@pytest.mark.parametrize("limit", ["MAX_TRACKS", "MAX_SENDS", "MAX_DELAYS", "MAX_DEVICES", "MAX_CLIPS", "MAX_LANES", "MAX_POINTS",
                                   "MAX_NOTES", "MAX_SAMPLES"])
def test_counts_have_a_limit(limit, monkeypatch):
    """The list rules hold their limits from import, so the ones checked per project are patched here…"""
    text = saved(full_project())
    if limit in ("MAX_TRACKS", "MAX_SAMPLES"):  # …and these two are really exceeded
        data = json.loads(text)
        extra = [{"id": f"x{i}", "name": "", "path": ""} for i in range(getattr(validate, limit))]
        data["tracks" if limit == "MAX_TRACKS" else "samples"] += extra
    else:
        monkeypatch.setattr(validate, limit, 0)
        data = json.loads(text)
        data["samples"] = []
    with pytest.raises(InvalidProject):
        read_project(data)


def test_a_plugins_own_nan_costs_that_value_not_the_project():
    """A plug-in may report NaN for a parameter; the project that saved it must still open."""
    data = json.loads(saved(full_project()))
    track = data["tracks"][2]
    track["effects"][0]["params"] = {"7": NAN, "8": INF, "9": 0.25}
    track["effects"][0]["data"]["pinfo"] = '[[7,"Gain",NaN,1,0,0,1],[8,"Mix",0,1,0.5,0,1],[9],"x",[1,"a",0,1e999,0,0]]'
    track["automation"][0]["points"] = [[0.0, NAN], [1.0, 0.5]]
    p = read_project(data)
    device = p.tracks[2].effects[0]
    assert device.params == {"9": 0.25} and p.tracks[2].automation[0].points == [(1.0, 0.5)]
    assert [s.id for s in device_spec(device).params] == ["8"]


@pytest.mark.parametrize("pinfo", [
    "[5]", "[" * 100_000, '{"a": 1}', "", "null", '["abcdefg"]',
    '[[7, "Gain", -1.7e308, 1.7e308, 1.7e308, 0, 1]]',  # its width is infinite
    f'[[7, {"[" * 17_000}{"]" * 17_000}, 0, 1, 0, 0, 1]]',  # json reads this name, str() can't write it
    '[["a b", "Gain", 0, 1, 0, 0, 1], [true, "Gain", 0, 1, 0, 0, 1], [-1, "Gain", 0, 1, 0, 0, 1]]',  # no parameter ids
    '[[7, "Gain", 0, 1, 0, 0, 1]' + " " * (1 << 20) + "]",
])
def test_a_damaged_parameter_list_shows_no_parameters(pinfo):
    """The device panel and the automation menu raised TypeError or RecursionError on these."""
    from grooveborn.core.devices import automatable_params

    d = Device("broken" + str(len(pinfo)), "plugin", {}, {"pinfo": pinfo})
    assert device_spec(d).params == () == automatable_params(d)


def test_what_opens_again_fits_the_document_limit(monkeypatch):
    """What passes `check_opens_again()` can be saved and opened: its values stay under `project_io.MAX_VALUES`."""
    from grooveborn.core.project_io import MAX_VALUES

    def values(item) -> int:
        text = json.dumps(item, separators=(",", ":"))
        return text.count(",") + text.count("[") + text.count("{") + 1

    p = full_project()
    track, sample = Track("t", "T", AUDIO).to_dict(), Sample("s", "s", "s").to_dict()
    pattern, clip = Pattern("p", "P").to_dict(), p.tracks[3].clips[0].to_dict()
    plugin = values(p.tracks[2].effects[0].to_dict()) + 256 * (8 + 1)  # its longest parameter list, and their values
    total = (validate.MAX_STORED_NOTES * values([60, 0.5, 0.5, 0.5]) + validate.MAX_POINTS * values([0.5, 0.5])
             + validate.MAX_CLIPS * (values(clip) + values(pattern)) + validate.MAX_DEVICES * plugin
             + validate.MAX_TRACKS * values(track) + validate.MAX_SENDS + validate.MAX_LANES * 6
             + validate.MAX_SAMPLES * values(sample))
    assert total < MAX_VALUES, total
    validate.check_opens_again(p)
    monkeypatch.setattr(validate, "MAX_STORED_NOTES", 2)
    with pytest.raises(InvalidProject, match="patterns.notes"):
        validate.check_opens_again(p)
    assert read_project(json.loads(saved(p))).to_dict() == p.to_dict()  # …but a file that fits is never refused for it


def test_names_are_one_line_and_can_be_saved(tmp_path):
    """Half of an emoji's surrogate pair stopped every save (and, silently, every autosave)."""
    data = json.loads(saved(full_project()))
    data["tracks"][0]["name"] = "Kick\nand\x00snare \ud83d"
    data["tracks"][1]["name"] = "x" * 1_000_000
    p = read_project(data)
    assert p.tracks[0].name == "Kick and snare ?" and len(p.tracks[1].name) == validate.MAX_NAME
    p.tracks[0].name = "typed \ud83d"  # also when it didn't come from a file
    save_project(p, tmp_path / "x.grooveborn")
    assert load_project(tmp_path / "x.grooveborn", tmp_path / "cache").tracks[0].name == "typed ?"


def test_a_midi_clip_without_its_pattern_gets_an_empty_one():
    """Duplicating its track raised KeyError later."""
    data = json.loads(saved(full_project()))
    data["tracks"][1]["clips"][0]["pattern_id"] = "gone"
    p = read_project(data)
    assert p.patterns["gone"].notes == [] and p.patterns["gone"].length == 6.0
    assert Document(p).duplicate_track(p.tracks[1].id) is not None


# ---- whole files ---------------------------------------------------------------------------------------------------

def _file(path, document: bytes | None, audio: bytes = b"") -> None:
    with zipfile.ZipFile(path, "w") as z:
        if document is not None:
            z.writestr("project.json", document)
        z.writestr("samples/s1.wav", audio)


@pytest.mark.parametrize(("document", "where"), [
    (None, "project.json"), (b"", "project.json"), (b"\x00\x01hello", "project.json"), (b'{"name": "\xff"}', "project.json"),
    (b"[" * 200_000, "project.json"), (b'{"bpm": ' + b"9" * 10_000 + b"}", "project.json"), (b"[]", "project.json"),
    (b'{"format": "grooveborn-project", "bpm": "fast"}', "bpm"),
])
def test_a_damaged_document_is_refused_before_anything_is_unpacked(tmp_path, document, where):
    path = tmp_path / "x.grooveborn"
    _file(path, document, os.urandom(100))
    with pytest.raises(InvalidProject) as e:
        load_project(path, tmp_path / "cache")
    assert e.value.where == where
    assert not (tmp_path / "cache").exists()


def test_a_file_that_is_no_archive_or_not_there(tmp_path):
    path = tmp_path / "x.grooveborn"
    path.write_bytes(b"hello " * 100)
    with pytest.raises(InvalidProject) as e:
        load_project(path, tmp_path / "cache")
    assert e.value.where == "ZIP"
    with pytest.raises(FileNotFoundError):  # not the content's fault: the window shows the system's own message
        load_project(tmp_path / "gone.grooveborn", tmp_path / "cache")


def test_a_project_at_every_limit_still_opens():
    """The limits are only useful if a project that keeps to them works: here the longest clip and the most tracks."""
    p = Project()
    doc = Document(p)
    for _ in range(3):
        doc.add_track(INSTRUMENT, "drums")
    top = float(validate.MAX_BEATS)
    p.patterns["p"] = Pattern("p", "P", top, [Note(36, 0.0, 1.0), Note(38, top - 1, 1.0)])
    p.tracks[0].clips = [MidiClip("c", "p", 0.0, top)]
    p.tracks[1].clips = [MidiClip("d", "p", -top, top)]
    p.tempo_points = [(0.0, 20.0), (top, 400.0)]
    p.loop_enabled, p.loop_start, p.loop_end = True, 0.0, top
    q = read_project(json.loads(saved(p)))
    engine = Engine(SampleStore(48000), 48000, 512, realtime=False)
    engine.rebuild(q)
    engine.set_position(top - 1)
    engine.play()
    assert np.abs(np.concatenate([engine.process(512) for _ in range(20)])).max() > 0.01
    engine.shutdown()
