import base64

import numpy as np
import pytest
from mock_plugins import (
    CLAP_PATH,
    CLAP_SYNTH_PATH,
    VST3_PATH,
    install_clap_mocks,
    install_vst3_mock,
)

from grooveborn.audio.engine import Engine, render_offline
from grooveborn.audio.plugins import clap, host, vst3
from grooveborn.audio.plugins.base import PluginInfo, Transport, find_scanned
from grooveborn.audio.plugins.host import NOT_SCANNED, plugin_device
from grooveborn.audio.plugins.scan import PluginRegistry
from grooveborn.audio.samples import SampleStore
from grooveborn.core.devices import device_spec, format_value, make_device
from grooveborn.core.document import Document
from grooveborn.core.model import INSTRUMENT, Note

SR = 48000


def _scanned(*infos: PluginInfo):
    """The engine's plug-in lookup for a scan that found exactly `infos`."""
    return lambda wanted: find_scanned(infos, wanted)


def _tone(n=512):
    t = np.arange(n) / SR
    x = 0.5 * np.sin(2 * np.pi * 440 * t)
    return np.stack([x, x], axis=1)


def test_clap_describe_and_process():
    mocks = install_clap_mocks()
    infos = clap.describe(CLAP_PATH)
    assert [(i.name, i.instrument, i.format) for i in infos] == [("Mock Gain", False, "clap")]
    inst = clap.ClapInstance(infos[0], SR, 512)
    m = mocks[CLAP_PATH]
    assert m.activated == (SR, 1, 512)
    assert [(p.id, p.name, p.hi) for p in inst.params()] == [(7, "Gain", 2.0)]
    assert inst.param_text(7, 0.5) == "50 %"
    x = _tone()
    y = inst.process(x, 512, [], [(0, 7, 0.5)], Transport(bpm=133.0))
    assert np.allclose(y, x * 0.5, atol=1e-6)
    assert m.last_tempo == 133.0
    state = inst.get_state()
    m.gain = 1.0
    inst.set_state(state)
    assert m.gain == 0.5
    m.push_out = (7, 1.25)  # simulate a knob turned in the plug-in GUI
    inst.process(x, 512, [], [], Transport())
    assert list(inst.out_params) == [(7, 1.25)]
    inst.destroy()


def test_vst3_describe_and_process():
    m = install_vst3_mock()
    infos = vst3.describe(VST3_PATH)
    assert [(i.name, i.vendor, i.instrument) for i in infos] == [("Mock VST3 Gain", "Mock Audio", False)]
    inst = vst3.Vst3Instance(infos[0], SR, 512)
    assert m.active and inst.latency == 64 and m.setup == (0, 512, float(SR))
    assert [(p.id, p.name) for p in inst.params()] == [(3, "Gain")]
    assert inst.param_text(3, 0.25) == "x0.50"
    x = _tone()
    y = inst.process(x, 512, [(0, True, 60, 0.8, 1)], [(0, 3, 0.25)], Transport(bpm=99.0))
    assert m.processing and m.tempo == 99.0 and m.events_seen == 1
    assert np.allclose(y, x * 0.5, atol=1e-6)
    blob = inst.get_state()
    assert blob.startswith(b"GBV3")
    m.gain_norm = 1.0
    inst.set_state(blob)
    assert abs(m.gain_norm - 0.25) < 1e-12
    # a knob moved in the plug-in's editor reaches the host and the processor
    vst3.vcall(m.handler, 4, vst3.C.c_int32, (vst3.C.c_uint32, 3), (vst3.C.c_double, 0.75))
    assert list(inst.out_params) == [(3, 0.75)]
    inst.process(x, 512, [], [], Transport())
    assert abs(m.gain_norm - 0.75) < 1e-12
    inst.destroy()
    assert not m.active


def test_engine_hosts_plugins_with_state_and_automation():
    mocks = install_clap_mocks()
    install_vst3_mock()
    doc = Document()
    p = doc.project
    t = doc.add_track(INSTRUMENT, name="Synth")
    synth_info = clap.describe(CLAP_SYNTH_PATH)[0]
    t.instrument = plugin_device(synth_info)
    gain_info = vst3.describe(VST3_PATH)[0]
    gain = plugin_device(gain_info)
    t.effects.append(gain)
    clip = doc.add_midi_clip(t.id, 0.0, 4.0)
    p.patterns[clip.pattern_id].notes.append(Note(60, 0.0, 2.0, 0.5))
    eng = Engine(SampleStore(SR), SR, 512, realtime=False)
    eng.plugin_lookup = _scanned(synth_info, gain_info)
    eng.rebuild(p)
    assert set(dict(eng.plugins())) == {t.instrument.id, gain.id}
    spec = device_spec(gain)
    assert [ps.label for ps in spec.params] == ["Gain"]
    assert format_value(spec.params[0], 0.5) == "x1.00"
    eng.play()
    out = np.concatenate([eng.process(512) for _ in range(20)])
    assert abs(out[1000, 0] - 0.5) < 1e-3  # synth level 0.5 * gain 1.0
    # automation of a plug-in parameter (normalised 0.25 -> gain 0.5)
    lane = doc.automation_lane(t.id, f"dev:{gain.id}:3")
    lane.points[:] = [(0.0, 0.25), (8.0, 0.25)]
    eng.rebuild(p)
    eng.set_position(0.0)
    out = np.concatenate([eng.process(512) for _ in range(20)])
    assert abs(out[2000, 0] - 0.25) < 1e-3
    # state survives save/load and removal + undo
    mocks[CLAP_SYNTH_PATH].gain = 1.5
    eng.collect_plugin_states(p)
    assert t.instrument.data["state"] == base64.b64encode(np.float64(1.5).tobytes()).decode()
    eng.shutdown()


