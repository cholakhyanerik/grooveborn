"""Timeline helpers shared by the engine, exporters and editors."""

import math

from grooveborn.core.model import MidiClip, Pattern

PPQ = 960  # ticks per quarter note for display / MIDI files


def clip_notes(clip: MidiClip, pattern: Pattern) -> list[tuple[float, float, int, float]]:
    """Expand a (looping) MIDI clip into absolute notes.

    Returns ``[(start_beat, length_beats, pitch, velocity), ...]`` sorted by start.
    """
    L = pattern.length if pattern.length > 1e-9 else clip.length
    if clip.length <= 1e-9 or L <= 1e-9:
        return []
    out: list[tuple[float, float, int, float]] = []
    notes = [n for n in pattern.notes if 0.0 <= n.start < L]
    k0 = math.floor(clip.offset / L)
    k1 = math.ceil((clip.offset + clip.length) / L)
    for k in range(k0, k1 + 1):
        base = k * L - clip.offset
        for n in notes:
            pos = n.start + base
            if 0.0 <= pos < clip.length - 1e-9:
                length = min(n.length, clip.length - pos)
                if length > 1e-9:
                    out.append((clip.start + pos, length, n.pitch, n.velocity))
    out.sort(key=lambda x: (x[0], x[2]))
    return out


def snap(beat: float, grid: float) -> float:
    return round(beat / grid) * grid if grid > 0 else beat


def snap_floor(beat: float, grid: float) -> float:
    return math.floor(beat / grid + 1e-9) * grid if grid > 0 else beat


def format_position(beat: float, beats_per_bar: float, denominator: int = 4) -> str:
    """Bar.Beat.Tick (1-based bars and beats, 1/4 beat ticks out of 960)."""
    beat_len = 4.0 / denominator
    bar = int(beat // beats_per_bar)
    rem = beat - bar * beats_per_bar
    b = int(rem // beat_len)
    tick = int(round((rem - b * beat_len) / beat_len * PPQ))
    if tick >= PPQ:
        tick = PPQ - 1
    return f"{bar + 1}.{b + 1}.{tick:03d}"


def format_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    m = int(seconds // 60)
    s = seconds - m * 60
    return f"{m}:{s:06.3f}"


NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def note_name(pitch: int) -> str:
    return f"{NOTE_NAMES[pitch % 12]}{pitch // 12 - 1}"
