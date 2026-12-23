"""VST3 plug-in host written with ctypes against the VST 3 interfaces (MIT, VST SDK 3.8).

Vtable orders and interface ids follow pluginterfaces/{base,vst,gui}. On Windows the
interfaces are COM compatible (GUID byte order, COM result codes).
"""

import ctypes as C
import struct
import sys
import threading
from pathlib import Path

import numpy as np

from grooveborn import APP_NAME
from grooveborn.audio.plugins.base import (
    ParamInfo,
    PluginError,
    PluginInfo,
    PluginInstance,
    Transport,
    mac_bundle_binary,
)

WIN = sys.platform == "win32"
FN = C.WINFUNCTYPE if WIN else C.CFUNCTYPE  # PLUGIN_API (= __stdcall on 32-bit Windows)

OK, FALSE_ = 0, 1
NO_INTERFACE = C.c_int32(0x80004002).value if WIN else -1
NOT_IMPLEMENTED = C.c_int32(0x80004001).value if WIN else 3
INVALID_ARG = C.c_int32(0x80070057).value if WIN else 2


def iid(l1: int, l2: int, l3: int, l4: int) -> bytes:
    if WIN:
        return struct.pack("<IHH", l1, l2 >> 16, l2 & 0xFFFF) + struct.pack(">II", l3, l4)
    return struct.pack(">IIII", l1, l2, l3, l4)


IID_FUnknown = iid(0x00000000, 0x00000000, 0xC0000000, 0x00000046)
IID_IPluginBase = iid(0x22888DDB, 0x156E45AE, 0x8358B348, 0x08190625)
IID_IPluginFactory = iid(0x7A4D811C, 0x52114A1F, 0xAED9D2EE, 0x0B43BF9F)
IID_IPluginFactory2 = iid(0x0007B650, 0xF24B4C0B, 0xA464EDB9, 0xF00B2ABB)
IID_IPluginFactory3 = iid(0x4555A2AB, 0xC1234E57, 0x9B122910, 0x36878931)
IID_IComponent = iid(0xE831FF31, 0xF2D54301, 0x928EBBEE, 0x25697802)
IID_IAudioProcessor = iid(0x42043F99, 0xB7DA453C, 0xA569E79D, 0x9AAEC33D)
IID_IEditController = iid(0xDCD7BBE3, 0x7742448D, 0xA874AACC, 0x979C759E)
IID_IConnectionPoint = iid(0x70A4156F, 0x6E6E4026, 0x989148BF, 0xAA60D8D1)
IID_IHostApplication = iid(0x58E595CC, 0xDB2D4969, 0x8B6AAF8C, 0x36A664E5)
IID_IComponentHandler = iid(0x93A0BEA3, 0x0BD045DB, 0x8E890B0C, 0xC1E46AC6)
IID_IParameterChanges = iid(0xA4779663, 0x0BB64A56, 0xB44384A8, 0x466FEB9D)
IID_IParamValueQueue = iid(0x01263A18, 0xED074F6F, 0x98C9D356, 0x4686F9BA)
IID_IEventList = iid(0x3A2C4214, 0x346349FE, 0xB2C4F397, 0xB9695A44)
IID_IBStream = iid(0xC3BF6EA2, 0x30994752, 0x9B6BF990, 0x1EE33E9B)
IID_IPlugView = iid(0x5BC32507, 0xD06049EA, 0xA6151B52, 0x2B755B29)
IID_IPlugFrame = iid(0x367FAF01, 0xAFA94693, 0x8D4DA2A0, 0xED0882A3)
IID_IMessage = iid(0x936F033B, 0xC6C047DB, 0xBB0882F8, 0x13C1E613)
IID_IAttributeList = iid(0x1E5F0AEB, 0xCC7F4533, 0xA2544011, 0x38AD5EE4)

# vtable slots (FUnknown: 0 queryInterface, 1 addRef, 2 release)
F_GETFACTORYINFO, F_COUNT, F_CLASSINFO, F_CREATE, F_CLASSINFO2, F_CLASSINFOW, F_SETHOST = 3, 4, 5, 6, 7, 8, 9
PB_INITIALIZE, PB_TERMINATE = 3, 4
C_GETCONTROLLERCID, C_SETIOMODE, C_BUSCOUNT, C_BUSINFO, C_ROUTING, C_ACTIVATEBUS, C_SETACTIVE, C_SETSTATE, C_GETSTATE = range(5, 14)
A_SETBUSARR, A_GETBUSARR, A_CANSAMPLESIZE, A_LATENCY, A_SETUP, A_SETPROCESSING, A_PROCESS, A_TAIL = range(3, 11)
(E_SETCOMPSTATE, E_SETSTATE, E_GETSTATE, E_PARAMCOUNT, E_PARAMINFO, E_STRBYVALUE, E_VALUEBYSTR, E_TOPLAIN,
 E_TONORM, E_GETNORM, E_SETNORM, E_SETHANDLER, E_CREATEVIEW) = range(5, 18)
CP_CONNECT, CP_DISCONNECT, CP_NOTIFY = 3, 4, 5
(V_ISTYPESUPPORTED, V_ATTACHED, V_REMOVED, V_WHEEL, V_KEYDOWN, V_KEYUP, V_GETSIZE, V_ONSIZE, V_FOCUS, V_SETFRAME,
 V_CANRESIZE, V_CHECKSIZE) = range(3, 15)

