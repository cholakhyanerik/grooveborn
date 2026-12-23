"""In-process mock CLAP and VST3 plug-ins written with ctypes, used to test the hosts.

They implement the plug-in side of the C ABI in Python, so the host code runs its
real ctypes calls against them (no compiled plug-ins are needed in CI).
"""

import ctypes as C
import struct

from grooveborn.audio.plugins import clap as CL
from grooveborn.audio.plugins import vst3 as V

# ==== CLAP ===========================================================================================
CLAP_PATH = "/mock/gain.clap"
CLAP_SYNTH_PATH = "/mock/synth.clap"


class _ClapMock:
    """One mock CLAP module: plug-in id 'mock.gain' (effect) or 'mock.synth' (instrument)."""

    def __init__(self, path: str, plugin_id: bytes, name: bytes, instrument: bool) -> None:
        self.path = path
        self.instrument = instrument
        self.gain = 1.0
        self.notes: dict[int, float] = {}
        self.activated = None
        self.processed = 0
        self.last_tempo = 0.0
        self.push_out = None  # (param id, value) to emit as an output event once
        self.resets = 0  # counted only: its notes go on, as in a plug-in that ignores the call
        self.groove = 0.0  # level of what it plays by itself while the transport runs
        self.duck = 1.0  # an effect's gain while the transport runs
        self.late = 0  # events that came at or after the end of their block
        self.audio_thread: dict[str, bool] = {}  # what the host said in the calls that belong to the audio thread
        self.alive = []
        feats = (C.c_char_p * 3)(b"instrument" if instrument else b"audio-effect", b"stereo", None)
        self.alive.append(feats)
        self.desc = CL.clap_plugin_descriptor(CL.clap_version(1, 2, 0), plugin_id, name, b"Mock Audio", b"", b"",
                                              b"", b"1.0.0", b"mock", C.cast(feats, C.POINTER(C.c_char_p)))
        P = CL.PlugP
        self._fns = dict(
            init=CL.FN(CL.BOOL, P)(lambda p: True),
            destroy=CL.FN(None, P)(lambda p: None),
            activate=CL.FN(CL.BOOL, P, C.c_double, C.c_uint32, C.c_uint32)(self._activate),
            deactivate=CL.FN(None, P)(lambda p: None),
            start=CL.FN(CL.BOOL, P)(lambda p: True),
            stop=CL.FN(None, P)(lambda p: self._note_thread("stop_processing")),
            reset=CL.FN(None, P)(self._reset),
            process=CL.FN(C.c_int32, P, C.POINTER(CL.clap_process))(self._process),
            get_ext=CL.FN(C.c_void_p, P, C.c_char_p)(self._get_ext),
            main=CL.FN(None, P)(lambda p: None),
        )
        f = self._fns
        self.plugin = CL.clap_plugin(C.pointer(self.desc), None, f["init"], f["destroy"], f["activate"],
                                     f["deactivate"], f["start"], f["stop"], f["reset"], f["process"],
                                     f["get_ext"], f["main"])
        self.params = CL.clap_plugin_params(
            CL.FN(C.c_uint32, P)(lambda p: 1),
            CL.FN(CL.BOOL, P, C.c_uint32, C.POINTER(CL.clap_param_info))(self._param_info),
            CL.FN(CL.BOOL, P, C.c_uint32, C.POINTER(C.c_double))(self._param_value),
            CL.FN(CL.BOOL, P, C.c_uint32, C.c_double, C.c_void_p, C.c_uint32)(self._value_to_text),
            CL.FN(CL.BOOL, P, C.c_uint32, C.c_char_p, C.POINTER(C.c_double))(lambda *a: False),
            CL.FN(None, P, C.POINTER(CL.clap_input_events), C.POINTER(CL.clap_output_events))(
                lambda *a: self._note_thread("flush")),
        )
        self.state = CL.clap_plugin_state(
            CL.FN(CL.BOOL, P, C.POINTER(CL.clap_ostream))(self._save),
            CL.FN(CL.BOOL, P, C.POINTER(CL.clap_istream))(self._load),
        )
        fac = CL.clap_plugin_factory(
            CL.FN(C.c_uint32, CL.FactP)(lambda f: 1),
            CL.FN(C.c_void_p, CL.FactP, C.c_uint32)(lambda f, i: C.addressof(self.desc)),
            CL.FN(C.c_void_p, CL.FactP, CL.HostP, C.c_char_p)(self._create),
        )
        self.factory = fac
        self.entry = CL.clap_plugin_entry(
            CL.clap_version(1, 2, 0), CL.FN(CL.BOOL, C.c_char_p)(lambda path: True), CL.FN(None)(lambda: None),
            CL.FN(C.c_void_p, C.c_char_p)(lambda fid: C.addressof(self.factory) if fid == b"clap.plugin-factory"
                                          else None),
        )
        self.host = None

    def _create(self, factory, host, pid):
        self.host = host
        return C.addressof(self.plugin)

    def _activate(self, p, sr, mn, mx):
        self.activated = (sr, mn, mx)
        return True

    def _note_thread(self, call: str) -> None:
        self.audio_thread[call] = CL._h_is_audio_thread(None)

    def _reset(self, p):
        self.resets += 1
        self._note_thread("reset")

    def _get_ext(self, p, ext):
        if ext == b"clap.params":
            return C.addressof(self.params)
        if ext == b"clap.state":
            return C.addressof(self.state)
        return None

    def _param_info(self, p, index, info):
        i = info.contents
        i.id, i.flags, i.cookie = 7, CL.PARAM_IS_AUTOMATABLE, None
        i.name, i.module = b"Gain", b""
        i.min_value, i.max_value, i.default_value = 0.0, 2.0, 1.0
        return True

    def _param_value(self, p, pid, out):
        out[0] = self.gain
        return True

    def _value_to_text(self, p, pid, value, buf, size):
        txt = f"{value * 100:.0f} %".encode()
        C.memmove(buf, txt + b"\0", min(size, len(txt) + 1))
        return True

    def _save(self, p, stream):
        data = struct.pack("<d", self.gain)
        s = stream.contents
        return s.write(stream, data, len(data)) == len(data)

    def _load(self, p, stream):
        buf = C.create_string_buffer(8)
        s = stream.contents
        if s.read(stream, buf, 8) != 8:
            return False
        self.gain = struct.unpack("<d", buf.raw)[0]
        return True

    def _process(self, p, proc):
        pr = proc.contents
        n = pr.frames_count
        ev = pr.in_events.contents
        events = []
        for i in range(ev.size(pr.in_events)):
            h = C.cast(ev.get(pr.in_events, i), C.POINTER(CL.clap_event_header)).contents
            events.append(h)
            self.late += h.time >= n
            if h.type == CL.EVENT_PARAM_VALUE:
                pv = C.cast(C.pointer(h), C.POINTER(CL.clap_event_param_value)).contents
                if pv.param_id == 7:
                    self.gain = pv.value
            elif h.type == CL.EVENT_NOTE_ON:
                ne = C.cast(C.pointer(h), C.POINTER(CL.clap_event_note)).contents
                self.notes[ne.key] = ne.velocity
            elif h.type == CL.EVENT_NOTE_OFF:
                ne = C.cast(C.pointer(h), C.POINTER(CL.clap_event_note)).contents
                self.notes.pop(ne.key, None)
        groove, duck = 0.0, 1.0
        if pr.transport:
            self.last_tempo = pr.transport.contents.tempo
            if pr.transport.contents.flags & 1 << 4:  # CLAP_TRANSPORT_IS_PLAYING
                groove, duck = self.groove, self.duck
        out = pr.audio_outputs[0]
        level = sum(self.notes.values()) + groove
        for ch in range(out.channel_count):
            o = out.data32[ch]
            if self.instrument:
                for i in range(n):
                    o[i] = level * self.gain
            else:
                inp = pr.audio_inputs[0].data32[ch]
                for i in range(n):
                    o[i] = inp[i] * self.gain * duck
        if self.push_out is not None:
            pid, v = self.push_out
            self.push_out = None
            e = CL.clap_event_param_value(CL.clap_event_header(C.sizeof(CL.clap_event_param_value), 0, 0,
                                                               CL.EVENT_PARAM_VALUE, 0), pid, None, -1, -1, -1, -1, v)
            oe = pr.out_events.contents
            oe.try_push(pr.out_events, C.cast(C.pointer(e), C.POINTER(CL.clap_event_header)))
        self.processed += 1
        return 1  # CLAP_PROCESS_CONTINUE


