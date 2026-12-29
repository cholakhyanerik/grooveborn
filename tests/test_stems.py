"""Separating a song into tracks: the network, the whole song, and the process that it runs in. Never the real model."""

import json
import pickle
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from stem_network import DATA, EVERY, sound, stem_model, write_tiny_model

from grooveborn.audio.plugins.scan import scan_command
from grooveborn.audio.samples import SampleStore
from grooveborn.audio.stems import job, song
from grooveborn.audio.stems.job import Cancelled, Job, Request, SeparationError
from grooveborn.audio.stems.layers import Workers, gelu
from grooveborn.audio.stems.network import CHUNK, Encoder, Separator
from grooveborn.audio.stems.weights import ModelError, Weights
from grooveborn.core import validate
from grooveborn.core.document import Document
from grooveborn.core.model import AUDIO, AudioClip, AutomationLane, Sample
from grooveborn.core.validate import InvalidProject


@pytest.fixture(scope="module")
def model(tmp_path_factory) -> Path:
    return write_tiny_model(tmp_path_factory.mktemp("model") / "tiny.safetensors")


@pytest.fixture
def workers():
    pool = Workers(3)
    yield pool
    pool.close()


def _level(x: np.ndarray) -> float:
    return float(np.sqrt((x.astype(np.float64) ** 2).mean()))


# ---- the network -----------------------------------------------------------------------------------------------------
def test_the_network_answers_like_the_original(model, workers):
    """Meta's code in PyTorch and ours in numpy, with the same numbers (tests/data/make_stem_network.py)."""
    weights, chunk = Weights(model), sound(8.0).T.copy()
    done: list[float] = []
    conditions = Encoder(weights, workers).conditions([chunk], done.append)
    stems = Separator(weights, workers).separate(chunk, conditions[0], done.append)
    expected = np.load(DATA)["stems"]
    assert stems.shape == (4, 2, CHUNK)
    assert _level(stems[:, :, ::EVERY] - expected) < 1e-4 * _level(expected)
    assert sum(done) == pytest.approx(2.0)  # the progress of both ends at "all"


def test_one_byte_per_number_is_close(tmp_path, model):
    path = write_tiny_model(tmp_path / "small.safetensors", small=True)
    assert path.stat().st_size < model.stat().st_size
    a, b = (Weights(p)("separator.layers.0.time.feed_forward.1.weight") for p in (model, path))
    assert a.dtype == b.dtype == np.float32 and 0 < np.abs(a - b).max() < np.abs(a).max() / 200


def test_a_damaged_model_is_told_from_a_good_one(tmp_path, model):
    whole = model.read_bytes()
    for name, content in (("cut", whole[:-1000]), ("empty", b""), ("text", b"not a model" * 100)):
        path = tmp_path / name
        path.write_bytes(content)
        with pytest.raises(ModelError):
            Weights(path)
    with pytest.raises(ModelError):
        Weights(tmp_path / "missing")


def test_gelu_is_exact_enough():
    from scipy.special import erf

    x = np.linspace(-30, 30, 100_001, dtype=np.float32)
    with np.errstate(over="ignore"):
        assert np.abs(gelu(x.copy()) - x * (1 + erf(x / np.sqrt(2))) / 2).max() < 3e-6


def test_the_reader_of_the_published_weights_takes_nothing_else(tmp_path):
    """The weights come as a pickle, which could run any code."""
    with zipfile.ZipFile(tmp_path / "evil.pt", "w") as z:
        z.writestr("archive/data.pkl", pickle.dumps(subprocess.Popen))
    with pytest.raises(pickle.UnpicklingError):
        stem_model().read_checkpoint(tmp_path / "evil.pt")


def test_a_model_with_another_hash_isnt_kept(tmp_path):
    """A build would take it along: it only asks for the file."""
    tool = stem_model()
    with pytest.raises(SystemExit):
        tool.write_model(tmp_path / "model", {"a": np.zeros((2, 2), np.float32)}, {}, lambda *_: False, expected="0" * 64)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("offset", "shape", "strides"), [(0, (3, 4), (4, 2)), (5, (8,), (1,)), (0, (2,), (-1,)), (-1, (2,), (1,))])
