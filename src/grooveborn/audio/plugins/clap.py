"""CLAP plug-in host (ctypes, no compiled code). Layouts follow the CLAP 1.2 headers.

Supports: audio effects and instruments, note on/off, parameter values and
automation, parameter changes coming from the plug-in GUI, state save/load,
embedded editor windows (win32 / cocoa / x11) and latency reporting.
"""

import ctypes as C
import math
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from grooveborn import APP_NAME, REPO_URL, __version__
from grooveborn.audio.plugins.base import (
    ParamInfo,
    PluginError,
    PluginInfo,
    PluginInstance,
    Transport,
    mac_bundle_binary,
)

FN = C.CFUNCTYPE
BOOL = C.c_bool


class clap_version(C.Structure):
    _fields_ = [("major", C.c_uint32), ("minor", C.c_uint32), ("revision", C.c_uint32)]


class clap_event_header(C.Structure):
    _fields_ = [("size", C.c_uint32), ("time", C.c_uint32), ("space_id", C.c_uint16), ("type", C.c_uint16),
                ("flags", C.c_uint32)]


class clap_event_note(C.Structure):
    _fields_ = [("header", clap_event_header), ("note_id", C.c_int32), ("port_index", C.c_int16),
                ("channel", C.c_int16), ("key", C.c_int16), ("velocity", C.c_double)]


class clap_event_param_value(C.Structure):
    _fields_ = [("header", clap_event_header), ("param_id", C.c_uint32), ("cookie", C.c_void_p),
                ("note_id", C.c_int32), ("port_index", C.c_int16), ("channel", C.c_int16), ("key", C.c_int16),
                ("value", C.c_double)]


class clap_event_transport(C.Structure):
    _fields_ = [("header", clap_event_header), ("flags", C.c_uint32), ("song_pos_beats", C.c_int64),
                ("song_pos_seconds", C.c_int64), ("tempo", C.c_double), ("tempo_inc", C.c_double),
                ("loop_start_beats", C.c_int64), ("loop_end_beats", C.c_int64),
                ("loop_start_seconds", C.c_int64), ("loop_end_seconds", C.c_int64), ("bar_start", C.c_int64),
                ("bar_number", C.c_int32), ("tsig_num", C.c_uint16), ("tsig_denom", C.c_uint16)]


class clap_input_events(C.Structure):
    pass


class clap_output_events(C.Structure):
    pass


IN_SIZE = FN(C.c_uint32, C.POINTER(clap_input_events))
IN_GET = FN(C.c_void_p, C.POINTER(clap_input_events), C.c_uint32)  # const clap_event_header_t*
OUT_PUSH = FN(BOOL, C.POINTER(clap_output_events), C.POINTER(clap_event_header))
clap_input_events._fields_ = [("ctx", C.c_void_p), ("size", IN_SIZE), ("get", IN_GET)]
clap_output_events._fields_ = [("ctx", C.c_void_p), ("try_push", OUT_PUSH)]


class clap_audio_buffer(C.Structure):
    _fields_ = [("data32", C.POINTER(C.POINTER(C.c_float))), ("data64", C.POINTER(C.POINTER(C.c_double))),
                ("channel_count", C.c_uint32), ("latency", C.c_uint32), ("constant_mask", C.c_uint64)]


class clap_process(C.Structure):
    _fields_ = [("steady_time", C.c_int64), ("frames_count", C.c_uint32),
                ("transport", C.POINTER(clap_event_transport)),
                ("audio_inputs", C.POINTER(clap_audio_buffer)), ("audio_outputs", C.POINTER(clap_audio_buffer)),
                ("audio_inputs_count", C.c_uint32), ("audio_outputs_count", C.c_uint32),
                ("in_events", C.POINTER(clap_input_events)), ("out_events", C.POINTER(clap_output_events))]


class clap_plugin_descriptor(C.Structure):
    _fields_ = [("clap_version", clap_version), ("id", C.c_char_p), ("name", C.c_char_p), ("vendor", C.c_char_p),
                ("url", C.c_char_p), ("manual_url", C.c_char_p), ("support_url", C.c_char_p),
                ("version", C.c_char_p), ("description", C.c_char_p), ("features", C.POINTER(C.c_char_p))]


