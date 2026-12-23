"""Minimal, dependency-free Standard MIDI File (SMF) reader and writer."""

import struct
from collections import defaultdict, deque
from dataclasses import dataclass, field

import numpy as np

from grooveborn.core.model import INSTRUMENT, MidiClip, Note, Project, one_line
from grooveborn.core.timeline import clip_notes
from grooveborn.core.validate import MAX_BEATS, MAX_STORED_NOTES, MAX_TEMPO, MAX_TRACKS, MIN_TEMPO

PPQ = 480


@dataclass
class MidiTrackData:
    name: str
    notes: list[Note] = field(default_factory=list)  # beats, absolute
    channel: int = 0


@dataclass
class MidiFileData:
    bpm: float = 120.0
    numerator: int = 4
    denominator: int = 4
    tracks: list[MidiTrackData] = field(default_factory=list)


# ---- reading -------------------------------------------------------------------

def _vlq(data: bytes, i: int) -> tuple[int, int]:
    v = 0
    for b in data[i:i + 4]:  # the format's longest: a crafted run of 0x80 would build a number of millions of bits
        i += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, i
    raise ValueError("a damaged number")


def read_midi(path: str) -> MidiFileData:
    """The file's notes, tempo and time signature, within what a project may hold (`validate.py`)."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"MThd":
        raise ValueError("Not a MIDI file")
    hlen = struct.unpack(">I", data[4:8])[0]
    _fmt, ntrk, division = struct.unpack(">HHH", data[8:14])
    if division & 0x8000:
        raise ValueError("SMPTE-timed MIDI files are not supported")
    ppq = division or 480
    pos = 8 + hlen
    last_tick, room = MAX_BEATS * ppq, MAX_STORED_NOTES
    out = MidiFileData()
    tempo_found = sig_found = False
    for ti in range(ntrk):
        if data[pos:pos + 4] != b"MTrk":
            break
        tlen = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        i, end = pos + 8, pos + 8 + tlen
        pos = end
        tick, status = 0, 0
        name = f"Track {ti + 1}"
        open_notes: defaultdict[tuple[int, int], deque[tuple[int, int]]] = defaultdict(deque)
        per_channel: dict[int, list[Note]] = {}
        while i < end:
            delta, i = _vlq(data, i)
            tick += delta
            b = data[i]
            if b == 0xFF:  # meta
                mtype = data[i + 1]
                mlen, i = _vlq(data, i + 2)
                payload = data[i:min(i + mlen, i + 256, end)]  # a name may claim to be as long as the rest of the file
                i += mlen
                if mtype == 0x03 and payload:
                    name = one_line(payload.decode("latin-1")).strip() or name
                elif mtype == 0x51 and len(payload) == 3 and not tempo_found:
                    us = int.from_bytes(payload, "big")
                    if us:
                        out.bpm = min(max(round(60_000_000 / us, 3), MIN_TEMPO), MAX_TEMPO)
                        tempo_found = True
                elif mtype == 0x58 and len(payload) >= 2 and not sig_found:
                    if payload[0] and payload[1] <= 6:  # some programs write 6/8 as (6, 8), which would be 6/256
                        out.numerator, out.denominator = payload[0], 2 ** payload[1]
                        sig_found = True
                elif mtype == 0x2F:
                    break
                continue
            if b in (0xF0, 0xF7):  # sysex
                slen, i = _vlq(data, i + 1)
                i += slen
                continue
            if b & 0x80:
                status = b
                i += 1
            kind, ch = status & 0xF0, status & 0x0F
            if kind in (0xC0, 0xD0):
                i += 1
                continue
            d1, d2 = data[i], data[i + 1]
            i += 2
            if kind == 0x90 and d2 > 0:
                open_notes[ch, d1].append((tick, d2))
            elif kind == 0x80 or (kind == 0x90 and d2 == 0):
                stack = open_notes.get((ch, d1))
                if stack:
                    room -= 1
                    if tick > last_tick or room < 0:
                        raise ValueError(f"more than {MAX_BEATS} beats or {MAX_STORED_NOTES} notes")
                    on_tick, vel = stack.popleft()
                    per_channel.setdefault(ch, []).append(
                        Note(d1, on_tick / ppq, max(1, tick - on_tick) / ppq, vel / 127.0))
        for ch, notes in sorted(per_channel.items()):
            notes.sort(key=lambda n: (n.start, n.pitch))
            label = name if len(per_channel) == 1 else f"{name} ch{ch + 1}"
            out.tracks.append(MidiTrackData(label, notes, ch))
        if len(out.tracks) > MAX_TRACKS:
            raise ValueError(f"more than {MAX_TRACKS} tracks")
    return out


# ---- writing -------------------------------------------------------------------

def _w_vlq(v: int) -> bytes:
    buf = [v & 0x7F]
    v >>= 7
    while v:
        buf.append(0x80 | (v & 0x7F))
        v >>= 7
    return bytes(reversed(buf))


def _track_chunk(events: list[tuple[int, int, bytes]]) -> bytes:
    """events: (tick, order, raw bytes)"""
    events.sort(key=lambda e: (e[0], e[1]))
    body = bytearray()
    last = 0
    for tick, _o, raw in events:
        body += _w_vlq(tick - last) + raw
        last = tick
    body += _w_vlq(0) + b"\xFF\x2F\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def write_midi(path: str, bpm: float, numerator: int, denominator: int,
               tracks: list[tuple[str, list[tuple[float, float, int, float]], int]],
               tempo_changes: list[tuple[float, float]] | None = None) -> None:
    """tracks: [(name, [(start_beat, length_beats, pitch, velocity)], channel)];
    tempo_changes: [(beat, bpm)] (tempo automation, already stepped)."""
    chunks = []
    dd = max(0, denominator.bit_length() - 1)
    changes = tempo_changes or [(0.0, bpm)]
    if changes[0][0] > 0:
        changes = [(0.0, changes[0][1])] + changes
    meta = [(0, 0, bytes([0xFF, 0x58, 0x04, numerator, dd, 24, 8]))]
    for beat, v in changes:
        us = max(1, min(0xFFFFFF, int(round(60_000_000 / v))))
        meta.append((int(round(beat * PPQ)), 1, b"\xFF\x51\x03" + us.to_bytes(3, "big")))
    chunks.append(_track_chunk(meta))
    for name, notes, ch in tracks:
        nb = name.encode("utf-8", "replace")[:120]
        ev: list[tuple[int, int, bytes]] = [(0, 0, b"\xFF\x03" + _w_vlq(len(nb)) + nb)]
        ch &= 0x0F
        for start, length, pitch, vel in notes:
            on = int(round(start * PPQ))
            off = max(on + 1, int(round((start + length) * PPQ)))
            v = max(1, min(127, int(round(vel * 127))))
            ev.append((on, 2, bytes([0x90 | ch, pitch & 0x7F, v])))
            ev.append((off, 1, bytes([0x80 | ch, pitch & 0x7F, 0])))
        chunks.append(_track_chunk(ev))
    header = b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), PPQ)
    with open(path, "wb") as f:
        f.write(header + b"".join(chunks))


def project_to_midi(p: Project, path: str, track_ids: set[str] | None = None) -> int:
    tracks = []
    for i, t in enumerate(p.tracks):
        if t.kind != INSTRUMENT or (track_ids and t.id not in track_ids):
            continue
        notes = []
        for c in t.clips:
            if isinstance(c, MidiClip) and not c.muted and c.pattern_id in p.patterns:
                # a note before the song's start is never played, and MIDI has no time before 0
                notes += [n for n in clip_notes(c, p.patterns[c.pattern_id]) if n[0] >= 0.0]
        ch = 9 if t.instrument and t.instrument.kind == "drums" else (i % 15)
        if ch == 9 and not (t.instrument and t.instrument.kind == "drums"):
            ch = 10
        tracks.append((t.name, notes, ch))
    write_midi(path, p.bpm, p.numerator, p.denominator, tracks, tempo_steps(p))
    return len(tracks)


def tempo_steps(p: Project, step: float = 0.25, tolerance: float = 0.05) -> list[tuple[float, float]] | None:
    """Tempo automation as MIDI tempo events (ramps become small steps)."""
    if not p.tempo_points:
        return None
    tm = p.tempo_map()
    end = max(0.0, max(b for b, _ in p.tempo_points)) + step
    beats = np.arange(0.0, end, step)
    steps = step * 60.0 / (tm.seconds(beats + step) - tm.seconds(beats))  # average tempo keeps the timing exact
    out: list[tuple[float, float]] = []
    for b, v in zip(beats.tolist(), steps.tolist(), strict=True):
        if not out or abs(v - out[-1][1]) > tolerance:
            out.append((b, round(v, 4)))
    last = round(tm.bpm_at(end), 4)
    if abs(last - out[-1][1]) > tolerance:
        out.append((end, last))
    return out