K_AUDIO, K_EVENT, K_INPUT, K_OUTPUT = 0, 1, 0, 1
K_REALTIME, K_OFFLINE, K_SAMPLE32 = 0, 2, 0
K_STEREO = 0x3
NOTE_ON_EVENT, NOTE_OFF_EVENT = 0, 1
PARAM_CAN_AUTOMATE, PARAM_IS_READONLY, PARAM_IS_HIDDEN = 1, 2, 1 << 4
String128 = C.c_uint16 * 128


class PClassInfo(C.Structure):
    _fields_ = [("cid", C.c_ubyte * 16), ("cardinality", C.c_int32), ("category", C.c_char * 32),
                ("name", C.c_char * 64)]


class PClassInfo2(C.Structure):
    _fields_ = [("cid", C.c_ubyte * 16), ("cardinality", C.c_int32), ("category", C.c_char * 32),
                ("name", C.c_char * 64), ("classFlags", C.c_uint32), ("subCategories", C.c_char * 128),
                ("vendor", C.c_char * 64), ("version", C.c_char * 64), ("sdkVersion", C.c_char * 64)]


class PFactoryInfo(C.Structure):
    _fields_ = [("vendor", C.c_char * 64), ("url", C.c_char * 256), ("email", C.c_char * 128), ("flags", C.c_int32)]


class BusInfo(C.Structure):
    _fields_ = [("mediaType", C.c_int32), ("direction", C.c_int32), ("channelCount", C.c_int32),
                ("name", String128), ("busType", C.c_int32), ("flags", C.c_uint32)]


class ParameterInfo(C.Structure):
    _fields_ = [("id", C.c_uint32), ("title", String128), ("shortTitle", String128), ("units", String128),
                ("stepCount", C.c_int32), ("defaultNormalizedValue", C.c_double), ("unitId", C.c_int32),
                ("flags", C.c_int32)]


class ProcessSetup(C.Structure):
    _fields_ = [("processMode", C.c_int32), ("symbolicSampleSize", C.c_int32), ("maxSamplesPerBlock", C.c_int32),
                ("sampleRate", C.c_double)]


class AudioBusBuffers(C.Structure):
    _fields_ = [("numChannels", C.c_int32), ("silenceFlags", C.c_uint64),
                ("channelBuffers32", C.POINTER(C.POINTER(C.c_float)))]


class ProcessContext(C.Structure):
    _fields_ = [("state", C.c_uint32), ("sampleRate", C.c_double), ("projectTimeSamples", C.c_int64),
                ("systemTime", C.c_int64), ("continousTimeSamples", C.c_int64), ("projectTimeMusic", C.c_double),
                ("barPositionMusic", C.c_double), ("cycleStartMusic", C.c_double), ("cycleEndMusic", C.c_double),
                ("tempo", C.c_double), ("timeSigNumerator", C.c_int32), ("timeSigDenominator", C.c_int32),
                ("chordKey", C.c_uint8), ("chordRoot", C.c_uint8), ("chordMask", C.c_int16),
                ("smpteOffsetSubframes", C.c_int32), ("framesPerSecond", C.c_uint32), ("frameFlags", C.c_uint32),
                ("samplesToNextClock", C.c_int32)]


class ProcessData(C.Structure):
    _fields_ = [("processMode", C.c_int32), ("symbolicSampleSize", C.c_int32), ("numSamples", C.c_int32),
                ("numInputs", C.c_int32), ("numOutputs", C.c_int32), ("inputs", C.POINTER(AudioBusBuffers)),
                ("outputs", C.POINTER(AudioBusBuffers)), ("inputParameterChanges", C.c_void_p),
                ("outputParameterChanges", C.c_void_p), ("inputEvents", C.c_void_p), ("outputEvents", C.c_void_p),
                ("processContext", C.POINTER(ProcessContext))]


class NoteOnEvent(C.Structure):
    _fields_ = [("channel", C.c_int16), ("pitch", C.c_int16), ("tuning", C.c_float), ("velocity", C.c_float),
                ("length", C.c_int32), ("noteId", C.c_int32)]


class NoteOffEvent(C.Structure):
    _fields_ = [("channel", C.c_int16), ("pitch", C.c_int16), ("velocity", C.c_float), ("noteId", C.c_int32),
                ("tuning", C.c_float)]


class _EventUnion(C.Union):
    _fields_ = [("noteOn", NoteOnEvent), ("noteOff", NoteOffEvent), ("_pad", C.c_uint64 * 3)]


class Event(C.Structure):
    _fields_ = [("busIndex", C.c_int32), ("sampleOffset", C.c_int32), ("ppqPosition", C.c_double),
                ("flags", C.c_uint16), ("type", C.c_uint16), ("u", _EventUnion)]


class ViewRect(C.Structure):
    _fields_ = [("left", C.c_int32), ("top", C.c_int32), ("right", C.c_int32), ("bottom", C.c_int32)]


# ---- calling into plug-in objects ---------------------------------------------------------------
_PROTO: dict = {}


def vcall(obj: int, index: int, restype, *args):
    """Call vtable method `index` of COM-style object pointer `obj`. args: (ctype, value) pairs."""
    types = tuple(t for t, _ in args)
    key = (restype, types)
    proto = _PROTO.get(key)
    if proto is None:
        proto = _PROTO[key] = FN(restype, C.c_void_p, *types)
    vtbl = C.cast(obj, C.POINTER(C.POINTER(C.c_void_p))).contents
    fn = proto(vtbl[index])
    return fn(obj, *[v for _, v in args])