class clap_host(C.Structure):
    pass


class clap_plugin(C.Structure):
    pass


HostP = C.POINTER(clap_host)
PlugP = C.POINTER(clap_plugin)
clap_host._fields_ = [("clap_version", clap_version), ("host_data", C.c_void_p), ("name", C.c_char_p),
                      ("vendor", C.c_char_p), ("url", C.c_char_p), ("version", C.c_char_p),
                      ("get_extension", FN(C.c_void_p, HostP, C.c_char_p)),
                      ("request_restart", FN(None, HostP)), ("request_process", FN(None, HostP)),
                      ("request_callback", FN(None, HostP))]
clap_plugin._fields_ = [("desc", C.POINTER(clap_plugin_descriptor)), ("plugin_data", C.c_void_p),
                        ("init", FN(BOOL, PlugP)), ("destroy", FN(None, PlugP)),
                        ("activate", FN(BOOL, PlugP, C.c_double, C.c_uint32, C.c_uint32)),
                        ("deactivate", FN(None, PlugP)), ("start_processing", FN(BOOL, PlugP)),
                        ("stop_processing", FN(None, PlugP)), ("reset", FN(None, PlugP)),
                        ("process", FN(C.c_int32, PlugP, C.POINTER(clap_process))),
                        ("get_extension", FN(C.c_void_p, PlugP, C.c_char_p)),
                        ("on_main_thread", FN(None, PlugP))]


class clap_plugin_factory(C.Structure):
    pass


FactP = C.POINTER(clap_plugin_factory)
clap_plugin_factory._fields_ = [("get_plugin_count", FN(C.c_uint32, FactP)),
                                ("get_plugin_descriptor", FN(C.c_void_p, FactP, C.c_uint32)),
                                ("create_plugin", FN(C.c_void_p, FactP, HostP, C.c_char_p))]


class clap_plugin_entry(C.Structure):
    _fields_ = [("clap_version", clap_version), ("init", FN(BOOL, C.c_char_p)), ("deinit", FN(None)),
                ("get_factory", FN(C.c_void_p, C.c_char_p))]


class clap_param_info(C.Structure):
    _fields_ = [("id", C.c_uint32), ("flags", C.c_uint32), ("cookie", C.c_void_p), ("name", C.c_char * 256),
                ("module", C.c_char * 1024), ("min_value", C.c_double), ("max_value", C.c_double),
                ("default_value", C.c_double)]


class clap_plugin_params(C.Structure):
    _fields_ = [("count", FN(C.c_uint32, PlugP)),
                ("get_info", FN(BOOL, PlugP, C.c_uint32, C.POINTER(clap_param_info))),
                ("get_value", FN(BOOL, PlugP, C.c_uint32, C.POINTER(C.c_double))),
                ("value_to_text", FN(BOOL, PlugP, C.c_uint32, C.c_double, C.c_void_p, C.c_uint32)),
                ("text_to_value", FN(BOOL, PlugP, C.c_uint32, C.c_char_p, C.POINTER(C.c_double))),
                ("flush", FN(None, PlugP, C.POINTER(clap_input_events), C.POINTER(clap_output_events)))]


class clap_istream(C.Structure):
    pass


class clap_ostream(C.Structure):
    pass


clap_istream._fields_ = [("ctx", C.c_void_p), ("read", FN(C.c_int64, C.POINTER(clap_istream), C.c_void_p, C.c_uint64))]
clap_ostream._fields_ = [("ctx", C.c_void_p), ("write", FN(C.c_int64, C.POINTER(clap_ostream), C.c_void_p, C.c_uint64))]


class clap_plugin_state(C.Structure):
    _fields_ = [("save", FN(BOOL, PlugP, C.POINTER(clap_ostream))),
                ("load", FN(BOOL, PlugP, C.POINTER(clap_istream)))]