def test_a_tensor_stays_inside_its_numbers(offset, shape, strides):
    with pytest.raises(pickle.UnpicklingError):
        stem_model()._Reader._tensor(np.zeros(12, np.float32), offset, shape, strides)


# ---- the whole song --------------------------------------------------------------------------------------------------
@pytest.fixture
def echo_network(monkeypatch):
    """A network that gives each part a fixed share of what it hears: chunks must join without a seam."""
    shares = {"drums": 0.1, "bass": 0.2, "other": 0.3, "vocals": 0.4}

    class Echo:
        config = type("Config", (), {"stems": tuple(shares)})
        heard = 0

        def __init__(self, *_):
            pass

        def conditions(self, chunks, tick):
            for _ in chunks:
                tick(1.0)
            return [None] * len(chunks)

        def separate(self, chunk, _condition, tick):
            Echo.heard += 1
            tick(1.0)
            return np.stack([chunk * np.float32(s) for s in shares.values()])

    monkeypatch.setattr(song, "Encoder", Echo)
    monkeypatch.setattr(song, "Separator", Echo)
    return Echo, shares


@pytest.mark.parametrize("frames", [1, 2, 500, CHUNK, song.STEP * 2 - song.FADE, song.STEP * 2 - song.FADE + 1, CHUNK * 3])
def test_chunks_join_without_a_seam(echo_network, frames):
    _network, shares = echo_network
    music, shown = sound(frames / 44100 + 0.001)[:frames], []
    parts = song.separate(music, tuple(shares), None, None, shown.append)
    for name, share in shares.items():
        assert parts[name].shape == music.shape
        assert np.abs(parts[name] - music * share).max() < 1e-6
    assert shown == sorted(shown) and shown[-1] == pytest.approx(1.0)


def test_silence_isnt_worth_the_work(echo_network):
    network, _shares = echo_network
    music = np.zeros((CHUNK * 6, 2), np.float32)
    music[:100] = 0.5
    parts = song.separate(music, ("vocals",), None, None, lambda share: None)
    assert list(parts) == ["vocals"]  # memory for what was asked for, and no more
    assert network.heard == 1 and parts["vocals"][0].any() and not parts["vocals"][CHUNK:].any()


@pytest.mark.parametrize("mode", song.PARTS)
def test_the_parts_together_are_the_song(echo_network, mode):
    _network, shares = echo_network
    music = sound(9.0)
    parts = song.split(music.copy(), mode, None, None, lambda share: None)
    assert tuple(parts) == song.PARTS[mode]
    assert np.abs(parts["vocals"] - music * shares["vocals"]).max() < 1e-6
    assert np.abs(sum(parts.values()) - music).max() < 1e-6


def test_parts_can_be_loaded_whatever_is_in_them(tmp_path):
    """FLAC cuts what is louder than full scale, and a store refuses a file that is far smaller than its sound."""
    sounds = {"quiet": sound(1.0), "loud": sound(1.0) * 4, "silent": np.zeros((44100 * 60, 2), np.float32)}
    names = [job.write_part(tmp_path, name, audio) for name, audio in sounds.items()]
    assert names == ["quiet.flac", "loud.wav", "silent.wav"] and len(list(tmp_path.iterdir())) == 3
    store = SampleStore(44100)
    for name, audio in zip(names, sounds.values(), strict=True):
        assert np.abs(store.load(str(tmp_path / name)).frames - audio).max() < 1e-6


def test_a_full_disk_is_told_as_one(tmp_path, monkeypatch):
    """soundfile doesn't say why it can't write: the user read "couldn't be separated", and tried again."""
    free = {"bytes": 0}
    monkeypatch.setattr(job.shutil, "disk_usage", lambda _folder: type("Usage", (), {"free": free["bytes"]}))

    def cant_write(*_args, **_kwargs):
        raise sf.LibsndfileError(2)

    monkeypatch.setattr(job.sf, "write", cant_write)
    for free["bytes"], reason in ((1000, "disk"), (1 << 40, "failed")):
        with pytest.raises(SeparationError) as e:
            job.write_parts(tmp_path, {"vocals": sound(1.0)})
        assert e.value.reason == reason