def query(obj: int, iid_bytes: bytes) -> int | None:
    out = C.c_void_p()
    buf = C.create_string_buffer(iid_bytes, 16)
    r = vcall(obj, 0, C.c_int32, (C.c_char_p, buf), (C.POINTER(C.c_void_p), C.byref(out)))
    return out.value if r == OK and out.value else None


def release(obj: int | None) -> None:
    if obj:
        vcall(obj, 2, C.c_uint32)


# ---- host-side COM objects implemented in Python --------------------------------------------------
_ALIVE: set = set()


class PyCom:
    """A COM object whose methods are Python callables.

    methods: list of (restype, argtypes, callable) in vtable order after FUnknown.
    """

    def __init__(self, iids: list[bytes], methods: list) -> None:
        self.iids = {bytes(x) for x in iids} | {IID_FUnknown}
        self.refs = 1
        qi = FN(C.c_int32, C.c_void_p, C.c_void_p, C.POINTER(C.c_void_p))(self._qi)
        add = FN(C.c_uint32, C.c_void_p)(self._addref)
        rel = FN(C.c_uint32, C.c_void_p)(self._release)
        self._fns = [qi, add, rel] + [FN(rt, C.c_void_p, *at)(cb) for rt, at, cb in methods]
        self._vtbl = (C.c_void_p * len(self._fns))(*[C.cast(f, C.c_void_p).value for f in self._fns])
        self._obj = C.c_void_p(C.addressof(self._vtbl))
        self.ptr = C.addressof(self._obj)
        _ALIVE.add(self)

    def _qi(self, this, iid_ptr, out):
        if bytes(C.string_at(iid_ptr, 16)) in self.iids:
            out[0] = self.ptr
            self.refs += 1
            return OK
        out[0] = None
        return NO_INTERFACE

    def _addref(self, this):
        self.refs += 1
        return self.refs

    def _release(self, this):
        self.refs = max(0, self.refs - 1)
        return self.refs

    def dispose(self) -> None:
        _ALIVE.discard(self)


def _w(s: str, buf) -> None:
    data = s.encode("utf-16-le")[:254] + b"\0\0"
    C.memmove(buf, data, len(data))


def _rw(buf) -> str:
    return C.wstring_at(C.addressof(buf), 128).split("\0")[0] if WIN else \
        bytes(buf).decode("utf-16-le", "replace").split("\0")[0]


class AttributeList(PyCom):
    def __init__(self) -> None:
        self.data: dict[bytes, object] = {}
        V = C.c_void_p
        super().__init__([IID_IAttributeList], [
            (C.c_int32, [C.c_char_p, C.c_int64], self._set),
            (C.c_int32, [C.c_char_p, C.POINTER(C.c_int64)], self._get_num),
            (C.c_int32, [C.c_char_p, C.c_double], self._set),
            (C.c_int32, [C.c_char_p, C.POINTER(C.c_double)], self._get_num),
            (C.c_int32, [C.c_char_p, V], self._set_string),
            (C.c_int32, [C.c_char_p, V, C.c_uint32], self._get_string),
            (C.c_int32, [C.c_char_p, V, C.c_uint32], self._set_binary),
            (C.c_int32, [C.c_char_p, C.POINTER(C.c_void_p), C.POINTER(C.c_uint32)], self._get_binary),
        ])
        self._keep: list = []

    def _set(self, this, key, value):
        self.data[key] = value
        return OK

    def _get_num(self, this, key, out):
        if key not in self.data:
            return FALSE_
        out[0] = self.data[key]
        return OK

    def _set_string(self, this, key, ptr):
        n = 0
        while C.c_uint16.from_address(ptr + 2 * n).value:
            n += 1
        self.data[key] = C.string_at(ptr, 2 * n + 2)
        return OK

    def _get_string(self, this, key, ptr, size):
        v = self.data.get(key)
        if not isinstance(v, bytes):
            return FALSE_
        C.memmove(ptr, v, min(len(v), size))
        return OK

    def _set_binary(self, this, key, ptr, size):
        self.data[key] = ("bin", C.string_at(ptr, size))
        return OK

    def _get_binary(self, this, key, out_ptr, out_size):
        v = self.data.get(key)
        if not (isinstance(v, tuple) and v[0] == "bin"):
            return FALSE_
        buf = C.create_string_buffer(v[1], len(v[1]))
        self._keep.append(buf)
        out_ptr[0] = C.addressof(buf)
        out_size[0] = len(v[1])
        return OK


class Message(PyCom):
    def __init__(self) -> None:
        self.attrs = AttributeList()
        self.msg_id = C.create_string_buffer(64)
        super().__init__([IID_IMessage], [
            (C.c_void_p, [], lambda this: C.addressof(self.msg_id)),
            (None, [C.c_char_p], self._set_id),
            (C.c_void_p, [], lambda this: self.attrs.ptr),
        ])

    def _set_id(self, this, value):
        self.msg_id = C.create_string_buffer(value or b"", 64)


