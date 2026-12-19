"""MIDI keyboard input.

* Windows: native WinMM through ctypes (no extra package, works in the Store build).
* macOS/Linux: uses `python-rtmidi` if it is installed (optional extra), otherwise
  MIDI input is unavailable and the computer keyboard still works.
"""

import ctypes
import sys
from collections.abc import Callable

Handler = Callable[[int, int, int], None]  # status, data1, data2


class _WinMM:
    CALLBACK_FUNCTION = 0x00030000
    MIM_DATA = 0x3C3

    def __init__(self) -> None:
        from ctypes import wintypes

        class MIDIINCAPSW(ctypes.Structure):
            _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                        ("szPname", wintypes.WCHAR * 32), ("dwSupport", wintypes.DWORD)]

        self.caps_t = MIDIINCAPSW
        self.dll = ctypes.WinDLL("winmm")
        self.proc_t = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t,
                                         ctypes.c_size_t, ctypes.c_size_t)
        self.handle = wintypes.HANDLE()
        self._proc = None

    def devices(self) -> list[str]:
        out = []
        for i in range(self.dll.midiInGetNumDevs()):
            caps = self.caps_t()
            if self.dll.midiInGetDevCapsW(ctypes.c_size_t(i), ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                out.append(caps.szPname)
        return out

    def open(self, index: int, handler: Handler) -> bool:
        def proc(_h, msg, _inst, p1, _p2):
            if msg == self.MIM_DATA:
                handler(p1 & 0xFF, (p1 >> 8) & 0x7F, (p1 >> 16) & 0x7F)

        self._proc = self.proc_t(proc)
        res = self.dll.midiInOpen(ctypes.byref(self.handle), ctypes.c_uint(index),
                                  ctypes.cast(self._proc, ctypes.c_void_p), ctypes.c_size_t(0),
                                  ctypes.c_uint(self.CALLBACK_FUNCTION))
        if res != 0:
            self._proc = None
            return False
        self.dll.midiInStart(self.handle)
        return True

    def close(self) -> None:
        if self._proc is not None:
            self.dll.midiInStop(self.handle)
            self.dll.midiInReset(self.handle)
            self.dll.midiInClose(self.handle)
            self._proc = None


class _RtMidi:
    def __init__(self) -> None:
        import rtmidi  # optional dependency

        self.mod = rtmidi
        self.port = None

    def devices(self) -> list[str]:
        return list(self.mod.MidiIn().get_ports())

    def open(self, index: int, handler: Handler) -> bool:
        self.port = self.mod.MidiIn()
        self.port.open_port(index)

        def cb(event, _data=None):
            msg = event[0]
            if len(msg) >= 3:
                handler(msg[0], msg[1], msg[2])

        self.port.set_callback(cb)
        return True

    def close(self) -> None:
        if self.port is not None:
            self.port.close_port()
            self.port = None


class MidiInput:
    def __init__(self) -> None:
        self.backend = None
        try:
            self.backend = _WinMM() if sys.platform == "win32" else _RtMidi()
        except Exception:
            self.backend = None
        self.current = -1

    @property
    def available(self) -> bool:
        return self.backend is not None

    def devices(self) -> list[str]:
        try:
            return self.backend.devices() if self.backend else []
        except Exception:
            return []

    def open(self, index: int, handler: Handler) -> bool:
        self.close()
        if not self.backend or index < 0:
            return False
        try:
            ok = self.backend.open(index, handler)
        except Exception:
            ok = False
        self.current = index if ok else -1
        return ok

    def close(self) -> None:
        if self.backend and self.current >= 0:
            try:
                self.backend.close()
            except Exception:
                pass
        self.current = -1
