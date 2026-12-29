"""Real-time audio engine.

Timing follows the project's tempo map (tempo automation): every beat position
is converted to an absolute sample position when the timeline is compiled.

Threading model (lock-free on the audio path):
  * The UI thread owns the Project. After an edit it calls ``rebuild()`` (timing
    changes) or ``sync_params()`` (knob moves). Both prepare new objects and
    swap them in with a single reference assignment.
  * The audio callback reads ``self._snap`` / ``self._order`` once per block
    and never touches the Project.
  * Live notes (computer keyboard, MIDI input) go through a deque.
  * Plug-ins (CLAP/VST3) are created and destroyed on the UI thread only.
"""

import base64
import math
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np
lazy import sounddevice as sd

from grooveborn.audio import dsp
from grooveborn.audio.effects import Effect, create_effect
from grooveborn.audio.instruments import ALL_OFF, KILL, NOTE_OFF, NOTE_ON, Instrument, create_instrument
from grooveborn.audio.plugins.base import Transport
from grooveborn.audio.plugins.host import PluginDevice, PluginLookup, create_plugin
from grooveborn.audio.recording import CountIn, RecordingResult, Region, Take, count_in, outside
from grooveborn.audio.samples import SampleStore
from grooveborn.audio.warp import WarpCache, WarpEntry
from grooveborn.core.devices import PLUGIN, forget_plugin_lists
from grooveborn.core.model import AUDIO, BUS, INSTRUMENT, AudioClip, Device, MidiClip, Project, Track
from grooveborn.core.tempo import TempoMap
from grooveborn.core.timeline import MAX_NOTES, clip_notes

TAIL_SECONDS = 12.0  # keep processing effects this long after a track goes silent
MIN_LOOP = 256  # samples: a shorter loop isn't looped, it would cut every block into hundreds of pieces
RUNAWAY = 1e15  # a level no chain of effects reaches unless each one feeds an endless gain; past it come inf and NaN


class WarpMemoryError(MemoryError):
    """The audio files `names` can't be warped for an export: there isn't enough memory for all warped clips."""

    def __init__(self, names: list[str]) -> None:
        super().__init__(", ".join(names))
        self.names = names


@dataclass(slots=True)
class TrackPlan:
    """Compiled, read-only timeline data of one track (absolute sample positions)."""

    id: str
    kind: str
    on: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int64))
    off_sorted: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int64))
    off_order: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int64))
    pitch: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int64))
    vel: np.ndarray = field(default_factory=lambda: np.zeros(0))
    audio: list = field(default_factory=list)  # (start, end, frames|WarpEntry, src_offset, gain, fade_in, fade_out)
    automation: list = field(default_factory=list)  # (target, xs_samples, ys)


@dataclass(slots=True)
class Snapshot:
    bpm: float = 120.0
    tm: TempoMap = field(default_factory=lambda: TempoMap(120.0))
    sr: int = 48000
    numerator: int = 4
    denominator: int = 4
    beats_per_bar: float = 4.0
    loop_on: bool = False
    loop_start: int = 0
    loop_end: int = 0
    plans: list = field(default_factory=list)  # non-bus tracks first, then buses
    master_automation: list = field(default_factory=list)

    def sample(self, beats):
        """Absolute sample position(s) of beat position(s)."""
        return np.round(np.asarray(self.tm.seconds(beats)) * self.sr).astype(np.int64)

    def beat(self, sample: float) -> float:
        return float(self.tm.beats(sample / self.sr))


class TrackRuntime:
    """Persistent DSP state of a track (survives rebuilds)."""

    def __init__(self, track_id: str, kind: str) -> None:
        self.id, self.kind = track_id, kind
        self.instrument: Instrument | None = None
        self.inst_id = ""
        self.effects: list[tuple[str, Effect, bool]] = []
        self.gain = 1.0
        self.gl = self.gr = 1.0
        self.volume_db = 0.0
        self.pan = 0.0
        self.audible = True
        self.direct = True  # False: heard only through soloed buses that it feeds
        self.sends: list[tuple[str, float]] = []
        self.peak = np.zeros(2)
        self.tail_left = 0
        self.runaway = False  # the effects' output was past RUNAWAY: their memory may hold NaN for good

    def level(self, buf: np.ndarray) -> None:
        """Take the block's peak level. A runaway one is silenced here, before it reaches a bus or the master."""
        peak = np.abs(buf).max(axis=0)
        if not (peak[0] < RUNAWAY and peak[1] < RUNAWAY):  # a NaN compares false too
            self.runaway = True
            buf.fill(0.0)
            peak.fill(0.0)
        np.maximum(self.peak, peak, out=self.peak)

    def apply_mix(self) -> None:
        self.gl, self.gr = dsp.balance(self.pan)
        self.gain = dsp.db_to_lin(self.volume_db) if self.audible else 0.0