class HostApplication(PyCom):
    def __init__(self) -> None:
        super().__init__([IID_IHostApplication], [
            (C.c_int32, [C.c_void_p], self._get_name),
            (C.c_int32, [C.c_void_p, C.c_void_p, C.POINTER(C.c_void_p)], self._create),
        ])

    def _get_name(self, this, buf):
        _w(APP_NAME, (C.c_uint16 * 128).from_address(buf))
        return OK

    def _create(self, this, cid, iid_, out):
        c = C.string_at(cid, 16)
        if c in (IID_IMessage, IID_IAttributeList):
            obj = Message() if c == IID_IMessage else AttributeList()
            out[0] = obj.ptr
            return OK
        out[0] = None
        return NO_INTERFACE


_HOST_APP: HostApplication | None = None


def host_app() -> HostApplication:
    global _HOST_APP
    if _HOST_APP is None:
        _HOST_APP = HostApplication()
    return _HOST_APP


class MemoryStream(PyCom):
    def __init__(self, data: bytes = b"") -> None:
        self.buf = bytearray(data)
        self.pos = 0
        super().__init__([IID_IBStream], [
            (C.c_int32, [C.c_void_p, C.c_int32, C.POINTER(C.c_int32)], self._read),
            (C.c_int32, [C.c_void_p, C.c_int32, C.POINTER(C.c_int32)], self._write),
            (C.c_int32, [C.c_int64, C.c_int32, C.POINTER(C.c_int64)], self._seek),
            (C.c_int32, [C.POINTER(C.c_int64)], self._tell),
        ])

    def _read(self, this, ptr, n, nread):
        chunk = bytes(self.buf[self.pos:self.pos + max(0, n)])
        if chunk:
            C.memmove(ptr, chunk, len(chunk))
        self.pos += len(chunk)
        if nread:
            nread[0] = len(chunk)
        return OK

    def _write(self, this, ptr, n, nwritten):
        data = C.string_at(ptr, n)
        end = self.pos + n
        if end > len(self.buf):
            self.buf.extend(b"\0" * (end - len(self.buf)))
        self.buf[self.pos:end] = data
        self.pos = end
        if nwritten:
            nwritten[0] = n
        return OK

    def _seek(self, this, pos, mode, result):
        base = (0, self.pos, len(self.buf))[mode] if 0 <= mode <= 2 else 0
        self.pos = max(0, min(len(self.buf), base + pos))
        if result:
            result[0] = self.pos
        return OK

    def _tell(self, this, out):
        if out:
            out[0] = self.pos
        return OK


class EventList(PyCom):
    def __init__(self) -> None:
        self.events: list[Event] = []
        super().__init__([IID_IEventList], [
            (C.c_int32, [], lambda this: len(self.events)),
            (C.c_int32, [C.c_int32, C.POINTER(Event)], self._get),
            (C.c_int32, [C.POINTER(Event)], self._add),
        ])

    def _get(self, this, index, out):
        if not 0 <= index < len(self.events):
            return INVALID_ARG
        out[0] = self.events[index]
        return OK

    def _add(self, this, ev):
        self.events.append(Event.from_buffer_copy(ev.contents))
        return OK


class ParamValueQueue(PyCom):
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.points: list[tuple[int, float]] = []
        super().__init__([IID_IParamValueQueue], [
            (C.c_uint32, [], lambda this: self.pid),
            (C.c_int32, [], lambda this: len(self.points)),
            (C.c_int32, [C.c_int32, C.POINTER(C.c_int32), C.POINTER(C.c_double)], self._get),
            (C.c_int32, [C.c_int32, C.c_double, C.POINTER(C.c_int32)], self._add),
        ])

    def _get(self, this, index, off, val):
        if not 0 <= index < len(self.points):
            return INVALID_ARG
        off[0], val[0] = self.points[index]
        return OK

    def _add(self, this, off, value, index):
        self.points.append((int(off), float(value)))
        if index:
            index[0] = len(self.points) - 1
        return OK


class ParameterChanges(PyCom):
    def __init__(self) -> None:
        self.queues: list[ParamValueQueue] = []
        self._pool: dict[int, ParamValueQueue] = {}
        super().__init__([IID_IParameterChanges], [
            (C.c_int32, [], lambda this: len(self.queues)),
            (C.c_void_p, [C.c_int32], self._get),
            (C.c_void_p, [C.POINTER(C.c_uint32), C.POINTER(C.c_int32)], self._add),
        ])

    def clear(self) -> None:
        self.queues = []

    def queue(self, pid: int) -> ParamValueQueue:
        for q in self.queues:
            if q.pid == pid:
                return q
        q = self._pool.get(pid)
        if q is None:
            q = self._pool[pid] = ParamValueQueue(pid)
        q.points = []
        self.queues.append(q)
        return q

    def _get(self, this, index):
        return self.queues[index].ptr if 0 <= index < len(self.queues) else None

    def _add(self, this, pid_ptr, index):
        q = self.queue(int(pid_ptr[0]))
        if index:
            index[0] = self.queues.index(q)
        return q.ptr


class ComponentHandler(PyCom):
    def __init__(self, inst: Vst3Instance) -> None:
        self.inst = inst
        super().__init__([IID_IComponentHandler], [
            (C.c_int32, [C.c_uint32], lambda this, pid: OK),
            (C.c_int32, [C.c_uint32, C.c_double], self._perform),
            (C.c_int32, [C.c_uint32], lambda this, pid: OK),
            (C.c_int32, [C.c_int32], self._restart),
        ])

    def _perform(self, this, pid, value):
        self.inst.ui_edits.append((int(pid), float(value)))
        self.inst.out_params.append((int(pid), float(value)))
        return OK

    def _restart(self, this, flags):
        if flags & 8 and self.inst.processor:  # kLatencyChanged
            self.inst.latency = int(vcall(self.inst.processor, A_LATENCY, C.c_uint32))
        return OK


