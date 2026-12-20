import numpy as np

from grooveborn.audio.effects import EFFECT_CLASSES
from grooveborn.audio.engine import Engine, render_offline
from grooveborn.audio.samples import SampleStore
from grooveborn.core.document import Document
from grooveborn.core.model import INSTRUMENT, Note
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