def test_a_disk_without_room_is_told_before_the_work(tmp_path, model, monkeypatch):
    sf.write(tmp_path / "song.wav", sound(1.0), 44100)
    monkeypatch.setattr(job.shutil, "disk_usage", lambda _folder: type("Usage", (), {"free": job.DISK_RESERVE}))
    monkeypatch.setattr(song, "split", lambda *_: pytest.fail("began"))
    with pytest.raises(SeparationError, match="disk"):
        job.separate_file(Request(str(tmp_path / "song.wav"), str(tmp_path), "two", model=str(model)), lambda share: None)


def test_a_store_forgets_a_folder(tmp_path):
    (tmp_path / "parts").mkdir()
    kept, gone = tmp_path / "kept.wav", tmp_path / "parts" / "gone.wav"
    store = SampleStore(44100)
    for path in (kept, gone):
        sf.write(path, sound(0.1), 44100)
        store.load(str(path))
    store.forget(tmp_path / "parts")
    assert store.cached(str(kept)) is not None and store.cached(str(gone)) is None


# ---- the process -----------------------------------------------------------------------------------------------------
@pytest.fixture
def song_file(tmp_path) -> Path:
    path = tmp_path / "Երգ и песня.wav"
    sf.write(path, sound(9.0), 44100, subtype="FLOAT")
    (tmp_path / "parts").mkdir()
    return path


def test_a_song_is_separated_in_a_process_of_its_own(song_file, model):
    shown: list[float] = []
    folder = song_file.parent / "parts"
    files = Job(Request(str(song_file), str(folder), "two", 1.0, 3.5, str(model))).run(shown.append)
    assert list(files) == ["vocals", "instrumental"] and {p.parent for p in files.values()} == {folder}
    together = sum(sf.read(p, dtype="float32")[0] for p in files.values())
    assert np.abs(together - sound(9.0)[44100:int(3.5 * 44100)]).max() < 1e-5  # the piece that was asked for
    assert shown == sorted(shown) and shown[-1] == pytest.approx(1.0)


def test_what_goes_wrong_has_a_reason(song_file, model, tmp_path):
    silent, text = tmp_path / "silent.wav", tmp_path / "text.wav"
    sf.write(silent, np.zeros((44100, 2)), 44100)
    text.write_text("not audio", encoding="utf-8")
    cases = {"silent": (silent, model), "unreadable": (text, model), "model": (song_file, text)}
    found: dict[str, str] = {}

    def run(reason: str, source: Path, network: Path) -> None:
        try:
            Job(Request(str(source), str(tmp_path / "parts"), "four", model=str(network))).run(lambda share: None)
        except SeparationError as exc:
            found[reason] = exc.reason

    threads = [threading.Thread(target=run, args=(reason, *files)) for reason, files in cases.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert found == {reason: reason for reason in cases}
    assert not list((tmp_path / "parts").iterdir())


def test_a_process_that_dies_is_an_error(song_file, monkeypatch):
    monkeypatch.setattr(job, "command", lambda: [sys.executable, "-c", "raise SystemExit('no such luck')"])
    with pytest.raises(SeparationError) as e:
        Job(Request(str(song_file), str(song_file.parent), "two")).run(lambda share: None)
    assert e.value.reason == "failed"


@pytest.mark.parametrize("cancelled", [False, True])
def test_a_process_that_is_gone_before_it_is_asked(song_file, monkeypatch, cancelled):
    """Closing its pipe failed a second time, and that error hid what had happened."""
    task = Job(Request(str(song_file), str(song_file.parent), "two"))
    start = task._start

    def start_and_lose():
        process = start()
        process.kill()
        process.wait()
        task.cancelled = cancelled
        return process

    monkeypatch.setattr(task, "_start", start_and_lose)
    with pytest.raises(Cancelled if cancelled else SeparationError):
        task.run(lambda share: None)
    assert task._process.stdout.closed


def test_child_processes_dont_run_what_lies_in_the_current_folder(tmp_path):
    """From source, `python -m` looks there first: a `json.py` beside a song that someone shared would have run."""
    (tmp_path / "json.py").write_text("raise SystemExit('planted')", encoding="utf-8")
    for command in ([*job.command()[:-1], "--scan-plugin", "clap", "missing.clap"], scan_command("clap", "missing.clap")):
        result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False)
        assert "planted" not in result.stderr and json.loads(result.stdout)["error"]