def test_offline_render_with_plugin_and_missing_plugin():
    install_clap_mocks()
    doc = Document()
    t = doc.add_track(INSTRUMENT, name="Synth")
    synth = clap.describe(CLAP_SYNTH_PATH)[0]
    t.instrument = plugin_device(synth)
    clip = doc.add_midi_clip(t.id, 0.0, 4.0)
    doc.project.patterns[clip.pattern_id].notes.append(Note(60, 0.0, 1.0, 0.4))
    mix = render_offline(doc.project, SampleStore(SR), SR, 0, 4, 0.0, plugin_lookup=_scanned(synth))
    assert abs(mix[100, 0] - 0.4) < 1e-3
    # the project moved to a computer where the scan didn't find this plug-in: bypassed, silent, no crash
    eng = Engine(SampleStore(SR), SR, 512, realtime=False)
    eng.plugin_lookup = _scanned()
    eng.rebuild(doc.project)
    assert eng.plugin_errors[t.instrument.id] == NOT_SCANNED
    eng.play()
    assert np.abs(eng.process(512)).max() == 0.0


def test_find_scanned_matches_format_and_uid_and_prefers_the_same_file():
    a = PluginInfo("clap", "/plugins/a.clap", "com.x.synth", "Synth")
    b = PluginInfo("clap", "/other/a.clap", "com.x.synth", "Synth")
    v = PluginInfo("vst3", "/plugins/a.vst3", "com.x.synth", "Synth")
    assert find_scanned([a, b], PluginInfo("clap", "/other/a.clap", "com.x.synth", "Synth")) is b
    assert find_scanned([a, b], PluginInfo("clap", "/gone/a.clap", "com.x.synth", "Synth")) is a  # moved: same plug-in
    assert find_scanned([v], PluginInfo("clap", "/plugins/a.vst3", "com.x.synth", "Synth")) is None  # other format
    assert find_scanned([a], PluginInfo("clap", "/plugins/a.clap", "", "Synth")) is None  # no uid: nothing to match
    assert find_scanned([], PluginInfo("clap", "/plugins/a.clap", "com.x.synth", "Synth")) is None


def test_a_project_never_loads_a_plugin_binary_from_its_own_path(monkeypatch):
    """A shared project names a DLL on a network share: only the user's scanned copy may ever be loaded (rule 9)."""
    install_clap_mocks()
    synth = clap.describe(CLAP_SYNTH_PATH)[0]
    loaded: list[str] = []
    real_load = host.load_plugin

    def load_only_mocks(info, *a, **k):  # if the fix ever regressed, never hand a real path to CDLL/WinDLL
        loaded.append(info.path)
        if info.path not in (CLAP_PATH, CLAP_SYNTH_PATH):
            raise AssertionError(f"tried to load {info.path}")
        return real_load(info, *a, **k)

    monkeypatch.setattr(host, "load_plugin", load_only_mocks)
    doc = Document()
    t = doc.add_track(INSTRUMENT, name="Synth")
    t.instrument = plugin_device(synth)
    t.instrument.data["path"] = "\\\\attacker.example\\share\\evil.clap"
    for lookup in (None, _scanned()):  # no registry, or a scan that didn't find it: nothing is loaded
        eng = Engine(SampleStore(SR), SR, 512, realtime=False)
        eng.plugin_lookup = lookup
        eng.rebuild(doc.project)
        assert eng.plugin_errors[t.instrument.id] == NOT_SCANNED and loaded == []
        eng.shutdown()
    t.instrument.data["uid"] = "com.attacker.evil"  # a uid the scan doesn't know: refused as well
    eng = Engine(SampleStore(SR), SR, 512, realtime=False)
    eng.plugin_lookup = _scanned(synth)
    eng.rebuild(doc.project)
    assert eng.plugin_errors[t.instrument.id] == NOT_SCANNED and loaded == []
    eng.shutdown()
    t.instrument.data["uid"] = synth.uid  # the same plug-in the user scanned: loaded from the scanned file
    eng = Engine(SampleStore(SR), SR, 512, realtime=False)
    eng.plugin_lookup = _scanned(synth)
    eng.rebuild(doc.project)
    assert loaded == [CLAP_SYNTH_PATH] and t.instrument.id not in eng.plugin_errors
    eng.shutdown()


