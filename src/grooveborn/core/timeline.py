"""Timeline helpers shared by the engine, exporters and editors."""

import math

from grooveborn.core.model import MidiClip, Pattern

PPQ = 960  # ticks per quarter note for display / MIDI files
SHORTEST_LOOP = 1e-3  # beats: a pattern shorter than that (half a millisecond at 120 BPM) isn't repeated
MAX_NOTES = 5_000_000  # that a project plays, every repeat of a looped pattern counted: gigabytes and seconds an edit


def _loop_length(clip: MidiClip, pattern: Pattern) -> float:
    return pattern.length if pattern.length >= SHORTEST_LOOP else clip.length


def loops(clip: MidiClip, pattern: Pattern) -> range:
    """Which repeats of the pattern the clip plays (0 is the first)."""
    L = _loop_length(clip, pattern)
    if clip.length <= 1e-9 or L <= 1e-9:
        return range(0)
    return range(math.floor(clip.offset / L), math.ceil((clip.offset + clip.length) / L))


def clip_notes(clip: MidiClip, pattern: Pattern, window: tuple[float, float] | None = None,
               most: int = MAX_NOTES) -> list[tuple[float, float, int, float]]:
    """Expand a (looping) MIDI clip into absolute notes.

    Returns ``[(start_beat, length_beats, pitch, velocity), ...]`` sorted by start. With a ``window`` (first and last
    beat) only the repeats that can sound in it are expanded: a view draws a long looped clip that way. It ends after
    ``most`` notes: one more note in the pattern of an endlessly looped clip must not take all the memory.
    """
    L = _loop_length(clip, pattern)
    repeats = loops(clip, pattern)
    notes = [n for n in pattern.notes if 0.0 <= n.start < L] if repeats else []
    if not notes:
        return []
    if window is not None:
        shift = clip.offset - clip.start
        first = math.floor((window[0] + shift - max(n.length for n in notes)) / L)
        last = math.floor((window[1] + shift) / L)
        repeats = range(max(repeats.start, first), min(repeats.stop, last + 1))
    repeats = repeats[:max(0, most) // len(notes)]
    out: list[tuple[float, float, int, float]] = []
    for k in repeats:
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
