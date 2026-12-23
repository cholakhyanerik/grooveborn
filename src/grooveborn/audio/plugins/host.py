"""Glue between plug-in instances and the engine.

``PluginInstrument`` and ``PluginEffect`` look like the built-in Instrument and
Effect classes to the engine: same method names, called from the same threads.
Parameter ids are kept as strings in the project (``str(param_id)``); VST3 values
are normalised 0..1, CLAP values are plain values.
"""

import base64
import json
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from itertools import count

import numpy as np

from grooveborn.audio.instruments import ALL_OFF, KILL, NOTE_OFF, NOTE_ON
from grooveborn.audio.plugins.base import PluginError, PluginInfo, PluginInstance, Transport
from grooveborn.core.devices import MAX_LISTED_PARAMS, PLUGIN, PLUGIN_TEXT
from grooveborn.core.model import Device, is_number

SILENT_BLOCKS = 400  # let an instrument rest after ~4 s of silence (at 512-frame blocks), see PluginInstrument
NOT_SCANNED = "not-scanned"  # PluginDevice.error: the user's plug-in scan didn't find this plug-in

type PluginLookup = Callable[[PluginInfo], PluginInfo | None]



def load_plugin(info: PluginInfo, sr: float, max_block: int, offline: bool = False) -> PluginInstance:
    if info.format == "clap":
        from grooveborn.audio.plugins.clap import ClapInstance

        return ClapInstance(info, sr, max_block)
    if info.format == "vst3":
        from grooveborn.audio.plugins.vst3 import Vst3Instance

        return Vst3Instance(info, sr, max_block, offline)
    raise PluginError(f"Unknown plug-in format: {info.format}")


def device_info(d: Device) -> PluginInfo:
    def g(key: str, default: str = "") -> str:
        value = d.data.get(key, default)
        return value if isinstance(value, str) else default  # project data: anything but text is ignored

    return PluginInfo(g("format"), g("path"), g("uid"), g("name", "?"), g("vendor"),
                      g("role", "effect") == "instrument", g("version"))


def plugin_device(info: PluginInfo, role: str | None = None) -> Device:
    from grooveborn.core.model import new_id

    role = role or ("instrument" if info.instrument else "effect")
    return Device(new_id(), PLUGIN, {}, {"format": info.format, "path": info.path, "uid": info.uid,
                                         "name": info.name, "vendor": info.vendor, "version": info.version,
                                         "role": role})


class PluginDevice:
    kind = PLUGIN

    def __init__(self, sr: int, device: Device, tbox: Transport, max_block: int, offline: bool,
                 saved_state: bytes | None, lookup: PluginLookup | None = None) -> None:
        self.sr = sr
        self.device_id = device.id
        self.tbox = tbox
        self.error = ""
        self.inst: PluginInstance | None = None
        self.values: dict[str, float] = {}
        self.ranges: dict[str, tuple[float, float]] = {}  # of every parameter the plug-in has, listed or not
        self.pending: deque = deque()  # (param id, value) to send with the next block
        self.mirror: dict[int, float] = {}  # host-side changes to show in the plug-in GUI
        self.max_block = max_block
        self.offline = offline  # an export's copy: it has the same device id as the one in the window
        self.silent = 0
        wanted = device_info(device)
        try:
            found = lookup(wanted) if lookup else None
        except (AttributeError, KeyError, TypeError, ValueError):  # a broken registry entry: bypassed, rebuild goes on
            found = None
        if found is None:  # not in the user's scan: never load the path the project names
            self.error = NOT_SCANNED
            return
        try:
            self.inst = load_plugin(replace(wanted, path=found.path), sr, max_block, offline)
        except Exception as exc:  # missing file, wrong architecture, plug-in refused to load…
            self.error = str(exc) or type(exc).__name__
            return
        state = saved_state
        if state is None and device.data.get("state"):
            try:
                state = base64.b64decode(device.data["state"])
            except (TypeError, ValueError):  # not base64 text (a damaged or crafted file): default state
                state = None
        if state:
            try:
                self.inst.set_state(state)
            except Exception as exc:
                self.error = f"state: {exc}"
        self._publish(device)

    def _publish(self, device: Device) -> None:
        """Store parameter info in the device (for UI and automation) and read current values."""
        inst = self.inst
        usable = [p for p in inst.params() if is_number(p.default) and is_number(p.hi - p.lo)]  # neither NaN nor endless
        self.ranges = {str(p.id): (p.lo, p.hi) for p in usable}
        params = [p for p in usable if not p.hidden][:MAX_LISTED_PARAMS]
        pinfo = [[p.id, p.name, p.lo, p.hi, p.default, p.steps, int(p.automatable)] for p in params]
        raw = json.dumps(pinfo, ensure_ascii=False, separators=(",", ":"))
        if device.data.get("pinfo") != raw:
            device.data["pinfo"] = raw
        device.data["fmt"] = inst.info.format
        for p in params:
            v = float(inst.get_param(p.id))
            v = v if is_number(v) else p.default  # a NaN would reach the knobs and the project file
            self.values[str(p.id)] = v
            device.params[str(p.id)] = v
        if not self.offline:
            PLUGIN_TEXT[device.id] = lambda pid, v, i=inst: i.param_text(int(pid), v)

    # ---- UI thread -----------------------------------------------------------------------------
    def update(self, device: Device, samples=None) -> None:
        self.set_params(device.params)

    def _accepted(self, pid: str, value: float) -> float | None:
        """`value` in the parameter's range, or None for a NaN or a parameter the plug-in doesn't have: ids and values
        come from the project file, and native code may not check them."""
        value, lo_hi = float(value), self.ranges.get(pid)
        return min(max(value, lo_hi[0]), lo_hi[1]) if lo_hi and is_number(value) else None

    def set_params(self, params: dict[str, float]) -> None:
        for k, v in params.items():
            if self.values.get(k) != v:
                self.values[k] = v
                sent = self._accepted(k, v)
                if sent is not None:
                    self.pending.append((int(k), sent))
                    self.mirror[int(k)] = sent  # idle() shows it: an export runs this outside the UI thread

    def set_tempo(self, bpm: float) -> None:
        pass

    def state(self) -> bytes | None:
        if self.inst is None:
            return None
        try:
            return self.inst.get_state()
        except Exception:
            return None

    def idle(self) -> list[tuple[str, float]]:
        """Main-thread housekeeping. Returns parameter changes made in the plug-in GUI."""
        inst = self.inst
        if inst is None:
            return []
        inst.idle()
        out = []
        while inst.out_params:
            pid, v = inst.out_params.popleft()
            self.values[str(pid)] = v
            out.append((str(pid), v))
        if self.mirror:
            m, self.mirror = self.mirror, {}
            for pid, v in m.items():
                inst.set_param_ui(pid, v)
        return out

    def destroy(self) -> None:
        self.ranges = {}  # nothing is sent any more
        if self.inst is not None:
            self.inst.destroy()
            self.inst = None
        if not self.offline:
            PLUGIN_TEXT.pop(self.device_id, None)

    # ---- audio thread ---------------------------------------------------------------------------
    def reset(self) -> None:
        inst = self.inst
        if inst is not None:
            inst.reset()

    def set_param(self, pid: str, value: float) -> None:
        """Automation (audio thread)."""
        if self.values.get(pid) != value:
            self.values[pid] = value
            sent = self._accepted(pid, value)
            if sent is not None:
                self.pending.append((int(pid), sent))
                self.mirror[int(pid)] = sent

    def _params(self) -> list:
        out = []
        while self.pending:
            pid, v = self.pending.popleft()
            out.append((0, pid, v))
        return out

    def _run(self, inst: PluginInstance, inp, n: int, notes: list, params: list) -> np.ndarray:
        mb = self.max_block
        if n <= mb:
            return inst.process(inp, n, notes, params, self.tbox)
        out = np.zeros((n, 2))
        t = self.tbox
        for c0 in range(0, n, mb):
            m = min(mb, n - c0)
            sub_notes = [(o - c0, *rest) for o, *rest in notes if c0 <= o < c0 + m]
            out[c0:c0 + m] = inst.process(None if inp is None else inp[c0:c0 + m], m, sub_notes,
                                          params if c0 == 0 else [], t)
        return out