class clap_window(C.Structure):
    _fields_ = [("api", C.c_char_p), ("handle", C.c_void_p)]  # union of pointer-sized handles


class clap_plugin_gui(C.Structure):
    _fields_ = [("is_api_supported", FN(BOOL, PlugP, C.c_char_p, BOOL)),
                ("get_preferred_api", FN(BOOL, PlugP, C.POINTER(C.c_char_p), C.POINTER(BOOL))),
                ("create", FN(BOOL, PlugP, C.c_char_p, BOOL)), ("destroy", FN(None, PlugP)),
                ("set_scale", FN(BOOL, PlugP, C.c_double)),
                ("get_size", FN(BOOL, PlugP, C.POINTER(C.c_uint32), C.POINTER(C.c_uint32))),
                ("can_resize", FN(BOOL, PlugP)), ("get_resize_hints", FN(BOOL, PlugP, C.c_void_p)),
                ("adjust_size", FN(BOOL, PlugP, C.POINTER(C.c_uint32), C.POINTER(C.c_uint32))),
                ("set_size", FN(BOOL, PlugP, C.c_uint32, C.c_uint32)),
                ("set_parent", FN(BOOL, PlugP, C.POINTER(clap_window))),
                ("set_transient", FN(BOOL, PlugP, C.POINTER(clap_window))),
                ("suggest_title", FN(None, PlugP, C.c_char_p)), ("show", FN(BOOL, PlugP)), ("hide", FN(BOOL, PlugP))]


class clap_audio_port_info(C.Structure):
    _fields_ = [("id", C.c_uint32), ("name", C.c_char * 256), ("flags", C.c_uint32), ("channel_count", C.c_uint32),
                ("port_type", C.c_char_p), ("in_place_pair", C.c_uint32)]


class clap_plugin_audio_ports(C.Structure):
    _fields_ = [("count", FN(C.c_uint32, PlugP, BOOL)),
                ("get", FN(BOOL, PlugP, C.c_uint32, BOOL, C.POINTER(clap_audio_port_info)))]


class clap_plugin_latency(C.Structure):
    _fields_ = [("get", FN(C.c_uint32, PlugP))]


# ---- host side -----------------------------------------------------------------------------
EVENT_NOTE_ON, EVENT_NOTE_OFF, EVENT_PARAM_VALUE = 0, 1, 5
TRANSPORT_FLAGS = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3)
PARAM_IS_STEPPED, PARAM_IS_HIDDEN, PARAM_IS_READONLY, PARAM_IS_AUTOMATABLE = 1, 4, 8, 32
FIXED = 1 << 31
_MAIN_THREAD = threading.get_ident()
_INSTANCES: dict[int, ClapInstance] = {}
_tls = threading.local()


def _inst(ctx) -> ClapInstance | None:
    return _INSTANCES.get(ctx or 0)


@contextmanager
def _audio_thread():
    """For calls that belong to the audio thread. Any thread may play its part, one at a time (the instance's lock);
    a plug-in that hears "no" from `_h_is_audio_thread` may end the app."""
    _tls.audio = True
    try:
        yield
    finally:
        _tls.audio = False


@FN(None, C.c_void_p, C.c_uint32)
def _h_params_rescan(host, flags):  # noqa: ARG001
    pass


@FN(None, C.c_void_p, C.c_uint32, C.c_uint32)
def _h_params_clear(host, pid, flags):  # noqa: ARG001
    pass


@FN(None, HostP)
def _h_request_flush(host):
    i = _inst(host.contents.host_data)
    if i:
        i.needs_main_callback = True


@FN(None, HostP)
def _h_noop(host):  # noqa: ARG001
    pass


@FN(None, HostP)
def _h_request_callback(host):
    i = _inst(host.contents.host_data)
    if i:
        i.needs_main_callback = True


@FN(BOOL, HostP, C.c_uint32, C.c_uint32)
def _h_gui_request_resize(host, w, h):
    i = _inst(host.contents.host_data)
    if i and i.editor_resize:
        i.editor_resize(int(w), int(h))
        return True
    return False