def test_cancel_ends_the_process_at_once(tmp_path, model):
    sf.write(tmp_path / "long.wav", sound(120.0), 44100)
    task = Job(Request(str(tmp_path / "long.wav"), str(tmp_path), "two", model=str(model)))
    with pytest.raises(Cancelled):
        task.run(lambda share: task.cancel())
    assert task._process.poll() is not None
    with pytest.raises(Cancelled):  # cancelled before it began: no process at all
        task.run(lambda share: None)


def test_the_process_ends_with_the_app(tmp_path, model):
    """Closed in the task manager, the app can't say anything: a process that goes on would take the processor."""
    sf.write(tmp_path / "long.wav", sound(300.0), 44100)
    process = subprocess.Popen(job.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    request = {"source": str(tmp_path / "long.wav"), "folder": str(tmp_path), "mode": "two", "model": str(model)}
    process.stdin.write(json.dumps(request).encode() + b"\n")
    process.stdin.flush()
    assert b"progress" in process.stdout.readline()
    process.stdin.close()
    began = time.monotonic()
    assert process.wait(20) == 1 and time.monotonic() - began < 10
    process.stdout.close()


# ---- the project -----------------------------------------------------------------------------------------------------
def _document() -> tuple[Document, AudioClip]:
    doc = Document()
    t = doc.add_track(AUDIO, name="Song")
    t.volume_db, t.pan, t.sends = -3.0, 0.25, {"bus": 0.4}
    t.automation = [AutomationLane("lane", "volume", [(0.0, -3.0), (8.0, 0.0)]), AutomationLane("eq", "dev:x:gain", [(0.0, 1.0)])]
    doc.add_track(AUDIO, name="Below")
    doc.project.samples["song"] = Sample("song", "Song", "song.mp3")
    clip = AudioClip("clip", "song", 6.0, 12.5, 30.0, -4.5, 0.2, 1.5, False, "stretch", 98.0)
    t.clips.append(clip)
    return doc, clip


PARTS = [("Vocals", Sample("v", "Song – Vocals", "v.flac")), ("Bass", Sample("b", "Song – Bass", "b.flac"))]


def test_the_parts_play_where_and_how_the_clip_did():
    doc, clip = _document()
    before = doc.project.to_dict()
    ids = doc.separate_clip("clip", PARTS)
    tracks = doc.project.tracks
    assert [t.name for t in tracks] == ["Song", "Vocals", "Bass", "Below"]
    assert clip.muted and len(tracks[0].clips) == 1
    for track, sample_id, clip_id in zip(tracks[1:3], ("v", "b"), ids, strict=True):
        assert (track.kind, track.volume_db, track.pan, track.sends) == (AUDIO, -3.0, 0.25, {"bus": 0.4})
        assert [lane.target for lane in track.automation] == ["volume"]  # not that of an effect it doesn't have
        [part] = track.clips
        assert part.to_dict() == {**clip.to_dict(), "id": clip_id, "sample_id": sample_id, "muted": False}
    assert len({t.id for t in tracks}) == 4 and len({c.id for t in tracks for c in t.clips}) == 3

    after = doc.project.to_dict()
    doc.undo()  # once
    assert doc.project.to_dict() == before
    doc.redo()
    assert doc.project.to_dict() == after


def test_a_piece_of_the_file_plays_the_same_sound():
    doc, _clip = _document()
    [first, _second] = doc.separate_clip("clip", PARTS, begin=12.5)
    part = doc.project.find_clip(first)[1]
    assert (part.source_offset, part.duration, part.start) == (0.0, 30.0, 6.0)


def test_a_project_that_would_grow_too_big_stays_as_it_was(monkeypatch):
    doc, _clip = _document()
    before, steps = doc.project.to_dict(), len(doc._undo)
    monkeypatch.setattr(validate, "MAX_TRACKS", 3)
    with pytest.raises(InvalidProject):
        doc.separate_clip("clip", PARTS)
    assert doc.project.to_dict() == before and len(doc._undo) == steps


def test_nothing_happens_without_the_clip():
    doc, _clip = _document()
    before = doc.project.to_dict()
    assert doc.separate_clip("gone", PARTS) == [] and doc.project.to_dict() == before
