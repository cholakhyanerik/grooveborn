import subprocess
import sys
import time

import numpy as np
import pytest

from grooveborn.audio import warp
from grooveborn.audio.effects import EFFECT_CLASSES
from grooveborn.audio.engine import Engine, OfflineRenderer, WarpMemoryError, render_offline
from grooveborn.audio.samples import SampleStore
from grooveborn.core.devices import make_device
from grooveborn.core.document import Document
from grooveborn.core.model import AUDIO, BUS, INSTRUMENT, AudioClip, Note, Sample
from grooveborn.core.presets import build_demo

SR = 48000


def _engine(doc):
    eng = Engine(SampleStore(SR), SR, 512, realtime=False)
    eng.rebuild(doc.project)
    return eng


def test_demo_renders_audio_without_clipping_nans():
    doc = Document()
    build_demo(doc)
    mix = render_offline(doc.project, SampleStore(SR), SR, 0, 16, 1.0)
    assert mix.shape[1] == 2 and np.isfinite(mix).all()
    rms = float(np.sqrt((mix ** 2).mean()))
    assert 0.02 < rms < 0.7
    assert float(np.abs(mix).max()) <= 1.0


def test_note_timing_is_sample_accurate():
    doc = Document()
    t = doc.add_track(INSTRUMENT, "drums")
    doc.add_midi_clip(t.id, 0, 4, [Note(36, 1.0, 0.25, 1.0)])
    mix = render_offline(doc.project, SampleStore(SR), SR, 0, 2, 0.0)
    first = int(np.argmax(np.abs(mix[:, 0]) > 1e-4))
    assert first == SR * 60 // 120  # beat 1 at 120 bpm = 0.5 s


def test_loop_wraps():
    doc = Document()
    t = doc.add_track(INSTRUMENT, "drums")
    doc.add_midi_clip(t.id, 0, 4, [Note(36, 0.0, 0.25, 1.0)])
    doc.project.loop_enabled, doc.project.loop_start, doc.project.loop_end = True, 0.0, 1.0
    eng = _engine(doc)
    eng.play()
    out = np.concatenate([eng.process(500) for _ in range(120)])  # 1.25 s
    onset2 = SR // 2  # loop of one beat = 0.5 s
    assert np.abs(out[onset2:onset2 + 100]).max() > 0.05
    assert eng.pos < SR // 2


def test_mute_and_solo():
    doc = Document()
    a = doc.add_track(INSTRUMENT, "drums")
    b = doc.add_track(INSTRUMENT, "synth")
    doc.add_midi_clip(a.id, 0, 4, [Note(36, 0, 0.25, 1)])
    doc.add_midi_clip(b.id, 0, 4, [Note(60, 0, 1, 1)])
    with doc.edit("solo", "params"):
        b.solo = True
    eng = _engine(doc)
    eng.play()
    eng.process(4096)
    m = eng.meters()
    assert m[a.id] == (0.0, 0.0) and m[b.id][0] > 0


def test_all_effects_stable():
    rng = np.random.default_rng(0)
    x = rng.uniform(-0.5, 0.5, (2048, 2))
    for kind, cls in EFFECT_CLASSES.items():
        fx = cls(SR, {})
        for _ in range(8):
            y = fx.process(x[:512] if kind != "delay" else x)
        assert y.shape[1] == 2 and np.isfinite(y).all(), kind
        assert np.abs(y).max() < 8, kind


@pytest.mark.parametrize("kind", EFFECT_CLASSES)
def test_renders_of_one_engine_dont_hear_each_other(kind):
    """One engine renders all stems. With an EQ in use, the second file failed."""
    doc = Document()
    t = doc.add_track(INSTRUMENT, "drums")
    t.effects = [make_device(kind, **{"mid_gain": 6.0} if kind == "eq3" else {})]
    doc.add_midi_clip(t.id, 0, 4, [Note(38, 0.0, 0.25, 1.0), Note(49, 0.9, 0.25, 1.0)])  # it ends on a ringing crash
    r = OfflineRenderer(doc.project, SampleStore(SR), SR)
    first, second = r.render(0, 1, 0.0), r.render(0, 1, 0.0)
    r.close()
    assert np.abs(first).max() > 0.01 and np.array_equal(first, second)


