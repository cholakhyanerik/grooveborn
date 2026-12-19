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