class Engine:
    def __init__(self, store: SampleStore, sr: int = 48000, block: int = 512, realtime: bool = True) -> None:
        self.store = store
        self.sr = sr
        self.block = block
        self.realtime = realtime
        self.playing = False
        self.tail = False  # the music has ended (`finish`)
        self.pos = 0
        self.metronome = False
        self.metronome_gain = 0.5
        self.bypass_master_fx = False
        self._snap = Snapshot()
        self._order: list[tuple[TrackPlan, TrackRuntime]] = []
        self.runtimes: dict[str, TrackRuntime] = {}
        self.master = TrackRuntime("master", "master")
        self.live: deque = deque()
        self.live_target = ""
        self._all_off = False
        self._clicks: list[list] = []
        self._click_hi, self._click_lo = self._make_clicks()
        self._preview: list | None = None
        self.cpu = 0.0
        self.stream = None
        self.in_stream = None
        self.error = ""
        self.device_name = ""
        self.input_device = None
        self.output_device = None
        self.recording = False
        self._take: Take | None = None
        self._count: CountIn | None = None  # the metronome counts, and the transport waits for its end
        self.latency = 0.0
        self.tbox = Transport()  # shared with plug-ins, refreshed every block
        self.warp = WarpCache()
        self._sample_names: dict[str, str] = {}  # path -> name, for `unwarped`
        self._notes_left = MAX_NOTES  # that the rebuild going on may still expand
        self.saved_states: dict[str, bytes] = {}  # plug-in state of removed devices (undo restores it)
        self.plugin_errors: dict[str, str] = {}
        self.plugin_lookup: PluginLookup | None = None  # the user's scanned plug-ins; None loads none
        self._tempo_now = 0.0

    # ---- helpers -------------------------------------------------------------
    def _make_clicks(self):
        t = np.arange(int(self.sr * 0.03)) / self.sr
        env = np.exp(-t * 160)
        hi = np.sin(2 * np.pi * 1760 * t) * env
        lo = np.sin(2 * np.pi * 1175 * t) * env * 0.7
        return np.repeat(hi[:, None], 2, axis=1), np.repeat(lo[:, None], 2, axis=1)

    @property
    def snapshot(self) -> Snapshot:
        return self._snap

    def beat(self) -> float:
        return self._snap.beat(self.pos)

    def seconds(self) -> float:
        return self.pos / self.sr

    def beat_to_sample(self, beat: float) -> int:
        return int(self._snap.sample(beat))

    def sample_to_beat(self, sample: float) -> float:
        return self._snap.beat(sample)

    def tempo_now(self) -> float:
        return self._snap.tm.bpm_at(self.beat())

    # ---- project -> engine -----------------------------------------------------
    def rebuild(self, p: Project) -> None:
        """Recompile timeline data and synchronise devices. UI thread only."""
        self.warp.begin()
        self._sample_names = {s.path: s.name for s in p.samples.values()}
        self._notes_left = MAX_NOTES
        tm = p.tempo_map()
        base = Snapshot(p.bpm, tm, self.sr, p.numerator, p.denominator, p.beats_per_bar())
        any_solo, buses = any(t.solo for t in p.tracks), {b.id: b for b in p.buses()}
        ordered = [t for t in p.tracks if t.kind != BUS] + [t for t in p.tracks if t.kind == BUS]
        runtimes: dict[str, TrackRuntime] = {}
        order = []
        try:
            for t in ordered:
                rt = runtimes[t.id] = self.runtimes.get(t.id) or TrackRuntime(t.id, t.kind)
                self._sync_devices(rt, t, p)
                self._sync_mix(rt, t, buses, any_solo)
                order.append((self._compile(t, p, base), rt))
            self._sync_devices(self.master, p.master, p)
            self._sync_mix(self.master, p.master, buses, False)
        except Exception:  # out of memory, say: `Document.reset()` goes back to the project that was open
            for tid, rt in runtimes.items():
                if tid not in self.runtimes:
                    self._release_devices(rt)
            raise
        for tid, rt in self.runtimes.items():  # removed tracks release their plug-ins
            if tid not in runtimes:
                self._release_devices(rt)
        self.warp.end()
        base.loop_start, base.loop_end = int(base.sample(p.loop_start)), int(base.sample(p.loop_end))
        base.loop_on = p.loop_enabled and base.loop_end - base.loop_start >= MIN_LOOP
        base.plans = [pl for pl, _ in order]
        base.master_automation = self._compile_automation(p.master, base)
        old_tm, take = self._snap.tm, self._take
        if old_tm.bpm != tm.bpm or old_tm.points != tm.points:  # tempo edit: keep the musical position
            def moved(pos: int) -> int:
                return max(0, round(tm.seconds(old_tm.beats(pos / self.sr)) * self.sr))

            self.pos = moved(self.pos)
            if take is not None:
                take.retime(moved)
        if take is not None and take.punch is not None and base.loop_end > base.loop_start:  # the region was moved
            take.punch = (base.loop_start, base.loop_end)
        self.runtimes = runtimes
        self._order = order
        self._snap = base

    def sync_params(self, p: Project) -> None:
        """Cheap update of mixer and device parameters (no recompilation)."""
        any_solo, buses = any(t.solo for t in p.tracks), {b.id: b for b in p.buses()}
        for t in p.tracks:
            rt = self.runtimes.get(t.id)
            if rt is None:
                continue
            self._sync_mix(rt, t, buses, any_solo)
            self._sync_device_params(rt, t)
        self._sync_mix(self.master, p.master, buses, False)
        self._sync_device_params(self.master, p.master)

    @property
    def unwarped(self) -> list[str]:
        """Names of the audio files whose warped clips are silent, because there is no memory for them."""
        return sorted(self._sample_names.get(path, "?") for path in list(self.warp.starved))

    def forget(self) -> None:
        """Let go of the project before another one opens, so that nothing of it lives on there: the same file opened
        again has the same ids, and its plug-ins would keep a state that was never saved. UI thread only."""
        for rt in [*self.runtimes.values(), self.master]:
            self._release_devices(rt)
        self.runtimes = {}
        self.saved_states.clear()
        self.plugin_errors.clear()
        self.warp.clear()
        forget_plugin_lists()

    # ---- plug-ins (UI thread) ----------------------------------------------------------
    def _new_plugin(self, d: Device, role: str):
        max_block = self.block if self.realtime else max(self.block, 4096)
        w = create_plugin(role, self.sr, d, self.tbox, max_block, not self.realtime, self.saved_states.pop(d.id, None),
                          self.plugin_lookup)
        if w.error:
            self.plugin_errors[d.id] = w.error
        else:
            self.plugin_errors.pop(d.id, None)
        return w

    def _drop(self, dev_id: str, obj) -> None:
        if isinstance(obj, PluginDevice):
            st = obj.state()
            if st:
                self.saved_states[dev_id] = st
            obj.destroy()

    def _release_devices(self, rt: TrackRuntime) -> None:
        self._drop(rt.inst_id, rt.instrument)
        for did, eff, _ in rt.effects:
            self._drop(did, eff)
        rt.instrument, rt.inst_id, rt.effects = None, "", []

    def plugins(self) -> list[tuple[str, PluginDevice]]:
        out = []
        for rt in [*self.runtimes.values(), self.master]:
            if isinstance(rt.instrument, PluginDevice):
                out.append((rt.inst_id, rt.instrument))
            out += [(did, e) for did, e, _ in rt.effects if isinstance(e, PluginDevice)]
        return out

    def plugin(self, device_id: str) -> PluginDevice | None:
        return next((w for did, w in self.plugins() if did == device_id), None)

    def plugin_idle(self) -> list[tuple[str, str, float]]:
        """Main-thread plug-in housekeeping; returns GUI parameter edits (device id, param id, value)."""
        out = []
        for did, w in self.plugins():
            out += [(did, pid, v) for pid, v in w.idle()]
        return out

    def collect_plugin_states(self, p: Project) -> None:
        """Write current plug-in states into the project's devices (before save/export/copy)."""
        live = dict(self.plugins())
        for t in p.all_tracks():
            for d in ([t.instrument] if t.instrument else []) + t.effects:
                if d.kind != PLUGIN:
                    continue
                w = live.get(d.id)
                st = w.state() if w is not None else self.saved_states.get(d.id)
                if st:
                    d.data["state"] = base64.b64encode(st).decode("ascii")

    def shutdown(self) -> None:
        """Close the stream and destroy all plug-in instances (UI thread)."""
        self.close_stream()
        self.warp.close()
        for rt in [*self.runtimes.values(), self.master]:
            self._release_devices(rt)

    def _sync_devices(self, rt: TrackRuntime, t: Track, p: Project) -> None:
        d = t.instrument
        if d is None:
            self._drop(rt.inst_id, rt.instrument)
            rt.instrument, rt.inst_id = None, ""
        elif rt.instrument is None or rt.inst_id != d.id or rt.instrument.kind != d.kind:
            self._drop(rt.inst_id, rt.instrument)
            rt.instrument = self._new_plugin(d, "instrument") if d.kind == PLUGIN else \
                create_instrument(self.sr, d, self.store, p.samples)
            rt.inst_id = d.id
        else:
            rt.instrument.update(d, p.samples)
        old = {did: eff for did, eff, _ in rt.effects}
        if rt.runaway:  # start them afresh: a NaN in a filter or an echo would never leave it
            rt.runaway = False
            for did, eff in old.items():
                self._drop(did, eff)
            old = {}
        new = []
        bpm = self._snap.tm.bpm_at(self.beat()) if self._snap.tm.points else p.bpm
        for d in t.effects:
            eff = old.pop(d.id, None)
            if eff is not None and eff.kind != d.kind:
                self._drop(d.id, eff)
                eff = None
            if eff is None:
                eff = self._new_plugin(d, "effect") if d.kind == PLUGIN else create_effect(d.kind, self.sr, d.params)
            else:
                eff.set_params(d.params)
            eff.set_tempo(bpm)
            new.append((d.id, eff, d.enabled))
        for did, eff in old.items():
            self._drop(did, eff)
        rt.effects = new
        if new:
            rt.tail_left = max(rt.tail_left, 0)

    def _sync_device_params(self, rt: TrackRuntime, t: Track) -> None:
        if rt.instrument is not None and t.instrument is not None:
            rt.instrument.set_params(t.instrument.params)
        devs = {d.id: d for d in t.effects}
        new = []
        for did, eff, _en in rt.effects:
            d = devs.get(did)
            if d is not None:
                eff.set_params(d.params)
                new.append((did, eff, d.enabled))
            else:
                new.append((did, eff, _en))
        rt.effects = new

    def _sync_mix(self, rt: TrackRuntime, t: Track, buses: dict[str, Track], any_solo: bool) -> None:
        rt.volume_db, rt.pan = t.volume_db, t.pan
        sends = [(bid, lvl) for bid, lvl in t.sends.items() if bid in buses and lvl > 1e-4 and bid != t.id]
        rt.direct = not any_solo or t.solo or t.kind in (BUS, "master")
        if not rt.direct:
            sends = [(bid, lvl) for bid, lvl in sends if buses[bid].solo]
        rt.audible = not t.mute and (rt.direct or bool(sends))
        rt.apply_mix()
        rt.sends = sends

    def _compile_automation(self, t: Track, snap: Snapshot) -> list:
        out = []
        for lane in t.automation:
            if lane.points:
                pts = sorted(lane.points)
                xs = snap.sample(np.array([b for b, _ in pts])).astype(np.float64)
                out.append((lane.target, xs, np.array([v for _, v in pts])))
        return out

    def _compile(self, t: Track, p: Project, snap: Snapshot) -> TrackPlan:
        plan = TrackPlan(t.id, t.kind)
        plan.automation = self._compile_automation(t, snap)
        if t.kind == INSTRUMENT:
            notes = []
            for c in t.clips:
                if isinstance(c, MidiClip) and not c.muted and c.pattern_id in p.patterns:
                    found = clip_notes(c, p.patterns[c.pattern_id], most=self._notes_left)
                    self._notes_left -= len(found)
                    notes += found
            if notes:
                arr = np.array(notes)  # start, length, pitch, velocity
                on = snap.sample(arr[:, 0])
                off = np.maximum(on + 1, snap.sample(arr[:, 0] + arr[:, 1]))
                order = np.argsort(on, kind="stable")
                plan.on, off = on[order], off[order]
                plan.pitch = arr[order, 2].astype(np.int64)
                plan.vel = arr[order, 3]
                plan.off_order = np.argsort(off, kind="stable")
                plan.off_sorted = off[plan.off_order]
        elif t.kind == AUDIO:
            for c in t.clips:
                if not isinstance(c, AudioClip) or c.muted:
                    continue
                s = p.samples.get(c.sample_id)
                sd_ = self.store.load(s.path) if s else None
                if sd_ is None:
                    continue
                start = int(snap.sample(c.start))
                fades = (dsp.db_to_lin(c.gain_db), int(c.fade_in * self.sr), int(c.fade_out * self.sr))
                if c.warped:
                    end = int(snap.sample(p.clip_end(c)))
                    # Render only as far as the audio reaches: what follows is silence, however long the clip claims to be
                    left = len(sd_.frames) / self.sr - c.source_offset  # seconds
                    n = (end if left >= c.duration else int(snap.sample(c.start + left * c.source_bpm / 60.0))) - start
                    if end <= start or n <= 0:
                        continue
                    entry = self.warp.get(sd_.frames, s.path, c, snap.tm, self.sr, start, n)
                    if entry is not None:
                        plan.audio.append((start, end, entry, 0, *fades))
                else:
                    n = round(c.duration * self.sr)  # a clip's edges are whole samples, but their seconds are rounded
                    plan.audio.append((start, start + n, sd_.frames, round(c.source_offset * self.sr), *fades))
            plan.audio.sort(key=lambda a: a[0])
        return plan

    # ---- transport (UI thread) ---------------------------------------------------
    def play(self, count_in_bars: int = 0) -> None:
        """Start at the current position, after so many bars of metronome."""
        snap, self.tail = self._snap, False
        self._count = count_in(self.beat(), self.tempo_now(), (snap.numerator, snap.denominator), count_in_bars,
                               self.sr) if count_in_bars > 0 else None
        self.playing = True

    @property
    def count_beats(self) -> int:
        """Beats that the count-in has left; 0 when nothing is counted."""
        count = self._count
        return count.beats_left if count is not None else 0

    def finish(self) -> None:
        """The music ends here (offline renders): what sounds rings out, still shaped by effects and automation."""
        self.tail = self._all_off = True

    def stop(self) -> None:
        self.playing = False
        self._count = None
        self._all_off = True

    def set_position(self, beat: float) -> None:
        self.pos = max(0, int(self._snap.sample(max(0.0, beat))))
        self._all_off = True

    def panic(self) -> None:
        self.live.append(("*", KILL, None, 0, 0.0))

    def note(self, track_id: str, on: bool, pitch: int, velocity: float = 0.8) -> None:
        """Play a live note (keyboard, MIDI input, piano-roll preview)."""
        key = ("live", track_id, pitch)
        self.live.append((track_id, NOTE_ON if on else NOTE_OFF, key, pitch, velocity))
        take, count = self._take, self._count
        if take is not None and track_id in take.midi_tracks:
            left = count.left if count is not None else 0
            if on:
                take.press(track_id, pitch, velocity, self.pos, left)
            else:
                take.release(track_id, pitch, self.pos - left, self._turn(take))

    def preview(self, frames: np.ndarray | None, gain: float = 0.8) -> None:
        self._preview = None if frames is None else [frames, 0, gain]

    # ---- audio processing ------------------------------------------------------------
    def _events(self, plan: TrackPlan, segs, punch: Region | None = None) -> list:
        """The notes that begin and end in this block. Those that begin in the region `punch` are being replaced."""
        ev = []
        for s, m, o in segs if punch is None else outside(segs, punch):
            i0, i1 = np.searchsorted(plan.on, (s, s + m))
            for k in range(i0, i1):
                ev.append((o + int(plan.on[k] - s), NOTE_ON, int(k), int(plan.pitch[k]), float(plan.vel[k])))
        for s, m, o in segs:
            j0, j1 = np.searchsorted(plan.off_sorted, (s, s + m))
            for k in range(j0, j1):
                idx = int(plan.off_order[k])
                ev.append((o + int(plan.off_sorted[k] - s), NOTE_OFF, idx, int(plan.pitch[idx]), 0.0))
        return ev

    def _audio(self, plan: TrackPlan, segs, frames: int) -> np.ndarray | None:
        buf = None
        for s, m, o in segs:
            e = s + m
            for cs, ce, data, so, g, fi, fo in plan.audio:
                if cs >= e:
                    break
                if isinstance(data, WarpEntry):
                    data = data.frames
                a, b = max(s, cs), min(e, ce)
                if a >= b:
                    continue
                src0 = so + (a - cs)
                if src0 < 0:  # the clip begins before its audio does; a negative index would play the file's end
                    a, src0 = min(a - src0, b), 0
                chunk = data[src0:src0 + (b - a)]
                k = len(chunk)
                if k <= 0:
                    continue
                if buf is None:
                    buf = np.zeros((frames, 2))
                gain = g
                if fi > 0 or fo > 0:
                    t = (a - cs) + np.arange(k)
                    env = np.ones(k)
                    if fi > 0:
                        env *= np.clip(t / fi, 0.0, 1.0)
                    if fo > 0:
                        env *= np.clip((ce - cs - t) / fo, 0.0, 1.0)
                    gain = (env * g)[:, None]
                start = o + (a - s)
                buf[start:start + k] += chunk * gain
        return buf

    def _apply_automation(self, rt: TrackRuntime, automation: list, at: float) -> None:
        changed = False
        for target, xs, ys in automation:
            v = float(np.interp(at, xs, ys))
            if target == "volume":
                rt.volume_db, changed = v, True
            elif target == "pan":
                rt.pan, changed = v, True
            elif target.startswith("dev:"):
                _, did, pid = target.split(":", 2)
                if rt.instrument is not None and rt.inst_id == did:
                    rt.instrument.set_param(pid, v)
                else:
                    for edid, eff, _ in rt.effects:
                        if edid == did:
                            eff.set_param(pid, v)
        if changed:
            rt.apply_mix()

    def _click(self, at: int, first_of_bar: bool) -> None:
        self._clicks.append([self._click_hi if first_of_bar else self._click_lo, at, 0])

    def _metronome(self, segs, snap: Snapshot) -> None:
        """A click on every beat of the time signature: six in a bar of 6/8, seven in one of 7/8."""
        unit = 4.0 / snap.denominator
        for s, m, o in segs:
            k = math.floor(snap.beat(s) / unit)  # a beat rounded up to the sample `s` seems to be just before it
            while (ks := int(snap.sample(k * unit))) < s + m:
                if ks >= s:
                    self._click(o + ks - s, k % snap.numerator == 0)
                k += 1

    def _mix_clicks(self, out: np.ndarray) -> None:
        n = len(out)
        keep = []
        for c in self._clicks:
            buf, start, src = c
            take = min(n - start, len(buf) - src)
            if take > 0:
                out[start:start + take] += buf[src:src + take] * self.metronome_gain
                src += take
            if src < len(buf):
                keep.append([buf, 0, src])
        self._clicks = keep

    def process(self, frames: int) -> np.ndarray:
        t0 = time.perf_counter()
        count = self._count
        if count is None or not self.playing:
            out = self._block(frames, t0)
        elif count.left > frames:
            out = self._block(frames, t0, count)
        else:  # the count ends inside this block: the music starts on its own sample
            lead = count.left
            before = self._block(lead, t0, count)
            self._count = None
            out = np.concatenate([before, self._block(frames - lead, t0 + lead / self.sr)]) if lead < frames else before
        if self.realtime:
            load = (time.perf_counter() - t0) / (frames / self.sr)
            self.cpu = self.cpu * 0.9 + load * 0.1
        return out

    def _block(self, frames: int, now: float, count: CountIn | None = None) -> np.ndarray:
        """The next `frames` samples; `now` is when they were asked for. While `count` counts, the transport waits."""
        snap, order, master = self._snap, self._order, self.master
        playing = self.playing and count is None
        take = self._take
        punch = take.punch if take is not None else None
        loop_on = snap.loop_on and punch is None  # the loop region is the punch region now: the song goes on behind it
        all_off = self._all_off
        self._all_off = False
        live: dict[str, list] = {}
        while self.live:
            tid, typ, key, pitch, vel = self.live.popleft()
            live.setdefault(tid, []).append((0, typ, key, pitch, vel))

        segs, wraps = [], []
        if playing:
            pos, remaining, off = self.pos, frames, 0
            while remaining > 0:
                looping = loop_on and pos < snap.loop_end  # from behind the loop the song just goes on
                m = min(remaining, snap.loop_end - pos) if looping else remaining
                segs.append((pos, m, off))
                pos += m
                off += m
                remaining -= m
                if looping and pos >= snap.loop_end:
                    pos = snap.loop_start
                    wraps.append(off)
            self.pos = pos
            if take is not None:
                take.moves(segs[0][0], pos, frames, now)
        block_pos = segs[0][0] if segs else self.pos
        if self.tail:
            segs = []  # no more notes and clips
        self._update_transport(snap, playing, block_pos, loop_on)

        out = np.zeros((frames, 2))
        bus_in: dict[str, np.ndarray] = {}
        tail_len = int(TAIL_SECONDS * self.sr)
        kill_all = "*" in live
        for plan, rt in order:
            buf = None
            replaced = punch if punch is not None and plan.id in take.tracks else None
            if plan.kind == INSTRUMENT and rt.instrument is not None:
                ev = self._events(plan, segs, replaced) if segs else []
                for w in wraps:
                    ev.append((w, ALL_OFF, None, 0, 0.0))
                if all_off:
                    ev.append((0, ALL_OFF, None, 0, 0.0))
                if kill_all:
                    ev.append((0, KILL, None, 0, 0.0))
                ev += live.get(plan.id, ())
                if ev:
                    ev.sort(key=lambda e: (e[0], 0 if e[1] in (ALL_OFF, KILL) else 1 + e[1]))
                self.tbox.playing = playing and not self.tail  # a groove box stops with the music, effects go on
                buf = rt.instrument.process(frames, ev)
                self.tbox.playing = playing
            elif plan.kind == AUDIO and segs and plan.audio:
                buf = self._audio(plan, segs if replaced is None else outside(segs, replaced), frames)
            elif plan.kind == BUS:
                buf = bus_in.pop(plan.id, None)
            if buf is None:
                if rt.tail_left <= 0 or not rt.effects:
                    rt.peak *= 0.0
                    continue
                buf = np.zeros((frames, 2))
                rt.tail_left -= frames
            else:
                rt.tail_left = tail_len
            if playing and plan.automation:
                self._apply_automation(rt, plan.automation, block_pos)
            for _did, eff, enabled in rt.effects:
                if enabled:
                    buf = eff.process(buf)
            if rt.gain != 1.0 or rt.gl != 1.0 or rt.gr != 1.0:
                buf = buf * np.array([rt.gl * rt.gain, rt.gr * rt.gain])
            rt.level(buf)
            for bid, lvl in rt.sends:
                if bid in bus_in:
                    bus_in[bid] += buf * lvl
                else:
                    bus_in[bid] = buf * lvl
            if rt.direct:
                out += buf

        if playing and snap.master_automation:
            self._apply_automation(master, snap.master_automation, block_pos)
        if not self.bypass_master_fx:
            for _did, eff, enabled in master.effects:
                if enabled:
                    out = eff.process(out)
        out *= np.array([master.gl * master.gain, master.gr * master.gain])
        master.level(out)
        if self.metronome and playing and self.realtime:
            self._metronome(segs, snap)
        if count is not None:
            for at, first in count.next_clicks(frames):
                self._click(at, first)
        if self._clicks:
            self._mix_clicks(out)
        pv = self._preview
        if pv is not None:
            data, p0, g = pv
            chunk = data[p0:p0 + frames]
            out[:len(chunk)] += chunk * g
            pv[1] = p0 + frames
            if pv[1] >= len(data):
                self._preview = None
        np.clip(out, -1.0, 1.0, out=out)
        return out.astype(np.float32)

    def _update_transport(self, snap: Snapshot, playing: bool, pos: int, loop_on: bool) -> None:
        tm, t = snap.tm, self.tbox
        beat = snap.beat(pos)
        bpm = tm.bpm_at(beat)
        bpb = snap.beats_per_bar
        t.playing, t.beat, t.seconds, t.bpm, t.sample_pos = playing, beat, pos / self.sr, bpm, pos
        t.numerator, t.denominator = snap.numerator, snap.denominator
        t.bar_start = math.floor(beat / bpb + 1e-9) * bpb
        t.loop = loop_on
        if loop_on:
            t.loop_start, t.loop_end = snap.beat(snap.loop_start), snap.beat(snap.loop_end)
        if not tm.constant:  # tempo-synced built-in effects follow tempo automation
            q = round(bpm, 1)
            if q != self._tempo_now:
                self._tempo_now = q
                for _plan, rt in self._order:
                    for _did, eff, _en in rt.effects:
                        eff.set_tempo(q)
                for _did, eff, _en in self.master.effects:
                    eff.set_tempo(q)

    def reset_dsp(self) -> None:
        """Silence voices, clicks and effect tails (offline renders). With the ALL_OFF of the next block, plug-ins hear
        that the notes they hold are over."""
        for rt in [*self.runtimes.values(), self.master]:
            if rt.instrument is not None:
                rt.instrument.kill_all()
            for _did, eff, _en in rt.effects:
                eff.reset()
            rt.tail_left = 0
        self._clicks = []
        self._all_off = True

    # ---- devices ---------------------------------------------------------------------
    def _callback(self, outdata, frames, _time, status) -> None:
        try:
            outdata[:] = self.process(frames)
        except Exception as exc:  # never let an exception kill the stream
            outdata.fill(0)
            self.error = f"{type(exc).__name__}: {exc}"

    def open_stream(self, device=None, sr: int | None = None, block: int | None = None) -> bool:
        self.close_stream()
        if sr and sr != self.sr:
            self.set_sample_rate(sr)
        if block:
            self.block = block
        try:
            dsp.load()
            self.stream = sd.OutputStream(samplerate=self.sr, blocksize=self.block, device=device,
                                          channels=2, dtype="float32", callback=self._callback,
                                          latency="low")
            self.stream.start()
            self.output_device = device
            info = sd.query_devices(self.stream.device)
            api = sd.query_hostapis(info["hostapi"])["name"]
            self.device_name = f"{info['name']} ({api})"
            self.latency = float(self.stream.latency)
            self.error = ""
            return True
        except Exception as exc:
            self.stream = None
            self.device_name = ""
            self.error = str(exc)
            return False

    def close_stream(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def set_sample_rate(self, sr: int) -> None:
        for rt in [*self.runtimes.values(), self.master]:
            self._release_devices(rt)
        self.sr = sr
        self.store.set_sample_rate(sr)
        self.runtimes = {}
        self.master = TrackRuntime("master", "master")
        self._click_hi, self._click_lo = self._make_clicks()

    # ---- recording ------------------------------------------------------------------------
    def start_recording(self, audio: Iterable[str], midi: Iterable[str], punch: bool = False) -> str:
        """Begin a take for these tracks; with `punch` only inside the loop region, where it replaces what they have.
        Returns why there is no audio input ('' if all is well): notes are recorded then all the same."""
        snap = self._snap
        self._take = take = Take(self.sr, audio, midi, (snap.loop_start, snap.loop_end) if punch else None)
        err = ""
        if take.audio_tracks:
            try:
                dev = sd.query_devices(self.input_device, "input")
                ch = max(1, min(2, int(dev["max_input_channels"])))
                self.in_stream = sd.InputStream(samplerate=self.sr, blocksize=self.block, device=self.input_device,
                                                channels=ch, dtype="float32", callback=self._in_callback,
                                                latency="low")
                self.in_stream.start()
            except Exception as exc:  # PortAudio's errors and the driver's own: the window shows them
                self.in_stream, take.audio_tracks = None, frozenset()
                err = str(exc)
        self.recording = True
        return err

    def _in_callback(self, indata, _frames, _time, _status) -> None:
        take = self._take
        if take is not None:
            take.capture(indata.copy(), time.perf_counter())

    def _round_trip(self) -> int:
        """Samples from playing a note to hearing it back at the input: both sound cards' latency."""
        return round((float(self.in_stream.latency) + self.latency) * self.sr) if self.in_stream is not None else 0

    def _turn(self, take: Take) -> int:
        return self._snap.loop_end if self._snap.loop_on and take.punch is None else 0

    @property
    def recorded_tracks(self) -> tuple[frozenset[str], frozenset[str]]:
        """Ids of the audio and of the instrument tracks that are being recorded."""
        take = self._take
        return (take.audio_tracks, take.midi_tracks) if take is not None else (frozenset(), frozenset())

    @property
    def take_over(self) -> bool:
        """The punch-out is behind: the take is complete, and the song plays on."""
        take = self._take
        return take is not None and take.is_over(self.pos, self._round_trip())

    def growing_take(self) -> list[tuple[frozenset[str], float, float]]:
        """What is recorded already: the tracks, and from which beat to which."""
        take, snap = self._take, self._snap
        if take is None:
            return []
        loop = (snap.loop_start, snap.loop_end) if self._turn(take) else None
        return [(tracks, snap.beat(first), snap.beat(last)) for tracks, (first, last) in take.regions(loop)]

    def stop_recording(self) -> RecordingResult:
        self.recording = False
        take, latency = self._take, self._round_trip()
        if self.in_stream is not None:
            try:
                self.in_stream.stop()
                self.in_stream.close()
            except Exception as exc:  # the device was unplugged, say; what it recorded is safe in the take
                self.error = str(exc)
            self.in_stream = None
        self._take = None
        if take is None:
            return RecordingResult()
        if self.stream is None and self._count is None:
            take.stands(self.pos)
        return take.finish(self.pos, latency, self._turn(take))

    # ---- offline rendering ------------------------------------------------------------------
    def meters(self) -> dict[str, tuple[float, float]]:
        """Peak levels since last call (UI thread); resets the peak holders."""
        out = {tid: (float(rt.peak[0]), float(rt.peak[1])) for tid, rt in self.runtimes.items()}
        out["master"] = (float(self.master.peak[0]), float(self.master.peak[1]))
        for rt in [*self.runtimes.values(), self.master]:
            rt.peak *= 0.0
        return out


def list_devices(kind: str = "output") -> list[tuple[int, str]]:
    """[(device index, "Host API: name")] for devices with channels in `kind` direction."""
    try:
        devs = sd.query_devices()
        apis = sd.query_hostapis()
    except Exception:
        return []
    key = "max_output_channels" if kind == "output" else "max_input_channels"
    return [(i, f"{apis[d['hostapi']]['name']}: {d['name']}") for i, d in enumerate(devs) if d[key] > 0]


def preferred_output_device():
    """Prefer ASIO when the user enabled it, then WASAPI on Windows (lower latency than MME);
    else the system default."""
    import os

    order = (["ASIO"] if os.environ.get("SD_ENABLE_ASIO") else []) + ["WASAPI"]
    try:
        apis = sd.query_hostapis()
        for want in order:
            for api in apis:
                if want in api["name"] and api["default_output_device"] >= 0:
                    return api["default_output_device"]
    except Exception:
        pass
    return None


class OfflineRenderer:
    """Faster-than-realtime rendering with its own engine.

    Create it on the UI thread (plug-ins are instantiated there), call render()
    from any thread, and close() on the UI thread.
    """

    def __init__(self, p: Project, store: SampleStore, sr: int, block: int = 2048,
                 plugin_lookup: PluginLookup | None = None) -> None:
        self.source = p
        self.proj = Project.from_dict(p.to_dict())
        self.proj.loop_enabled = False
        self.block = block
        self.eng = Engine(store, sr, block, realtime=False)
        self.eng.plugin_lookup = plugin_lookup
        self.eng.warp.synchronous = True
        self.eng.rebuild(self.proj)
        if unwarped := self.eng.unwarped:  # never write a file with silent clips in it
            self.eng.shutdown()
            raise WarpMemoryError(unwarped)

    @property
    def has_plugins(self) -> bool:
        return bool(self.eng.plugins())

    def render(self, start_beat: float, end_beat: float, tail_seconds: float = 2.0, solo_track: str | None = None,
               master_fx: bool = True, progress=None) -> np.ndarray:
        eng, proj = self.eng, self.proj
        for t, src in zip(proj.tracks, self.source.tracks, strict=False):
            t.solo = (t.id == solo_track) if solo_track else src.solo
            t.mute = False if t.id == solo_track else src.mute
        eng.bypass_master_fx = not master_fx
        eng.sync_params(proj)
        eng.reset_dsp()
        eng.set_position(start_beat)
        eng.play()
        snap = eng.snapshot
        music = int(snap.sample(end_beat) - snap.sample(start_beat))
        total = music + int(tail_seconds * eng.sr)
        out = np.zeros((max(0, total), 2), np.float32)
        done = 0
        while done < total:
            if done >= music and not eng.tail:
                eng.finish()
            n = min(self.block, (total if eng.tail else music) - done)
            out[done:done + n] = eng.process(n)
            done += n
            if progress is not None and not progress(done / total):
                break
        eng.stop()
        return out

    def close(self) -> None:
        self.eng.shutdown()


def render_offline(p: Project, store: SampleStore, sr: int, start_beat: float, end_beat: float,
                   tail_seconds: float = 2.0, solo_track: str | None = None, master_fx: bool = True,
                   block: int = 2048, progress=None, plugin_lookup: PluginLookup | None = None) -> np.ndarray:
    """Render a section of the project to a (frames, 2) float32 array, faster than realtime."""
    r = OfflineRenderer(p, store, sr, block, plugin_lookup)
    try:
        return r.render(start_beat, end_beat, tail_seconds, solo_track, master_fx, progress)
    finally:
        r.close()