class PlugFrame(PyCom):
    def __init__(self, inst: Vst3Instance) -> None:
        self.inst = inst
        super().__init__([IID_IPlugFrame], [(C.c_int32, [C.c_void_p, C.POINTER(ViewRect)], self._resize)])

    def _resize(self, this, view, rect):
        r = rect.contents
        w, h = r.right - r.left, r.bottom - r.top
        if self.inst.editor_resize:
            self.inst.editor_resize(int(w), int(h))
        vcall(view, V_ONSIZE, C.c_int32, (C.POINTER(ViewRect), rect))
        return OK


# ---- modules -------------------------------------------------------------------------------------------
_MODULES: dict[str, tuple] = {}
TEST_FACTORIES: dict[str, int] = {}  # path -> IPluginFactory* (tests)


def _binary(path: str) -> str:
    p = Path(path)
    if p.is_file():
        return str(p)
    if WIN:
        arch = "x86_64-win" if sys.maxsize > 2 ** 32 else "x86-win"
        cand = p / "Contents" / arch / p.name
        if not cand.exists() and (p / "Contents" / "arm64x-win").exists():
            cand = p / "Contents" / "arm64x-win" / p.name
        return str(cand)
    if sys.platform == "darwin":
        return mac_bundle_binary(p)
    import platform

    return str(p / "Contents" / f"{platform.machine()}-linux" / (p.stem + ".so"))


def _mac_bundle_ref(path: str):
    cf = C.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFURLCreateFromFileSystemRepresentation.restype = C.c_void_p
    cf.CFURLCreateFromFileSystemRepresentation.argtypes = [C.c_void_p, C.c_char_p, C.c_long, C.c_bool]
    cf.CFBundleCreate.restype = C.c_void_p
    cf.CFBundleCreate.argtypes = [C.c_void_p, C.c_void_p]
    b = path.encode()
    url = cf.CFURLCreateFromFileSystemRepresentation(None, b, len(b), True)
    return cf.CFBundleCreate(None, url)


def load_factory(path: str) -> int:
    if path in TEST_FACTORIES:
        return TEST_FACTORIES[path]
    if path in _MODULES:
        return _MODULES[path][1]
    binary = _binary(path)
    try:
        lib = C.WinDLL(binary) if WIN else C.CDLL(binary)
    except OSError as exc:
        raise PluginError(f"Cannot load VST3 module: {exc}") from exc
    try:
        if WIN and hasattr(lib, "InitDll"):
            lib.InitDll.restype = C.c_bool
            lib.InitDll()
        elif sys.platform == "darwin" and hasattr(lib, "bundleEntry"):
            lib.bundleEntry.restype = C.c_bool
            lib.bundleEntry.argtypes = [C.c_void_p]
            lib.bundleEntry(_mac_bundle_ref(path))
        elif not WIN and hasattr(lib, "ModuleEntry"):
            lib.ModuleEntry.restype = C.c_bool
            lib.ModuleEntry.argtypes = [C.c_void_p]
            lib.ModuleEntry(C.c_void_p(lib._handle))
        get = lib.GetPluginFactory
    except AttributeError as exc:
        raise PluginError("Not a VST3 module") from exc
    get.restype = C.c_void_p
    factory = get()
    if not factory:
        raise PluginError("GetPluginFactory returned null")
    f3 = query(factory, IID_IPluginFactory3)
    if f3:
        vcall(f3, F_SETHOST, C.c_int32, (C.c_void_p, host_app().ptr))
        release(f3)
    _MODULES[path] = (lib, factory)
    return factory


def describe(path: str) -> list[PluginInfo]:
    factory = load_factory(path)
    f2 = query(factory, IID_IPluginFactory2)
    fi = PFactoryInfo()
    vcall(factory, F_GETFACTORYINFO, C.c_int32, (C.POINTER(PFactoryInfo), C.byref(fi)))
    out = []
    for i in range(vcall(factory, F_COUNT, C.c_int32)):
        ci = PClassInfo()
        if vcall(factory, F_CLASSINFO, C.c_int32, (C.c_int32, i), (C.POINTER(PClassInfo), C.byref(ci))) != OK:
            continue
        if ci.category != b"Audio Module Class":
            continue
        sub, vendor, version = "", fi.vendor.decode(errors="replace"), ""
        if f2:
            c2 = PClassInfo2()
            if vcall(f2, F_CLASSINFO2, C.c_int32, (C.c_int32, i), (C.POINTER(PClassInfo2), C.byref(c2))) == OK:
                sub = c2.subCategories.decode(errors="replace")
                vendor = c2.vendor.decode(errors="replace") or vendor
                version = c2.version.decode(errors="replace")
        out.append(PluginInfo("vst3", path, bytes(ci.cid).hex(), ci.name.decode(errors="replace"), vendor,
                              "Instrument" in sub, version))
    release(f2)
    return out