def _render(doc: Document, start: float, end: float, tail: float = 0.0, solo: str | None = None) -> np.ndarray:
    return render_offline(doc.project, _store(), SR, start, end, tail, solo_track=solo)[:, 0]


def _store() -> SampleStore:
    store = SampleStore(SR)
    store.put("take.wav", np.full((SR * 8, 2), 0.25, np.float32))
    return store


def test_playing_from_behind_the_loop_goes_on():
    """It played one block there and jumped to the start of the loop."""
    doc, store = Document(), SampleStore(SR)
    doc.project.loop_enabled, doc.project.loop_start, doc.project.loop_end = True, 0.0, 1.0
    eng = Engine(store, SR, 512)
    eng.rebuild(doc.project)
    for beat in (1.0, 2.0):  # its very end, too
        eng.set_position(beat)
        begin = eng.pos
        eng.play()
        for _ in range(4):
            eng.process(512)
        assert eng.pos == begin + 4 * 512


def test_the_music_after_an_exported_loop_is_not_in_the_file():
    """The song went on under the tail: the first two seconds after the loop were at the end of the file."""
    doc = Document()
    drums, vox, synth = doc.add_track(INSTRUMENT, "drums"), doc.add_track(AUDIO), doc.add_track(INSTRUMENT, "synth")
    beat = doc.add_midi_clip(drums.id, 0, 8, [Note(36, 0.0, 0.25, 1.0)])
    doc.project.samples["s"] = Sample("s", "take", "take.wav")
    vox.clips = [AudioClip("c", "s", 2.0, 0.0, 4.0)]
    alone = _render(doc, 0, 4, 2.0)
    assert alone[2 * SR - 1] == 0.25 and not alone[2 * SR:].any()  # the clip ends with the loop
    doc.project.patterns[beat.pattern_id].notes.append(Note(36, 4.5, 0.25, 1.0))
    assert np.array_equal(_render(doc, 0, 4, 2.0), alone)
    doc.project.tracks = [synth]
    synth.instrument.params["amp_r"] = 0.2
    doc.add_midi_clip(synth.id, 0, 8, [Note(60, 3.0, 5.0)])
    out = np.abs(_render(doc, 0, 4, 1.0))
    assert out[2 * SR - 4800:2 * SR].max() > 0.05 < out[2 * SR:2 * SR + 480].max()  # the note is released there…
    assert not out[2 * SR + SR // 4:].any()  # …and rings out


def test_a_fade_after_the_last_clip_still_shapes_the_tail():
    doc = Document()
    t = doc.add_track(INSTRUMENT, "drums")
    doc.add_midi_clip(t.id, 0, 4, [Note(49, 3.75, 0.25, 1.0)])  # a crash that rings over the end
    assert np.abs(_render(doc, 0, 4, 1.0)[int(2.6 * SR):]).max() > 0.001
    doc.automation_lane(t.id, "volume").points[:] = [(4.0, 0.0), (5.0, -90.0)]
    assert not _render(doc, 0, 4, 1.0)[int(2.6 * SR):].any()


def test_a_soloed_bus_is_heard_with_what_feeds_it():
    """Solo on a bus muted the tracks that send to it, and with them the bus."""
    doc = Document()
    a, b = doc.add_track(BUS, name="A"), doc.add_track(BUS, name="B")
    drums, other = doc.add_track(INSTRUMENT, "drums"), doc.add_track(INSTRUMENT, "drums")
    doc.add_midi_clip(drums.id, 0, 1, [Note(36, 0.0, 0.25, 1.0)])
    doc.add_midi_clip(other.id, 0, 1, [Note(38, 0.0, 0.25, 1.0)])
    drums.volume_db = other.volume_db = -20.0
    drums.sends = {a.id: 0.5, b.id: 0.25}

    def heard(*soloed) -> np.ndarray:
        for t in doc.project.tracks:
            t.solo = t in soloed
        return _render(doc, 0, 1)

    kick = heard(drums) / 1.75  # its own sound, and what comes back from both buses
    assert np.abs(kick).max() > 0.02
    assert np.allclose(heard(a), 0.5 * kick, atol=1e-6) and np.allclose(heard(b), 0.25 * kick, atol=1e-6)
    assert np.allclose(heard(a, b), 0.75 * kick, atol=1e-6) and np.allclose(heard(a, drums), 1.75 * kick, atol=1e-6)
    snare = heard(other)
    assert np.allclose(heard(other, a), snare + 0.5 * kick, atol=1e-6)
    drums.mute = True
    assert not heard(a).any()


CALLBACK = """
import sys
from types import SimpleNamespace as Fake

import numpy as np

from grooveborn.audio import effects, engine
from grooveborn.audio.samples import SampleStore
from grooveborn.core.devices import make_device
from grooveborn.core.document import Document
from grooveborn.core.model import INSTRUMENT, Note

nothing = lambda: None
engine.sd = Fake(query_devices=lambda _device: {"name": "", "hostapi": 0}, query_hostapis=lambda _api: {"name": ""},
                 OutputStream=lambda **kw: Fake(**kw | {"latency": 0.0}, start=nothing, stop=nothing, close=nothing))
doc = Document()
t = doc.add_track(INSTRUMENT, "synth")
t.effects = [make_device(kind) for kind in effects.EFFECT_CLASSES] + [make_device("eq3", mid_gain=6.0)]
doc.add_midi_clip(t.id, 0, 4, [Note(60, 0, 4)])
eng = engine.Engine(SampleStore(48000))
eng.rebuild(doc.project)
assert eng.open_stream(), eng.error
eng.play()
loaded, out = set(sys.modules), np.zeros((512, 2), np.float32)
for _ in range(20):
    eng.stream.callback(out, 512, None, None)
assert out.any() and not eng.error, eng.error
print(*sorted(set(sys.modules) - loaded))
"""


def test_the_audio_callback_imports_nothing():
    """The first note of a song without drums loaded scipy.signal there: a second without sound. This needs a process of
    its own, because the other tests have loaded it already."""
    done = subprocess.run([sys.executable, "-c", CALLBACK], capture_output=True, text=True, timeout=120, check=False)
    assert (done.returncode, done.stdout.split()) == (0, []), done.stderr


def test_live_note_plays_when_stopped():
    doc = Document()
    t = doc.add_track(INSTRUMENT, "synth")
    eng = _engine(doc)
    eng.note(t.id, True, 60, 1.0)
    out = eng.process(2048)
    assert np.abs(out).max() > 0.01


def test_sample_store_bounds_what_files_may_decode_to(tmp_path, monkeypatch):
    """A few KB of silent FLAC decoded to hundreds of MB, and an odd sample rate made the resampler build a
    gigantic filter: a file may take MAX_DECODE_RATIO times its size, all files together SHARED_ALLOWANCE more,
    and only rates from MIN_RATE to MAX_RATE are read."""
    import soundfile as sf

    from grooveborn.audio import samples

    def write(name: str, frames: np.ndarray, sr: int, **kw) -> str:
        sf.write(tmp_path / name, frames, sr, **kw)
        return str(tmp_path / name)

    silence = [write(f"s{i}.flac", np.zeros((48000 * 20, 1), np.float32), 48000, format="FLAC") for i in range(2)]
    noise = write("noise.wav", np.random.default_rng(1).uniform(-1, 1, (48000, 2)).astype(np.float32), 48000)
    slow = write("slow.wav", np.zeros((40, 1), np.float32), 1)
    fast = write("fast.wav", np.zeros((40, 1), np.float32), 1_000_003)
    store = SampleStore(48000)
    assert store.load(silence[0]) is not None  # about 38 MB beyond its ratio, from the shared allowance
    assert store.load(slow) is None and store.load(fast) is None and store.failed(fast)
    monkeypatch.setattr(samples, "SHARED_ALLOWANCE", 40 << 20)
    store = SampleStore(48000)
    assert store.load(silence[0]) is not None and store.load(silence[1]) is None  # the allowance is shared
    monkeypatch.setattr(samples, "SHARED_ALLOWANCE", 0)
    assert SampleStore(48000).load(noise) is not None  # an ordinary file is far under its own ratio


def test_sample_store_keeps_a_memory_error_inside(tmp_path, monkeypatch):
    """It escaped from the conversion (outside the try), so every rebuild tried the file again."""
    import soundfile as sf

    from grooveborn.audio import dsp

    sf.write(tmp_path / "a.wav", np.zeros((480, 2), np.float32), 44100)

    def no_memory(*_a):
        raise MemoryError

    monkeypatch.setattr(dsp, "resample", no_memory)
    store = SampleStore(48000)
    assert store.load(str(tmp_path / "a.wav")) is None and store.failed(str(tmp_path / "a.wav"))


def test_resampling_an_odd_rate_stays_small_and_fast():
    import time

    from grooveborn.audio import dsp

    assert dsp.resample_ratio(44100, 48000) == (160, 147)
    assert dsp.resample_ratio(768_000, 44100) == (147, 2560)
    assert dsp.resample_ratio(47_999, 48_000) == (1, 1)
    t0 = time.perf_counter()
    out = dsp.resample(np.zeros((4, 2), np.float32), 700_001, 48000)
    assert time.perf_counter() - t0 < 1.0 and out.dtype == np.float32


# ---- values from project files (rule 9) --------------------------------------------------------------------------

def _audio_project(*clips: AudioClip, seconds: float = 1.0):
    """An engine with one audio track; its sample "take" is a ramp, so that every frame says where it comes from."""
    doc = Document()
    t = doc.add_track(AUDIO, name="Vox")
    doc.project.samples["s"] = Sample("s", "take", "take.wav")
    t.clips = list(clips)
    store = SampleStore(SR)
    store.put("take.wav", np.repeat(np.linspace(0.1, 0.9, int(SR * seconds), dtype=np.float32)[:, None], 2, axis=1))
    return doc.project, store


def _until(condition, seconds: float = 20.0) -> bool:
    end = time.perf_counter() + seconds
    while not condition() and time.perf_counter() < end:
        time.sleep(0.01)
    return condition()


@pytest.mark.parametrize("mode", ["stretch", "repitch"])
def test_a_warped_clip_renders_only_as_far_as_its_audio(mode):
    """The buffer was as long as the clip claimed to be: 11 days in a file of a few KB asked for 358 GB."""
    clip = AudioClip("c", "s", 0.0, 0.25, 1e6, warp=mode, source_bpm=240.0)
    p, store = _audio_project(clip)
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    [(start, end, entry, *_)] = eng.snapshot.plans[0].audio
    assert start == 0 and end > 1e10 and len(entry.frames) == int(0.75 * 2 * SR)  # 240 BPM at 120: twice as long
    eng.play()
    assert np.abs(eng.process(512)).max() > 0.01
    eng.shutdown()


def test_warped_clips_share_a_memory_budget():
    """Many small clips can ask for as much as one long one. What doesn't fit stays silent, is named, and an export
    never leaves it out quietly."""
    clips = [AudioClip(f"c{i}", "s", i * 4.0, i / 100, 0.5, warp="repitch", source_bpm=120.0) for i in range(4)]
    twin = AudioClip("twin", "s", 40.0, 0.0, 0.5, warp="repitch", source_bpm=120.0)
    p, store = _audio_project(*clips, twin)
    eng = Engine(store, SR, 512, realtime=False)
    eng.warp.budget = SR  # frames: two of the half-second clips
    eng.rebuild(p)
    plan = eng.snapshot.plans[0].audio
    assert [c[0] for c in plan] == [0, 2 * SR, 20 * SR] and eng.unwarped == ["take"]  # the twin plays the first render
    assert plan[2][2] is plan[0][2]
    for c in p.tracks[0].clips[2:4]:
        c.warp = "off"
    eng.rebuild(p)
    assert eng.unwarped == []
    eng.shutdown()


def test_a_short_file_cant_ask_for_hours_of_renders(monkeypatch):
    """2000 clips of a 2-second file at 10,000 BPM came to 23 hours: the memory went, and minutes to fill it."""
    monkeypatch.setattr(warp, "SHARED_SECONDS", 0.5)
    monkeypatch.setattr(warp, "MAX_WARP_RATIO", 3)
    clips = [AudioClip(f"c{i}", "s", i * 9.0, i / 100, 0.5, warp="repitch", source_bpm=120.0) for i in range(12)]
    p, store = _audio_project(*clips)  # one second of audio: three seconds of renders, and half a shared one
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    assert len(eng.snapshot.plans[0].audio) == 7 and eng.unwarped == ["take"]
    p.samples["s2"] = Sample("s2", "other", "other.wav")
    store.put("other.wav", np.full((SR, 2), 0.1, np.float32))
    for c in clips[7:]:
        c.sample_id = "s2"  # another file has its own three seconds
    eng.rebuild(p)
    assert len(eng.snapshot.plans[0].audio) == 12 and eng.unwarped == []
    eng.shutdown()


def test_the_warp_room_is_the_same_at_every_sample_rate():
    """Counted in frames, an export at 96 kHz had half the room of the window at 48 kHz, and failed."""
    rooms = []
    for sr in (48000, 96000):
        cache = warp.WarpCache(budget=1 << 50)
        second = 60 * sr
        rooms.append(next(i for i in range(1000) if not cache._admit("s", 0, second, sr)))
        cache.close()
    assert rooms == [warp.SHARED_SECONDS // 60] * 2


def test_an_export_that_cant_warp_every_clip_fails(monkeypatch):
    p, store = _audio_project(AudioClip("c", "s", 0.0, 0.0, 1.0, warp="stretch"))
    monkeypatch.setattr(warp, "physical_memory", lambda: 1000)
    with pytest.raises(WarpMemoryError) as e:
        render_offline(p, store, SR, 0, 2)
    assert e.value.names == ["take"]


def test_too_little_memory_for_a_warped_clip_silences_only_that_clip(monkeypatch):
    p, store = _audio_project(AudioClip("a", "s", 0.0, 0.0, 0.5, warp="stretch"), AudioClip("b", "s", 4.0, 0.0, 0.5))

    def no_memory(*_a, **_k):
        raise MemoryError

    monkeypatch.setattr(warp, "render_repitch", no_memory)
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    assert eng.unwarped == ["take"] and len(eng.snapshot.plans[0].audio) == 1
    eng.shutdown()


def test_the_warp_cache_keeps_what_plays_and_drops_the_rest(monkeypatch):
    """It kept 48 renders whatever their size: too many for long clips, too few for a song with more warped clips."""
    clips = [AudioClip(f"c{i}", "s", i * 1.0, i / 1000, 0.1, warp="repitch") for i in range(60)]
    p, store = _audio_project(*clips)
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    renders = [c[2] for c in eng.snapshot.plans[0].audio]
    eng.rebuild(p)
    assert [c[2] for c in eng.snapshot.plans[0].audio] == renders  # nothing rendered again
    monkeypatch.setattr(warp, "SPARE_FRAMES", 2 * len(renders[0].frames))
    p.tracks[0].clips = clips[:10]
    eng.rebuild(p)
    assert len(eng.warp._items) == 12  # ten play, and the two newest others wait for an undo
    eng.shutdown()


def test_a_stretched_clip_replaces_its_placeholder(monkeypatch):
    p, store = _audio_project(AudioClip("c", "s", 0.0, 0.0, 1.0, warp="stretch", source_bpm=100.0))
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    entry = eng.snapshot.plans[0].audio[0][2]
    assert _until(lambda: entry.done)
    clip, tm = p.tracks[0].clips[0], p.tempo_map()
    stretched = warp.render_stretch(store.cached("take.wav").frames, clip, tm, SR, 0, len(entry.frames))
    assert np.array_equal(entry.frames, stretched)  # …in the same buffer: no second copy of a long clip
    assert not np.array_equal(stretched, warp.render_repitch(store.cached("take.wav").frames, clip, tm, SR, 0, len(stretched)))
    eng.shutdown()


def test_a_stretch_without_memory_is_silent_named_and_tried_again(monkeypatch):
    """The clip kept its placeholder at the wrong pitch for good, and nobody was told."""
    real, tries = warp.render_stretch, []

    def no_memory_at_first(*args, **kw):
        tries.append(1)
        if len(tries) == 1:
            raise MemoryError
        return real(*args, **kw)

    monkeypatch.setattr(warp, "render_stretch", no_memory_at_first)
    p, store = _audio_project(AudioClip("c", "s", 0.0, 0.0, 1.0, warp="stretch", source_bpm=100.0))
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    assert _until(lambda: eng.unwarped == ["take"])
    assert not len(eng.snapshot.plans[0].audio[0][2].frames)
    eng.rebuild(p)
    entry = eng.snapshot.plans[0].audio[0][2]
    assert _until(lambda: entry.done) and len(entry.frames) and eng.unwarped == []
    eng.shutdown()


def test_a_stretch_given_up_too_early_starts_again(monkeypatch):
    """Undo can ask for a clip again at the moment its render stops: it must not stay on the placeholder."""
    given_up = iter([True])
    real = warp.WarpCache._wanted
    monkeypatch.setattr(warp.WarpCache, "_wanted", lambda self, key: not next(given_up, False) and real(self, key))
    p, store = _audio_project(AudioClip("c", "s", 0.0, 0.0, 1.0, warp="stretch", source_bpm=100.0))
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    assert _until(lambda: eng.snapshot.plans[0].audio[0][2].done)
    eng.shutdown()


def test_the_physical_memory_is_known():
    assert 1 << 30 < warp.physical_memory() < 1 << 50


def test_closing_stops_a_stretch_that_is_still_going_on(monkeypatch):
    """Hours of warped audio kept the closed app running until the last clip was done."""
    batches = []
    real = warp._princarg
    monkeypatch.setattr(warp, "_princarg", lambda x: (batches.append(1), time.sleep(0.05), real(x))[2])
    p, store = _audio_project(*[AudioClip(f"c{i}", "s", i * 99.0, i / 10, 40.0, warp="stretch", source_bpm=300.0)
                                for i in range(4)], seconds=40.0)
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    assert _until(lambda: len(batches) > 1)
    worker = next(iter(eng.warp._pool._threads))
    eng.shutdown()
    worker.join(10.0)
    assert not worker.is_alive() and len(batches) < 30  # all four clips take about 140


def test_a_loop_of_a_few_samples_is_not_looped():
    """It cut every block into hundreds of pieces, each rendered on its own: the sound stopped and the window hung."""
    doc = Document()
    t = doc.add_track(INSTRUMENT, "synth")
    doc.add_midi_clip(t.id, 0, 4, [Note(60, 0, 4)])
    p = doc.project
    p.loop_enabled, p.loop_start, p.loop_end = True, 0.0, 0.0001
    eng = _engine(doc)
    assert not eng.snapshot.loop_on
    p.loop_end = 0.02  # 480 samples: shorter than a block, still a loop
    eng.rebuild(p)
    eng.play()
    eng.process(4096)
    assert eng.snapshot.loop_on and eng.pos < 480
    eng.shutdown()


def test_audio_before_a_clips_first_sample_is_silent():
    """A negative offset (imported files can have one) played the end of the file there."""
    p, store = _audio_project(AudioClip("c", "s", 0.0, -0.01, 0.5))
    eng = Engine(store, SR, 512, realtime=False)
    eng.rebuild(p)
    eng.play()
    out = np.concatenate([eng.process(512) for _ in range(2)])[:, 0]
    assert np.abs(out[:480]).max() == 0.0 and abs(out[480] - 0.1) < 1e-3 and out[481:].min() > 0.09
    eng.shutdown()


def test_the_sample_store_forgets_closed_projects(tmp_path, monkeypatch):
    """Audio of every project opened in a session stayed in memory, and what its files took from the shared
    allowance was never given back: after a few projects a good file was refused."""
    import soundfile as sf

    from grooveborn.audio import samples

    paths = []
    for i in range(3):
        sf.write(tmp_path / f"{i}.flac", np.zeros((SR * 20, 1), np.float32), SR, format="FLAC")
        paths.append(str(tmp_path / f"{i}.flac"))
    monkeypatch.setattr(samples, "SHARED_ALLOWANCE", 40 << 20)  # room for one of them
    store = SampleStore(SR)
    assert store.load(paths[0]) is not None and store.load(paths[1]) is None and store.failed(paths[1])
    store.keep_only({paths[1]})
    assert store.cached(paths[0]) is None and store.failed(paths[1])
    store.keep_only(set())
    assert not store.failed(paths[1]) and store.load(paths[2]) is not None


def test_a_file_that_fails_to_decode_gives_its_allowance_back(tmp_path, monkeypatch):
    import soundfile as sf

    from grooveborn.audio import samples

    paths = []
    for i in range(2):
        sf.write(tmp_path / f"{i}.flac", np.zeros((SR * 20, 1), np.float32), SR, format="FLAC")
        paths.append(str(tmp_path / f"{i}.flac"))
    monkeypatch.setattr(samples, "SHARED_ALLOWANCE", 40 << 20)
    store, real = SampleStore(SR), samples.read_audio

    def damaged(path):
        if path == paths[0]:
            raise ValueError("damaged")
        return real(path)

    monkeypatch.setattr(samples, "read_audio", damaged)
    assert store.load(paths[0]) is None and store.load(paths[1]) is not None


def test_a_runaway_chain_is_silent_and_recovers():
    """300 gains in a row overflowed to NaN: it reached the sound card, and the meters and the master's limiter kept it
    even after the effects were gone."""
    doc = Document()
    t = doc.add_track(INSTRUMENT, "synth")
    doc.add_midi_clip(t.id, 0, 64, [Note(60, 0, 64)])
    doc.project.master.effects.append(make_device("limiter"))
    t.effects = [make_device("utility", gain=24.0, width=2.0) for _ in range(300)] + [make_device("reverb")]
    eng = _engine(doc)
    eng.play()
    with np.errstate(all="ignore"):
        out = np.concatenate([eng.process(512) for _ in range(8)])
    assert np.isfinite(out).all() and all(np.isfinite(v).all() for v in eng.meters().values())
    del t.effects[:300]
    eng.rebuild(doc.project)
    out = np.concatenate([eng.process(512) for _ in range(20)])
    assert np.isfinite(out).all() and np.abs(out).max() > 0.01
    eng.shutdown()


def test_a_click_cant_expand_a_loop_without_end(monkeypatch):
    """The played notes were counted when a file opened, not when one more note came into an endlessly looped pattern."""
    from grooveborn.audio import engine
    from grooveborn.core.timeline import clip_notes

    doc = Document()
    t = doc.add_track(INSTRUMENT, "synth")
    clips = [doc.add_midi_clip(t.id, i * 10.0, 10.0, [Note(60, 0.0, 0.001)]) for i in range(3)]
    for c in clips:
        doc.project.patterns[c.pattern_id].length = 0.01  # a thousand repeats each
    monkeypatch.setattr(engine, "MAX_NOTES", 2500)
    eng = _engine(doc)
    assert len(eng.snapshot.plans[0].on) == 2500
    eng.shutdown()
    pattern = doc.project.patterns[clips[0].pattern_id]
    assert len(clip_notes(clips[0], pattern, most=70)) == 70
    pattern.length = 1e-6  # too short to be a loop
    assert len(clip_notes(clips[0], pattern)) == 1


@pytest.mark.parametrize("rate", [48000, 44100])
def test_nan_in_an_audio_file_never_reaches_the_sound_card(tmp_path, rate):
    """A float WAV can hold NaN and infinity; the browser's preview played them as they were."""
    import soundfile as sf

    frames = np.full((4800, 2), 0.25, np.float32)
    frames[100], frames[200, 1], frames[4799] = np.nan, -np.inf, np.inf
    sf.write(tmp_path / "x.wav", frames, rate, subtype="FLOAT")
    store = SampleStore(SR)
    data = store.load(str(tmp_path / "x.wav"))
    assert np.isfinite(data.frames).all() and np.isfinite(data.peaks).all() and abs(data.frames[2000, 0] - 0.25) < 1e-3
    eng = Engine(store, SR, 512, realtime=False)
    eng.preview(data.frames)
    assert np.isfinite(np.concatenate([eng.process(512) for _ in range(12)])).all()
    eng.shutdown()