def install_clap_mocks() -> dict[str, _ClapMock]:
    mocks = {CLAP_PATH: _ClapMock(CLAP_PATH, b"mock.gain", b"Mock Gain", False),
             CLAP_SYNTH_PATH: _ClapMock(CLAP_SYNTH_PATH, b"mock.synth", b"Mock Synth", True)}
    for path, m in mocks.items():
        CL.TEST_ENTRIES[path] = m.entry
        CL._MODULES.pop(path, None)
    return mocks


# ==== VST3 ===========================================================================================
VST3_PATH = "/mock/gain.vst3"
CID = bytes(range(1, 17))
OK = V.OK


class _Face(V.PyCom):
    def __init__(self, group: dict, iids: list[bytes], methods: list) -> None:
        self.group = group
        super().__init__(iids, methods)
        for i in iids:
            group[bytes(i)] = self

    def _qi(self, this, iid_ptr, out):
        face = self.group.get(bytes(C.string_at(iid_ptr, 16)))
        if face is None:
            out[0] = None
            return V.NO_INTERFACE
        out[0] = face.ptr
        return OK


class Vst3Mock:
    """Single-component VST3 effect: stereo gain with one parameter (id 3, normalised 0..1 -> gain 0..2)."""

    def __init__(self) -> None:
        self.gain_norm = 0.5
        self.handler = None
        self.active = False
        self.processing = False
        self.stops = 0  # setProcessing(false): where a VST3 plug-in clears its buffers
        self.tempo = 0.0
        self.events_seen = 0
        g: dict = {}
        I32, U32, VP, D = C.c_int32, C.c_uint32, C.c_void_p, C.c_double
        self.component = _Face(g, [V.IID_IComponent, V.IID_IPluginBase, V.IID_FUnknown], [
            (I32, [VP], lambda t, ctx: OK),  # initialize
            (I32, [], lambda t: OK),  # terminate
            (I32, [VP], lambda t, cid: V.NOT_IMPLEMENTED),  # getControllerClassId (single component)
            (I32, [I32], lambda t, m: OK),
            (I32, [I32, I32], self._bus_count),
            (I32, [I32, I32, I32, C.POINTER(V.BusInfo)], self._bus_info),
            (I32, [VP, VP], lambda t, a, b: V.NOT_IMPLEMENTED),
            (I32, [I32, I32, I32, C.c_uint8], lambda t, *a: OK),
            (I32, [C.c_uint8], self._set_active),
            (I32, [VP], self._set_state),
            (I32, [VP], self._get_state),
        ])
        self.processor = _Face(g, [V.IID_IAudioProcessor], [
            (I32, [VP, I32, VP, I32], lambda t, *a: OK),
            (I32, [I32, I32, C.POINTER(C.c_uint64)], self._get_arr),
            (I32, [I32], lambda t, s: OK if s == V.K_SAMPLE32 else 1),
            (U32, [], lambda t: 64),  # latency
            (I32, [C.POINTER(V.ProcessSetup)], self._setup),
            (I32, [C.c_uint8], self._set_processing),
            (I32, [C.POINTER(V.ProcessData)], self._process),
            (U32, [], lambda t: 0),
        ])
        self.controller = _Face(g, [V.IID_IEditController], [
            (I32, [VP], lambda t, ctx: OK),
            (I32, [], lambda t: OK),
            (I32, [VP], self._set_state),  # setComponentState
            (I32, [VP], lambda t, s: OK),
            (I32, [VP], lambda t, s: OK),
            (I32, [], lambda t: 1),
            (I32, [I32, C.POINTER(V.ParameterInfo)], self._param_info),
            (I32, [U32, D, VP], self._param_string),
            (I32, [U32, VP, C.POINTER(D)], lambda t, *a: V.NOT_IMPLEMENTED),
            (D, [U32, D], lambda t, pid, v: v * 2.0),
            (D, [U32, D], lambda t, pid, v: v / 2.0),
            (D, [U32], lambda t, pid: self.gain_norm),
            (I32, [U32, D], self._set_norm),
            (I32, [VP], self._set_handler),
            (VP, [C.c_char_p], lambda t, name: None),  # no editor
        ])
        fg: dict = {}
        self.factory = _Face(fg, [V.IID_IPluginFactory, V.IID_IPluginFactory2, V.IID_FUnknown], [
            (I32, [C.POINTER(V.PFactoryInfo)], self._factory_info),
            (I32, [], lambda t: 1),
            (I32, [I32, C.POINTER(V.PClassInfo)], self._class_info),
            (I32, [VP, VP, C.POINTER(VP)], self._create),
            (I32, [I32, C.POINTER(V.PClassInfo2)], self._class_info2),
        ])

    # factory
    def _factory_info(self, t, info):
        i = info.contents
        i.vendor, i.url, i.email, i.flags = b"Mock Audio", b"", b"", 0
        return OK

    def _class_info(self, t, index, info):
        i = info.contents
        C.memmove(i.cid, CID, 16)
        i.cardinality, i.category, i.name = 0x7FFFFFFF, b"Audio Module Class", b"Mock VST3 Gain"
        return OK

    def _class_info2(self, t, index, info):
        i = info.contents
        C.memmove(i.cid, CID, 16)
        i.cardinality, i.category, i.name = 0x7FFFFFFF, b"Audio Module Class", b"Mock VST3 Gain"
        i.classFlags, i.subCategories, i.vendor, i.version, i.sdkVersion = 0, b"Fx|Dynamics", b"Mock Audio", \
            b"1.0.0", b"VST 3.8.0"
        return OK

    def _create(self, t, cid, iid, out):
        if C.string_at(cid, 16) != CID:
            out[0] = None
            return V.INVALID_ARG
        face = self.component.group.get(bytes(C.string_at(iid, 16)))
        out[0] = face.ptr if face else None
        return OK if face else V.NO_INTERFACE

    # component
    def _bus_count(self, t, media, direction):
        return 1 if media == V.K_AUDIO else 0

    def _bus_info(self, t, media, direction, index, info):
        i = info.contents
        i.mediaType, i.direction, i.channelCount, i.busType, i.flags = media, direction, 2, 0, 1
        return OK

    def _get_arr(self, t, direction, index, arr):
        arr[0] = V.K_STEREO
        return OK

    def _set_active(self, t, state):
        self.active = bool(state)
        return OK

    def _set_state(self, t, stream):
        buf = C.create_string_buffer(8)
        n = C.c_int32(0)
        V.vcall(stream, 3, C.c_int32, (C.c_void_p, C.addressof(buf)), (C.c_int32, 8),
                (C.POINTER(C.c_int32), C.byref(n)))
        if n.value == 8:
            self.gain_norm = struct.unpack("<d", buf.raw)[0]
        return OK

    def _get_state(self, t, stream):
        data = C.create_string_buffer(struct.pack("<d", self.gain_norm), 8)
        n = C.c_int32(0)
        V.vcall(stream, 4, C.c_int32, (C.c_void_p, C.addressof(data)), (C.c_int32, 8),
                (C.POINTER(C.c_int32), C.byref(n)))
        return OK

    # processor
    def _setup(self, t, setup):
        self.setup = (setup.contents.processMode, setup.contents.maxSamplesPerBlock, setup.contents.sampleRate)
        return OK

    def _set_processing(self, t, state):
        self.processing = bool(state)
        self.stops += not state
        return OK

    def _process(self, t, data):
        d = data.contents
        if d.inputParameterChanges:
            pc = d.inputParameterChanges
            for qi in range(V.vcall(pc, 3, C.c_int32)):
                q = V.vcall(pc, 4, C.c_void_p, (C.c_int32, qi))
                if V.vcall(q, 3, C.c_uint32) == 3:
                    cnt = V.vcall(q, 4, C.c_int32)
                    off, val = C.c_int32(), C.c_double()
                    V.vcall(q, 5, C.c_int32, (C.c_int32, cnt - 1), (C.POINTER(C.c_int32), C.byref(off)),
                            (C.POINTER(C.c_double), C.byref(val)))
                    self.gain_norm = val.value
        if d.inputEvents:
            self.events_seen += V.vcall(d.inputEvents, 3, C.c_int32)
        if d.processContext:
            self.tempo = d.processContext.contents.tempo
        g = self.gain_norm * 2.0
        n = d.numSamples
        for ch in range(2):
            src = d.inputs[0].channelBuffers32[ch]
            dst = d.outputs[0].channelBuffers32[ch]
            for i in range(n):
                dst[i] = src[i] * g
        return OK

    # controller
    def _param_info(self, t, index, info):
        i = info.contents
        i.id = 3
        V._w("Gain", i.title)
        V._w("Gain", i.shortTitle)
        V._w("dB", i.units)
        i.stepCount, i.defaultNormalizedValue, i.unitId, i.flags = 0, 0.5, 0, V.PARAM_CAN_AUTOMATE
        return OK

    def _param_string(self, t, pid, value, buf):
        V._w(f"x{value * 2:.2f}", (C.c_uint16 * 128).from_address(buf))
        return OK

    def _set_norm(self, t, pid, value):
        self.gain_norm = value
        return OK

    def _set_handler(self, t, handler):
        self.handler = handler
        return OK


def install_vst3_mock() -> Vst3Mock:
    m = Vst3Mock()
    V.TEST_FACTORIES[VST3_PATH] = m.factory.ptr
    return m