class Vst3Instance(PluginInstance):
    def __init__(self, info: PluginInfo, sr: float, max_block: int, offline: bool = False) -> None:
        super().__init__()
        self.info = info
        self.processor = self.controller = self.component = None
        self._view = None
        self._lock = threading.Lock()
        self.ui_edits: list = []
        factory = load_factory(info.path)
        cid = C.create_string_buffer(bytes.fromhex(info.uid), 16)
        out = C.c_void_p()
        iid_buf = C.create_string_buffer(IID_IComponent, 16)
        if vcall(factory, F_CREATE, C.c_int32, (C.c_char_p, cid), (C.c_char_p, iid_buf),
                 (C.POINTER(C.c_void_p), C.byref(out))) != OK or not out.value:
            raise PluginError("createInstance(IComponent) failed")
        self.component = out.value
        host = host_app()
        if vcall(self.component, PB_INITIALIZE, C.c_int32, (C.c_void_p, host.ptr)) != OK:
            raise PluginError("component initialize failed")
        self.processor = query(self.component, IID_IAudioProcessor)
        if not self.processor:
            raise PluginError("no IAudioProcessor")
        ctrl_cid = (C.c_ubyte * 16)()
        self._separate = False
        if vcall(self.component, C_GETCONTROLLERCID, C.c_int32, (C.c_void_p, C.addressof(ctrl_cid))) == OK \
                and any(ctrl_cid):
            out = C.c_void_p()
            if vcall(factory, F_CREATE, C.c_int32, (C.c_char_p, bytes(ctrl_cid)),
                     (C.c_char_p, C.create_string_buffer(IID_IEditController, 16)),
                     (C.POINTER(C.c_void_p), C.byref(out))) == OK and out.value:
                self.controller = out.value
                self._separate = True
                vcall(self.controller, PB_INITIALIZE, C.c_int32, (C.c_void_p, host.ptr))
        if not self.controller:
            self.controller = query(self.component, IID_IEditController)
        self._cp = (None, None)
        if self._separate:
            a, b = query(self.component, IID_IConnectionPoint), query(self.controller, IID_IConnectionPoint)
            if a and b:
                vcall(a, CP_CONNECT, C.c_int32, (C.c_void_p, b))
                vcall(b, CP_CONNECT, C.c_int32, (C.c_void_p, a))
                self._cp = (a, b)
        self.handler = ComponentHandler(self)
        if self.controller:
            vcall(self.controller, E_SETHANDLER, C.c_int32, (C.c_void_p, self.handler.ptr))
            self._sync_controller_state()
        # buses: main stereo in/out, first event input
        self.bus_in = vcall(self.component, C_BUSCOUNT, C.c_int32, (C.c_int32, K_AUDIO), (C.c_int32, K_INPUT))
        self.bus_out = vcall(self.component, C_BUSCOUNT, C.c_int32, (C.c_int32, K_AUDIO), (C.c_int32, K_OUTPUT))
        n_ev = vcall(self.component, C_BUSCOUNT, C.c_int32, (C.c_int32, K_EVENT), (C.c_int32, K_INPUT))
        ins = (C.c_uint64 * max(1, self.bus_in))(*([K_STEREO] * max(1, self.bus_in)))
        outs = (C.c_uint64 * max(1, self.bus_out))(*([K_STEREO] * max(1, self.bus_out)))
        vcall(self.processor, A_SETBUSARR, C.c_int32, (C.c_void_p, C.addressof(ins)), (C.c_int32, self.bus_in),
              (C.c_void_p, C.addressof(outs)), (C.c_int32, self.bus_out))
        for direction, count in ((K_INPUT, self.bus_in), (K_OUTPUT, self.bus_out)):
            for i in range(count):
                vcall(self.component, C_ACTIVATEBUS, C.c_int32, (C.c_int32, K_AUDIO), (C.c_int32, direction),
                      (C.c_int32, i), (C.c_uint8, 1 if i == 0 else 0))
        if n_ev:
            vcall(self.component, C_ACTIVATEBUS, C.c_int32, (C.c_int32, K_EVENT), (C.c_int32, K_INPUT),
                  (C.c_int32, 0), (C.c_uint8, 1))
        self.max_block = max_block
        self._bufs: list[np.ndarray] = []
        self.in_bb = self._make_buses(K_INPUT, self.bus_in)
        self.out_bb = self._make_buses(K_OUTPUT, self.bus_out)
        self.setup = ProcessSetup(K_OFFLINE if offline else K_REALTIME, K_SAMPLE32, max_block, float(sr))
        if vcall(self.processor, A_SETUP, C.c_int32, (C.POINTER(ProcessSetup), C.byref(self.setup))) != OK:
            raise PluginError("setupProcessing failed")
        vcall(self.component, C_SETACTIVE, C.c_int32, (C.c_uint8, 1))
        self.latency = int(vcall(self.processor, A_LATENCY, C.c_uint32))
        self.events = EventList()
        self.in_changes = ParameterChanges()
        self.out_changes = ParameterChanges()
        self.ctx = ProcessContext()
        self.ctx.sampleRate = float(sr)
        self.data = ProcessData(self.setup.processMode, K_SAMPLE32, 0, self.bus_in, self.bus_out,
                                C.cast(self.in_bb, C.POINTER(AudioBusBuffers)) if self.bus_in else None,
                                C.cast(self.out_bb, C.POINTER(AudioBusBuffers)) if self.bus_out else None,
                                self.in_changes.ptr, self.out_changes.ptr, self.events.ptr, None,
                                C.pointer(self.ctx))
        self._processing = False
        self._params_cache: list[ParamInfo] | None = None

    def _make_buses(self, direction: int, count: int):
        arr = (AudioBusBuffers * max(1, count))()
        for i in range(count):
            bi = BusInfo()
            vcall(self.component, C_BUSINFO, C.c_int32, (C.c_int32, K_AUDIO), (C.c_int32, direction),
                  (C.c_int32, i), (C.POINTER(BusInfo), C.byref(bi)))
            spk = C.c_uint64(0)
            vcall(self.processor, A_GETBUSARR, C.c_int32, (C.c_int32, direction), (C.c_int32, i),
                  (C.POINTER(C.c_uint64), C.byref(spk)))
            ch = bin(spk.value).count("1") or max(0, bi.channelCount)
            buf = np.zeros((max(1, ch), self.max_block), np.float32)
            self._bufs.append(buf)
            ptrs = (C.POINTER(C.c_float) * max(1, ch))(*[buf[c].ctypes.data_as(C.POINTER(C.c_float))
                                                         for c in range(max(1, ch))])
            self._bufs.append(ptrs)
            arr[i].numChannels = ch
            arr[i].channelBuffers32 = C.cast(ptrs, C.POINTER(C.POINTER(C.c_float)))
        return arr

    def _sync_controller_state(self) -> None:
        if not (self._separate and self.controller):
            return
        s = MemoryStream()
        if vcall(self.component, C_GETSTATE, C.c_int32, (C.c_void_p, s.ptr)) == OK:
            s.pos = 0
            vcall(self.controller, E_SETCOMPSTATE, C.c_int32, (C.c_void_p, s.ptr))
        s.dispose()

    # ---- audio thread ------------------------------------------------------------------------------
    def process(self, inp, n, notes, params, transport: Transport) -> np.ndarray:
        with self._lock:
            if not self.component:  # destroyed while the engine still held a reference
                return np.zeros((n, 2))
            if not self._processing:
                vcall(self.processor, A_SETPROCESSING, C.c_int32, (C.c_uint8, 1))
                self._processing = True
            n = min(n, self.max_block)
            if self.bus_in and self.in_bb[0].numChannels:
                ins = self._bufs[0]
                if inp is None:
                    ins[:, :n] = 0.0
                else:
                    ins[0, :n] = inp[:n, 0]
                    if ins.shape[0] > 1:
                        ins[1, :n] = inp[:n, 1]
            evs = []
            for off, on, pitch, vel, nid in notes:
                e = Event()
                e.busIndex, e.sampleOffset, e.type = 0, int(off), NOTE_ON_EVENT if on else NOTE_OFF_EVENT
                if on:
                    e.u.noteOn = NoteOnEvent(0, int(pitch), 0.0, float(vel), 0, int(nid))
                else:
                    e.u.noteOff = NoteOffEvent(0, int(pitch), 0.0, int(nid), 0.0)
                evs.append(e)
            evs.sort(key=lambda e: e.sampleOffset)
            self.events.events = evs
            self.in_changes.clear()
            edits, self.ui_edits = self.ui_edits, []
            for pid, value in edits:
                self.in_changes.queue(pid).points.append((0, value))
            for off, pid, value in params:
                self.in_changes.queue(int(pid)).points.append((int(off), float(value)))
            self.out_changes.clear()
            c = self.ctx
            c.state = (1 << 1 if transport.playing else 0) | (1 << 9) | (1 << 10) | (1 << 11) | (1 << 13) \
                | ((1 << 2) | (1 << 12) if transport.loop else 0)
            c.projectTimeSamples = transport.sample_pos
            c.continousTimeSamples = transport.sample_pos
            c.projectTimeMusic = transport.beat
            c.barPositionMusic = transport.bar_start
            c.cycleStartMusic, c.cycleEndMusic = transport.loop_start, transport.loop_end
            c.tempo = transport.bpm
            c.timeSigNumerator, c.timeSigDenominator = transport.numerator, transport.denominator
            self.data.numSamples = n
            vcall(self.processor, A_PROCESS, C.c_int32, (C.POINTER(ProcessData), C.byref(self.data)))
            for q in self.out_changes.queues:
                if q.points:
                    self.out_params.append((q.pid, q.points[-1][1]))
            if not self.bus_out:
                return np.zeros((n, 2))
            outs = self._bufs[2 * self.bus_in]  # [buffer, pointers] per input bus, then per output bus
            if outs.shape[0] == 1:
                return np.repeat(outs[0, :n, None], 2, axis=1).astype(np.float64)
            return outs[:2, :n].T.astype(np.float64)

    def reset(self) -> None:
        """VST3 plug-ins may clear their buffers when processing stops; the next process() starts it again."""
        with self._lock:
            if self.component and self._processing:
                vcall(self.processor, A_SETPROCESSING, C.c_int32, (C.c_uint8, 0))
                self._processing = False

    # ---- UI thread -------------------------------------------------------------------------------------
    def params(self) -> list[ParamInfo]:
        if self._params_cache is not None:
            return self._params_cache
        out = []
        if self.controller:
            for i in range(vcall(self.controller, E_PARAMCOUNT, C.c_int32)):
                pi = ParameterInfo()
                if vcall(self.controller, E_PARAMINFO, C.c_int32, (C.c_int32, i),
                         (C.POINTER(ParameterInfo), C.byref(pi))) == OK:
                    out.append(ParamInfo(int(pi.id), _rw(pi.title), 0.0, 1.0, pi.defaultNormalizedValue,
                                         max(0, pi.stepCount), bool(pi.flags & PARAM_CAN_AUTOMATE),
                                         bool(pi.flags & (PARAM_IS_HIDDEN | PARAM_IS_READONLY))))
        self._params_cache = out
        return out

    def get_param(self, pid: int) -> float:
        if not self.controller:
            return 0.0
        return float(vcall(self.controller, E_GETNORM, C.c_double, (C.c_uint32, pid)))

    def param_text(self, pid: int, value: float) -> str:
        if self.controller:
            buf = String128()
            if vcall(self.controller, E_STRBYVALUE, C.c_int32, (C.c_uint32, pid), (C.c_double, value),
                     (C.c_void_p, C.addressof(buf))) == OK:
                return _rw(buf)
        return f"{value:.3f}"

    def set_param_ui(self, pid: int, value: float) -> None:
        if self.controller:
            vcall(self.controller, E_SETNORM, C.c_int32, (C.c_uint32, pid), (C.c_double, value))

    def get_state(self) -> bytes:
        if not self.component:
            return b""
        comp, ctrl = MemoryStream(), MemoryStream()
        with self._lock:
            vcall(self.component, C_GETSTATE, C.c_int32, (C.c_void_p, comp.ptr))
        if self._separate and self.controller:
            vcall(self.controller, E_GETSTATE, C.c_int32, (C.c_void_p, ctrl.ptr))
        a, b = bytes(comp.buf), bytes(ctrl.buf)
        comp.dispose()
        ctrl.dispose()
        return b"GBV3" + struct.pack("<II", len(a), len(b)) + a + b

    def set_state(self, data: bytes) -> None:
        if not data.startswith(b"GBV3") or len(data) < 12:
            return
        la, lb = struct.unpack("<II", data[4:12])
        a, b = data[12:12 + la], data[12 + la:12 + la + lb]
        s = MemoryStream(a)
        with self._lock:
            vcall(self.component, C_SETSTATE, C.c_int32, (C.c_void_p, s.ptr))
        if self.controller:
            s.pos = 0
            vcall(self.controller, E_SETCOMPSTATE, C.c_int32, (C.c_void_p, s.ptr))
            if b and self._separate:
                s2 = MemoryStream(b)
                vcall(self.controller, E_SETSTATE, C.c_int32, (C.c_void_p, s2.ptr))
                s2.dispose()
        s.dispose()
        self._params_cache = None

    def has_editor(self) -> bool:
        return bool(self.controller)

    def open_editor(self, handle: int, api: str) -> tuple[int, int] | None:
        if not self.controller:
            return None
        view = vcall(self.controller, E_CREATEVIEW, C.c_void_p, (C.c_char_p, b"editor"))
        if not view:
            return None
        ptype = {"win32": b"HWND", "cocoa": b"NSView", "x11": b"X11EmbedWindowID"}[api]
        if vcall(view, V_ISTYPESUPPORTED, C.c_int32, (C.c_char_p, ptype)) != OK:
            release(view)
            return None
        self._frame = PlugFrame(self)
        vcall(view, V_SETFRAME, C.c_int32, (C.c_void_p, self._frame.ptr))
        if vcall(view, V_ATTACHED, C.c_int32, (C.c_void_p, handle), (C.c_char_p, ptype)) != OK:
            release(view)
            return None
        self._view, self.editor_open = view, True
        r = ViewRect()
        vcall(view, V_GETSIZE, C.c_int32, (C.POINTER(ViewRect), C.byref(r)))
        return max(100, r.right - r.left), max(60, r.bottom - r.top)

    def editor_set_size(self, w: int, h: int) -> None:
        if self._view and vcall(self._view, V_CANRESIZE, C.c_int32) == OK:
            r = ViewRect(0, 0, w, h)
            vcall(self._view, V_ONSIZE, C.c_int32, (C.POINTER(ViewRect), C.byref(r)))

    def close_editor(self) -> None:
        if self._view:
            vcall(self._view, V_REMOVED, C.c_int32)
            vcall(self._view, V_SETFRAME, C.c_int32, (C.c_void_p, None))
            release(self._view)
            self._view, self.editor_open = None, False

    def destroy(self) -> None:
        if not self.component:
            return
        self.close_editor()
        with self._lock:  # waits for a running process(); afterwards process() sees no component
            component, self.component = self.component, None
            if self._processing:
                vcall(self.processor, A_SETPROCESSING, C.c_int32, (C.c_uint8, 0))
                self._processing = False
            vcall(component, C_SETACTIVE, C.c_int32, (C.c_uint8, 0))
        a, b = self._cp
        if a and b:
            vcall(a, CP_DISCONNECT, C.c_int32, (C.c_void_p, b))
            vcall(b, CP_DISCONNECT, C.c_int32, (C.c_void_p, a))
            release(a)
            release(b)
        if self.controller:
            vcall(self.controller, E_SETHANDLER, C.c_int32, (C.c_void_p, None))
            if self._separate:
                vcall(self.controller, PB_TERMINATE, C.c_int32)
            release(self.controller)
        release(self.processor)
        vcall(component, PB_TERMINATE, C.c_int32)
        release(component)
        self.controller = self.processor = None