@FN(BOOL, HostP)
def _h_true(host):  # noqa: ARG001
    return True


@FN(None, HostP, BOOL)
def _h_gui_closed(host, destroyed):  # noqa: ARG001
    pass


@FN(None, HostP, C.c_int32, C.c_char_p)
def _h_log(host, severity, msg):  # noqa: ARG001
    pass


@FN(BOOL, HostP)
def _h_is_main_thread(host):  # noqa: ARG001
    return threading.get_ident() == _MAIN_THREAD or getattr(_tls, "main", False)


@FN(BOOL, HostP)
def _h_is_audio_thread(host):  # noqa: ARG001
    return getattr(_tls, "audio", False)


@FN(BOOL, HostP, C.c_uint32)
def _h_ports_flag_supported(host, flag):  # noqa: ARG001
    return False


@FN(None, HostP, C.c_uint32)
def _h_ports_rescan(host, flags):  # noqa: ARG001
    pass


@FN(C.c_uint32, HostP)
def _h_note_dialects(host):  # noqa: ARG001
    return 1  # CLAP_NOTE_DIALECT_CLAP


class _HostParams(C.Structure):
    _fields_ = [("rescan", C.c_void_p), ("clear", C.c_void_p), ("request_flush", C.c_void_p)]


def _fp(f) -> int:
    return C.cast(f, C.c_void_p).value


_EXT: dict[bytes, C.Array] = {
    b"clap.params": (C.c_void_p * 3)(_fp(_h_params_rescan), _fp(_h_params_clear), _fp(_h_request_flush)),
    b"clap.state": (C.c_void_p * 1)(_fp(_h_noop)),
    b"clap.gui": (C.c_void_p * 5)(_fp(_h_noop), _fp(_h_gui_request_resize), _fp(_h_true), _fp(_h_true),
                                  _fp(_h_gui_closed)),
    b"clap.log": (C.c_void_p * 1)(_fp(_h_log)),
    b"clap.latency": (C.c_void_p * 1)(_fp(_h_noop)),
    b"clap.thread-check": (C.c_void_p * 2)(_fp(_h_is_main_thread), _fp(_h_is_audio_thread)),
    b"clap.audio-ports": (C.c_void_p * 2)(_fp(_h_ports_flag_supported), _fp(_h_ports_rescan)),
    b"clap.note-ports": (C.c_void_p * 2)(_fp(_h_note_dialects), _fp(_h_ports_rescan)),
}


@FN(C.c_void_p, HostP, C.c_char_p)
def _h_get_extension(host, ext_id):  # noqa: ARG001
    arr = _EXT.get(ext_id)
    return C.addressof(arr) if arr is not None else None


@IN_SIZE
def _in_size(lst):
    i = _inst(lst.contents.ctx)
    return len(i._ev_ptrs) if i else 0


@IN_GET
def _in_get(lst, index):
    i = _inst(lst.contents.ctx)
    if i is None or index >= len(i._ev_ptrs):
        return None
    return i._ev_ptrs[index]


@OUT_PUSH
def _out_push(lst, hdr):
    i = _inst(lst.contents.ctx)
    if i is not None and hdr and hdr.contents.type == EVENT_PARAM_VALUE and hdr.contents.space_id == 0:
        ev = C.cast(hdr, C.POINTER(clap_event_param_value)).contents
        i.out_params.append((int(ev.param_id), float(ev.value)))
    return True


# ---- modules ------------------------------------------------------------------------------------
_MODULES: dict[str, tuple] = {}
TEST_ENTRIES: dict[str, clap_plugin_entry] = {}  # path -> entry (used by tests)


def _binary(path: str) -> str:
    p = Path(path)
    if p.is_dir() and sys.platform == "darwin":
        return mac_bundle_binary(p)
    return str(p)