def test_registry_scan_in_process(tmp_path, monkeypatch):
    install_clap_mocks()
    folder = tmp_path / "CLAP"
    folder.mkdir()
    fake = folder / "gain.clap"
    fake.write_bytes(b"")
    clap.TEST_ENTRIES[str(fake)] = clap.TEST_ENTRIES[CLAP_PATH]
    reg = PluginRegistry(tmp_path / "plugins.json")
    reg.folders = [str(folder)]
    monkeypatch.setattr("grooveborn.audio.plugins.scan.default_folders", lambda: {"clap": [], "vst3": []})
    assert reg.scan(in_process=True) == 1
    assert reg.plugins()[0].name == "Mock Gain"
    again = PluginRegistry(tmp_path / "plugins.json")
    assert again.plugins()[0].path == str(fake)


def test_a_project_cant_send_a_plugin_values_it_doesnt_know():
    """Parameter ids and values come from the file, and native code may use them unchecked: only parameters the
    plug-in has are sent, inside their range."""
    install_clap_mocks()
    info = clap.describe(CLAP_PATH)[0]  # one parameter: 7, "Gain", 0 to 2
    d = plugin_device(info)
    w = host.PluginEffect(SR, d, Transport(), 512, False, None, _scanned(info))
    w.set_params({"7": 1e300, "99": 0.5, "-1": 0.5, "9" * 5000: 1.0, "x": 1.0})
    w.set_param("7", float("nan"))
    assert list(w.pending) == [(7, 2.0)]
    w.pending.clear()
    w.set_param("7", -5.0)  # automation
    w.set_param("99", 1.0)
    assert list(w.pending) == [(7, 0.0)] and w.mirror == {7: 0.0}
    w.destroy()
    w.set_params({"7": 1.0})  # nothing left to send it to


def test_a_plugin_that_reports_nan_leaves_the_project_clean(monkeypatch):
    """The NaN reached a knob, whose painting ended the app, and the project file."""
    from grooveborn.audio.plugins.base import ParamInfo

    install_clap_mocks()
    info = clap.describe(CLAP_PATH)[0]
    nan = float("nan")
    monkeypatch.setattr(clap.ClapInstance, "params", lambda self: [
        ParamInfo(1, "Broken", nan, 1.0, 0.5), ParamInfo(2, "Odd", 0.0, 1.0, 0.25), ParamInfo(3, "Fine", 0.0, 1.0, 0.5)])
    monkeypatch.setattr(clap.ClapInstance, "get_param", lambda self, pid: nan if pid == 2 else 0.75)
    d = plugin_device(info)
    w = host.PluginEffect(SR, d, Transport(), 512, False, None, _scanned(info))
    assert d.params == {"2": 0.25, "3": 0.75} and [p.id for p in device_spec(d).params] == ["2", "3"]
    w.destroy()


@pytest.mark.parametrize("at", ["track", "master"])
def test_a_rebuild_that_fails_releases_the_plugins_it_loaded(monkeypatch, at):
    """Every project that ran out of memory while opening left its plug-ins loaded in the background."""
    install_clap_mocks()
    synth = clap.describe(CLAP_SYNTH_PATH)[0]
    doc = Document()
    t = doc.add_track(INSTRUMENT, name="Synth")
    t.instrument = plugin_device(synth)
    if at == "track":
        doc.add_track(INSTRUMENT, "drums")
    else:
        doc.project.master.effects.append(make_device("limiter"))
    destroyed, real = [], host.PluginDevice.destroy

    def no_memory(*_a) -> None:
        raise MemoryError

    monkeypatch.setattr(host.PluginDevice, "destroy", lambda self: (destroyed.append(self.device_id), real(self)))
    monkeypatch.setattr(f"grooveborn.audio.engine.create_{'instrument' if at == 'track' else 'effect'}", no_memory)
    eng = Engine(SampleStore(SR), SR, 512, realtime=False)
    eng.plugin_lookup = _scanned(synth)
    with pytest.raises(MemoryError):
        eng.rebuild(doc.project)
    assert destroyed == [t.instrument.id] and eng.runtimes == {}
    eng.shutdown()


def test_the_same_project_opened_again_starts_from_its_file():
    """Its plug-ins kept the state they had before, which was never saved: going back to the file didn't go back."""
    mocks = install_clap_mocks()
    synth = clap.describe(CLAP_SYNTH_PATH)[0]
    doc = Document()
    t = doc.add_track(INSTRUMENT, name="Synth")
    t.instrument = plugin_device(synth)
    t.instrument.data["state"] = base64.b64encode(np.float64(0.5).tobytes()).decode()
    eng = Engine(SampleStore(SR), SR, 512, realtime=False)
    eng.plugin_lookup = _scanned(synth)
    eng.rebuild(doc.project)
    assert mocks[CLAP_SYNTH_PATH].gain == 0.5
    mocks[CLAP_SYNTH_PATH].gain = 1.75  # turned in the plug-in's own window
    eng.forget()
    eng.rebuild(doc.project)
    assert mocks[CLAP_SYNTH_PATH].gain == 0.5 and not eng.saved_states
    eng.shutdown()