class PluginInstrument(PluginDevice):
    _ids = count(1)

    def __init__(self, sr, device, tbox, max_block, offline, saved_state, lookup=None) -> None:
        super().__init__(sr, device, tbox, max_block, offline, saved_state, lookup)
        self.notes: dict = {}  # engine note key -> (pitch, note id)
        self.voices = self.notes  # engine/UI code checks `.voices` for activity

    @property
    def active(self) -> bool:
        return bool(self.notes)

    def kill_all(self) -> None:
        self.reset()  # `notes` stays: the plug-in still has to hear that they are over (`Engine.reset_dsp`)

    def process(self, n: int, events: list) -> np.ndarray | None:
        notes = []
        for off, typ, key, pitch, vel in events:
            off = min(off, n - 1)  # a loop that ends with the block: a plug-in may ignore what comes after it
            if typ == NOTE_ON:
                old = self.notes.pop(key, None)
                if old:
                    notes.append((off, False, old[0], 0.0, old[1]))
                nid = next(self._ids) & 0x7FFFFFFF
                self.notes[key] = (pitch, nid)
                notes.append((off, True, pitch, vel, nid))
            elif typ == NOTE_OFF:
                old = self.notes.pop(key, None)
                if old:
                    notes.append((off, False, old[0], 0.0, old[1]))
            elif typ in (ALL_OFF, KILL):
                for p, nid in self.notes.values():
                    notes.append((off, False, p, 0.0, nid))
                self.notes.clear()
        inst = self.inst
        if inst is None:
            return None
        params = self._params()
        by_itself = self.tbox.playing or inst.editor_open  # a groove box, or the keyboard in the plug-in's window
        if not (notes or params or self.notes or by_itself) and self.silent > SILENT_BLOCKS:
            return None
        out = self._run(inst, None, n, notes, params)
        if self.notes or np.abs(out).max() > 1e-6:
            self.silent = 0
        else:
            self.silent += 1
        return out if self.silent <= SILENT_BLOCKS else None  # so the track's effects can rest, too


class PluginEffect(PluginDevice):
    def process(self, x: np.ndarray) -> np.ndarray:
        inst = self.inst
        return x if inst is None else self._run(inst, x, len(x), [], self._params())


def create_plugin(role: str, sr: int, device: Device, tbox: Transport, max_block: int, offline: bool,
                  saved_state: bytes | None, lookup: PluginLookup | None = None):
    cls = PluginInstrument if role == "instrument" else PluginEffect
    return cls(sr, device, tbox, max_block, offline, saved_state, lookup)