def load_module(path: str):
    """(entry, factory) for a .clap file, loaded and initialised once per process."""
    if path in _MODULES:
        return _MODULES[path][1:]
    if path in TEST_ENTRIES:
        lib, entry = None, TEST_ENTRIES[path]
    else:
        try:
            lib = C.CDLL(_binary(path))
            entry = clap_plugin_entry.in_dll(lib, "clap_entry")
        except (OSError, ValueError) as exc:
            raise PluginError(f"Cannot load CLAP module: {exc}") from exc
    if entry.clap_version.major < 1:
        raise PluginError("Incompatible CLAP version")
    if not entry.init(path.encode()):
        raise PluginError("clap_entry.init failed")
    fptr = entry.get_factory(b"clap.plugin-factory")
    if not fptr:
        raise PluginError("No plug-in factory")
    factory = C.cast(fptr, FactP)
    _MODULES[path] = (lib, entry, factory)
    return entry, factory


def describe(path: str) -> list[PluginInfo]:
    _entry, factory = load_module(path)
    out = []
    for i in range(factory.contents.get_plugin_count(factory)):
        d = factory.contents.get_plugin_descriptor(factory, i)
        if not d:
            continue
        d = C.cast(d, C.POINTER(clap_plugin_descriptor)).contents
        feats = []
        k = 0
        while d.features and d.features[k]:
            feats.append(d.features[k].decode(errors="replace"))
            k += 1
        out.append(PluginInfo("clap", path, d.id.decode(), (d.name or b"?").decode(errors="replace"),
                              (d.vendor or b"").decode(errors="replace"), "instrument" in feats,
                              (d.version or b"").decode(errors="replace")))
    return out


class ClapInstance(PluginInstance):
    _next = 1

    def __init__(self, info: PluginInfo, sr: float, max_block: int) -> None:
        super().__init__()
        self.info = info
        _entry, factory = load_module(info.path)
        self.id = ClapInstance._next
        ClapInstance._next += 1
        _INSTANCES[self.id] = self
        self.host = clap_host(clap_version(1, 2, 0), C.c_void_p(self.id), APP_NAME.encode(), APP_NAME.encode(),
                              REPO_URL.encode(), __version__.encode(), _h_get_extension, _h_noop, _h_noop,
                              _h_request_callback)
        pp = factory.contents.create_plugin(factory, C.byref(self.host), info.uid.encode())
        if not pp:
            del _INSTANCES[self.id]
            raise PluginError("create_plugin failed")
        pp = C.cast(pp, PlugP)
        self.p = pp
        self.pc = pp.contents
        if not self.pc.init(pp):
            self.pc.destroy(pp)
            del _INSTANCES[self.id]
            raise PluginError("plugin init failed")
        self._params = self._ext("clap.params", clap_plugin_params)
        self._state = self._ext("clap.state", clap_plugin_state)
        self._gui = self._ext("clap.gui", clap_plugin_gui)
        ports = self._ext("clap.audio-ports", clap_plugin_audio_ports)
        self.n_in = self.n_out = 0
        self.ch_in, self.ch_out = 2, 2
        if ports:
            info_s = clap_audio_port_info()
            if ports.count(pp, True) and ports.get(pp, 0, True, C.byref(info_s)):
                self.n_in, self.ch_in = 1, max(1, min(2, info_s.channel_count))
            if ports.count(pp, False) and ports.get(pp, 0, False, C.byref(info_s)):
                self.n_out, self.ch_out = 1, max(1, min(2, info_s.channel_count))
        else:
            self.n_in, self.n_out = (0 if info.instrument else 1), 1
        self.max_block = max_block
        self.bufs = {k: np.zeros((2, max_block), np.float32) for k in ("in", "out")}
        self._ptrs = {k: (C.POINTER(C.c_float) * 2)(*[v[c].ctypes.data_as(C.POINTER(C.c_float)) for c in (0, 1)])
                      for k, v in self.bufs.items()}
        self.ab_in = clap_audio_buffer(self._ptrs["in"], None, self.ch_in, 0, 0)
        self.ab_out = clap_audio_buffer(self._ptrs["out"], None, self.ch_out, 0, 0)
        self.in_events = clap_input_events(C.c_void_p(self.id), _in_size, _in_get)
        self.out_events = clap_output_events(C.c_void_p(self.id), _out_push)
        self.transport = clap_event_transport()
        self.transport.header = clap_event_header(C.sizeof(clap_event_transport), 0, 0, 9, 0)
        self.proc = clap_process(0, 0, C.pointer(self.transport), C.pointer(self.ab_in), C.pointer(self.ab_out),
                                 self.n_in, self.n_out, C.pointer(self.in_events), C.pointer(self.out_events))
        self._events: list = []
        self._ev_ptrs: list = []
        self._lock = threading.Lock()
        self._started = False
        self._last_process = 0.0
        if not self.pc.activate(pp, float(sr), 1, max_block):
            self.destroy()
            raise PluginError("activate failed")
        lat = self._ext("clap.latency", clap_plugin_latency)
        self.latency = int(lat.get(pp)) if lat else 0

    def _ext(self, name: str, typ):
        ptr = self.pc.get_extension(self.p, name.encode())
        return C.cast(ptr, C.POINTER(typ)).contents if ptr else None

    # ---- audio thread ------------------------------------------------------------------------
    def _build_events(self, notes, params) -> None:
        evs = []
        for off, pid, value in params:
            e = clap_event_param_value(clap_event_header(C.sizeof(clap_event_param_value), int(off), 0,
                                                         EVENT_PARAM_VALUE, 0), int(pid), None, -1, -1, -1, -1,
                                       float(value))
            evs.append((int(off), e))
        for off, on, pitch, vel, nid in notes:
            e = clap_event_note(clap_event_header(C.sizeof(clap_event_note), int(off), 0,
                                                  EVENT_NOTE_ON if on else EVENT_NOTE_OFF, 0),
                                int(nid), 0, 0, int(pitch), float(vel))
            evs.append((int(off), e))
        evs.sort(key=lambda x: x[0])
        self._events = [e for _, e in evs]
        self._ev_ptrs = [C.addressof(e) for e in self._events]

    def process(self, inp, n, notes, params, transport: Transport) -> np.ndarray:
        with self._lock:
            if self.p is None:  # destroyed while the engine still held a reference
                return np.zeros((n, 2))
            _tls.audio = True
            try:
                if not self._started:
                    self._started = bool(self.pc.start_processing(self.p))
                n = min(n, self.max_block)
                if self.n_in:
                    b = self.bufs["in"]
                    if inp is None:
                        b[:, :n] = 0.0
                    else:
                        b[0, :n] = inp[:n, 0]
                        b[1, :n] = inp[:n, 1]
                self._build_events(notes, params)
                t = self.transport
                t.flags = TRANSPORT_FLAGS | ((1 << 4) if transport.playing else 0) | ((1 << 6) if transport.loop else 0)
                t.song_pos_beats = int(transport.beat * FIXED)
                t.song_pos_seconds = int(transport.seconds * FIXED)
                t.tempo = transport.bpm
                t.loop_start_beats = int(transport.loop_start * FIXED)
                t.loop_end_beats = int(transport.loop_end * FIXED)
                t.bar_start = int(transport.bar_start * FIXED)
                t.bar_number = int(transport.bar_start // max(1e-9, transport.numerator * 4 / transport.denominator))
                t.tsig_num, t.tsig_denom = transport.numerator, transport.denominator
                self.proc.frames_count = n
                self.pc.process(self.p, C.byref(self.proc))
                self.proc.steady_time += n
                self._last_process = time.monotonic()
                out = self.bufs["out"]
                if self.ch_out == 1:
                    return np.repeat(out[0, :n, None], 2, axis=1).astype(np.float64)
                return out[:, :n].T.astype(np.float64)
            finally:
                _tls.audio = False

    def reset(self) -> None:
        with self._lock:
            if self.p is not None and self._started and self.pc.reset:  # neither destroyed nor still unused
                with _audio_thread():
                    self.pc.reset(self.p)

    # ---- UI thread -------------------------------------------------------------------------------
    def params(self) -> list[ParamInfo]:
        if not self._params:
            return []
        out = []
        pi = clap_param_info()
        for i in range(self._params.count(self.p)):
            if self._params.get_info(self.p, i, C.byref(pi)):
                span = pi.max_value - pi.min_value
                steps = int(round(span)) if pi.flags & PARAM_IS_STEPPED and math.isfinite(span) else 0
                out.append(ParamInfo(int(pi.id), pi.name.decode(errors="replace"), pi.min_value, pi.max_value,
                                     pi.default_value, steps, bool(pi.flags & PARAM_IS_AUTOMATABLE),
                                     bool(pi.flags & (PARAM_IS_HIDDEN | PARAM_IS_READONLY))))
        return out

    def get_param(self, pid: int) -> float:
        v = C.c_double(0.0)
        if self._params and self._params.get_value(self.p, pid, C.byref(v)):
            return v.value
        return 0.0

    def param_text(self, pid: int, value: float) -> str:
        if self._params:
            buf = C.create_string_buffer(128)
            if self._params.value_to_text(self.p, pid, value, buf, 128):
                return buf.value.decode(errors="replace")
        return f"{value:.3f}"

    def get_state(self) -> bytes:
        if not self._state:
            return b""
        chunks: list[bytes] = []

        @FN(C.c_int64, C.POINTER(clap_ostream), C.c_void_p, C.c_uint64)
        def write(_s, buf, size):
            chunks.append(C.string_at(buf, size))
            return size

        stream = clap_ostream(None, write)
        with self._lock:
            ok = self._state.save(self.p, C.byref(stream))
        return b"".join(chunks) if ok else b""

    def set_state(self, data: bytes) -> None:
        if not self._state or not data:
            return
        pos = [0]

        @FN(C.c_int64, C.POINTER(clap_istream), C.c_void_p, C.c_uint64)
        def read(_s, buf, size):
            chunk = data[pos[0]:pos[0] + size]
            C.memmove(buf, chunk, len(chunk))
            pos[0] += len(chunk)
            return len(chunk)

        stream = clap_istream(None, read)
        with self._lock:
            self._state.load(self.p, C.byref(stream))

    def has_editor(self) -> bool:
        return bool(self._gui)

    def open_editor(self, handle: int, api: str) -> tuple[int, int] | None:
        g = self._gui
        if not g or not g.is_api_supported(self.p, api.encode(), False):
            return None
        if not g.create(self.p, api.encode(), False):
            return None
        w, h = C.c_uint32(640), C.c_uint32(400)
        g.get_size(self.p, C.byref(w), C.byref(h))
        self._window = clap_window(api.encode(), C.c_void_p(handle))
        g.set_parent(self.p, C.byref(self._window))
        g.show(self.p)
        self.editor_open = True
        return int(w.value), int(h.value)

    def editor_set_size(self, w: int, h: int) -> None:
        if self._gui and self.editor_open and self._gui.can_resize(self.p):
            self._gui.set_size(self.p, w, h)

    def close_editor(self) -> None:
        if self._gui and self.editor_open:
            self._gui.hide(self.p)
            self._gui.destroy(self.p)
            self.editor_open = False

    def idle(self) -> None:
        if self.needs_main_callback and self.p is not None:
            self.needs_main_callback = False
            self.pc.on_main_thread(self.p)
            if self._params and time.monotonic() - self._last_process > 0.2 and self._lock.acquire(blocking=False):
                try:
                    self._events, self._ev_ptrs = [], []
                    with _audio_thread():
                        self._params.flush(self.p, C.byref(self.in_events), C.byref(self.out_events))
                finally:
                    self._lock.release()

    def destroy(self) -> None:
        if getattr(self, "p", None) is None:
            return
        self.close_editor()
        with self._lock:
            if self._started:
                with _audio_thread():
                    self.pc.stop_processing(self.p)
                self._started = False
            self.pc.deactivate(self.p)
            self.pc.destroy(self.p)
            self.p = None
        _INSTANCES.pop(self.id, None)
