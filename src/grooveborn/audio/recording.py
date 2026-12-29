"""Recording: the metronome's count before a take, and the take itself.

Three threads meet here. The input callback hands over what the microphone heard, the audio callback says where the
transport is, and the UI thread starts and finishes (notes come from the UI thread or the MIDI input's). The callbacks only
append to a list or replace a reference and never wait; the lock is between the other two.
"""

import math
import threading
from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from itertools import groupby
from operator import attrgetter, itemgetter

import numpy as np

from grooveborn.core.tempo import TempoMap

EARLY = 0.12  # seconds: a note played this much before the take begins was meant for its first beat
HANDLE = 2.0  # seconds of audio kept on each side of a take: its clip's edges can be pulled out to it
SHORTEST = 0.05  # seconds of audio; less is a slip of the finger
STEP = 0.25  # seconds: another tempo that lasted no longer was only a step while the tempo box was dragged
SETTLE = 2.0  # seconds of callbacks that tell when something was played
PATIENCE = 1.0  # seconds that a punched take waits for a microphone that has fallen silent

type Region = tuple[int, int]  # first sample, and the one after the last
type PlayedNote = tuple[str, int, int, int, float]  # track, pitch, start, end, velocity


@dataclass(slots=True)
class CountIn:
    """Metronome clicks before the transport starts. The audio callback plays it and moves `done` on."""

    length: int  # samples
    beat: float  # samples from click to click
    clicks: list[tuple[int, bool]]  # (sample, is it the first beat of a bar), in time order
    done: int = 0

    @property
    def left(self) -> int:
        return self.length - self.done

    @property
    def beats_left(self) -> int:
        """At least 1 until the count is over. `length` is rounded, which must not look like one beat more."""
        return max(1, math.ceil((self.left - 1) / self.beat)) if self.left > 0 else 0

    def next_clicks(self, frames: int) -> list[tuple[int, bool]]:
        """The clicks of the next `frames` samples, counted from the first of them."""
        begin, self.done = self.done, self.done + frames
        return [(at - begin, first) for at, first in self.clicks if begin <= at < self.done]


def count_in(start: float, bpm: float, signature: tuple[int, int], bars: int, sr: int) -> CountIn:
    """`bars` bars of clicks that end at the beat `start`, in the tempo that the music has there. They follow the bars of the
    song: from the middle of a bar, the count's accent is where the song's is."""
    numerator, denominator = signature
    unit = 4.0 / denominator
    beat = float(TempoMap(bpm).seconds(unit)) * sr
    end = start / unit
    begin, sample = end - bars * numerator, 1.0 / beat  # positions are rounded to samples: that much is still "on the beat"
    clicks = [(max(0, round((k - begin) * beat)), k % numerator == 0)
              for k in range(math.ceil(begin - sample), math.ceil(end - sample))]
    return CountIn(round(bars * numerator * beat), beat, clicks)


def outside(segs: list[tuple[int, int, int]], region: Region) -> list[tuple[int, int, int]]:
    """The parts of a block's segments (position, length, offset in the block) that don't lie in the region."""
    first, last = region
    out = []
    for pos, n, off in segs:
        if pos < first:
            out.append((pos, min(n, first - pos), off))
        if pos + n > last:
            begin = max(pos, last)
            out.append((begin, pos + n - begin, off + begin - pos))
    return out


@dataclass(slots=True)
class Sound:
    """An unbroken stretch of a take's audio."""

    start: int  # position
    frame: int  # which frame of the audio is there
    length: int  # frames


@dataclass(slots=True)
class Piece:
    """What was played without a jump of the playhead. Positions are samples on the timeline."""

    sounds: list[Sound] = field(default_factory=list)  # more than one only if the tempo changed
    notes: list[PlayedNote] = field(default_factory=list)
    span: Region | None = None  # punched in: the part of the region that was played, and is replaced


@dataclass(slots=True)
class RecordingResult:
    """What a take left behind, in the order in which it was played."""

    audio: np.ndarray | None = None  # with up to HANDLE seconds of what came before and after the sounds
    pieces: list[Piece] = field(default_factory=list)


@dataclass(slots=True)
class _Pass:
    """The transport running on in one tempo. A jump of the playhead or another tempo begins a new one."""

    start: int  # position
    stop: int  # position behind the last block; a loop may have turned meanwhile
    run: int = 0  # goes up with every jump: through a change of tempo the beats run on
    played: int = 0  # samples
    reach: int = 0  # the same on the timeline: a change of tempo stretches it afterwards
    times: list[tuple[int, float]] = field(default_factory=list)  # (samples played before a block, when it was asked for)
    over: bool = False


@dataclass(slots=True, frozen=True)
class _Key:
    """A key that went down, and where."""

    track: str
    pitch: int
    velocity: float
    run: int  # of the passes
    first: int
    early: int  # samples of the count-in that were left
    end: int = 0  # once it came up

    @property
    def pressed(self) -> int:
        return self.first - self.early


class Take:
    """One recording, from the button to the button (or to the punch-out).

    `punch` is the region that is recorded; without one, everything is from where the transport starts to move."""

    def __init__(self, sr: int, audio: Iterable[str], midi: Iterable[str], punch: Region | None = None) -> None:
        self.sr = sr
        self.audio_tracks, self.midi_tracks = frozenset(audio), frozenset(midi)
        self.punch = punch
        self.frames = 0  # captured so far
        self._chunks: list[np.ndarray] = []
        self._arrivals: list[tuple[int, float]] = []  # of the chunks: first frame, and when it came
        self._passes: list[_Pass] = []
        self._keys = threading.Lock()  # for the two below; no audio callback touches them
        self._held: dict[tuple[str, int], _Key] = {}
        self._played: list[_Key] = []

    @property
    def tracks(self) -> frozenset[str]:
        return self.audio_tracks | self.midi_tracks

    # ---- the callbacks ---------------------------------------------------------------------
    def capture(self, block: np.ndarray, now: float) -> None:
        """Input callback: the next block that the microphone heard."""
        self._arrivals.append((self.frames, now))
        self._chunks.append(block)
        self.frames += len(block)

    def moves(self, first: int, stop: int, frames: int, now: float) -> None:
        """Audio callback: the transport plays `frames` samples from `first` on, and stands at `stop` then."""
        current = self._passes[-1] if self._passes else None
        if current is None or current.over or current.stop != first:
            run = 0 if current is None else current.run + (current.stop != first)
            current = _Pass(first, first, run)
            self._passes.append(current)
        current.times.append((current.played, now))
        current.played += frames
        current.reach += frames
        current.stop = stop

    # ---- notes -----------------------------------------------------------------------------
    def press(self, track: str, pitch: int, velocity: float, pos: int, count_left: int = 0) -> None:
        """A key went down. During the count-in the transport waits at `pos`, `count_left` samples before it starts."""
        run = self._passes[-1].run if self._passes else 0
        with self._keys:
            self._held[(track, pitch)] = _Key(track, pitch, velocity, run, pos, count_left)

    def release(self, track: str, pitch: int, pos: int, turn: int = 0) -> None:
        """A key came up; `turn` is where a loop goes back to its start (0: there is none)."""
        with self._keys:
            key = self._held.pop((track, pitch), None)
            if key is None:
                return
            if self._passes and key.run < self._passes[-1].run:  # the playhead jumped away while it was held
                pos = next(p.stop for p in reversed(self._passes) if p.run == key.run)
            end = pos if pos >= key.pressed else max(turn, key.pressed)  # the loop turned: the note ends where it did
            self._played.append(replace(key, end=end))

    # ---- the UI thread ----------------------------------------------------------------------
    def stands(self, pos: int) -> None:
        """No sound card plays, so the transport never moved: the take begins where it stands, with the first frame."""
        if not self._passes and self._arrivals:
            self._passes = [_Pass(pos, pos + self.frames, 0, self.frames, self.frames, list(self._arrivals))]

    def retime(self, moved: Callable[[int], int]) -> None:
        """Another tempo: every position moves with its beat, and what is played from now on is a new pass."""
        self._passes = [replace(p, start=moved(p.start), stop=moved(p.stop), over=True,
                                reach=moved(p.start + p.reach) - moved(p.start)) for p in self._passes]
        if self.punch is not None:
            self.punch = moved(self.punch[0]), moved(self.punch[1])
        with self._keys:
            self._played = [replace(k, first=moved(k.first), end=moved(k.end)) for k in self._played]
            self._held = {at: replace(k, first=moved(k.first)) for at, k in self._held.items()}

    def _span(self, p: _Pass) -> Region | None:
        """What of a pass is recorded. Behind the turn of a loop its audio goes on in one piece."""
        first, last = p.start, p.start + p.reach
        if self.punch is not None:
            first, last = max(first, self.punch[0]), min(last, self.punch[1])
        return (first, last) if last > first else None

    def regions(self, loop: Region | None) -> list[tuple[frozenset[str], Region]]:
        """The parts of the timeline that are recorded so far, and on which tracks. Notes stay inside a loop."""
        found = []
        for p in self._passes:
            span = self._span(p)
            if span is None:
                continue
            turned = loop is not None and p.start + p.reach != p.stop
            found += [(self.audio_tracks, span), (self.midi_tracks, loop if turned else span)]
        return found

    def _origin(self, marks: list[tuple[int, float]], at: float, by_time: bool) -> float:
        """When the first sample of a stream was due, as its callbacks (samples before, time) tell from `at` on.

        A callback may be late, but never early, so the earliest of the next SETTLE seconds is right. Those long before don't
        count: a stream may have lost samples since, and two sound cards' clocks don't run quite alike."""
        place = itemgetter(1 if by_time else 0)
        low = max(0, bisect_right(marks, at, key=place) - 1)
        high = bisect_right(marks, at + SETTLE * (1 if by_time else self.sr), key=place)
        return min(now - samples / self.sr for samples, now in marks[low:max(high, low + 1)])

    def _frames_of(self, p: _Pass, span: Region, latency: int) -> tuple[int, int] | None:
        """The captured frames of a pass's span. What sounds at a position is heard, and its echo captured, `latency` later."""
        if not p.times or not self._arrivals:
            return None
        pace = p.played / max(1, p.reach)  # not 1 after a change of tempo
        offset = (span[0] - p.start) * pace
        when = self._origin(p.times, offset, by_time=False) + offset / self.sr
        first = round((when - self._origin(self._arrivals, when, by_time=True)) * self.sr) + latency
        return first, first + min(span[1] - span[0], round((span[1] - span[0]) * pace))

    def is_over(self, pos: int, latency: int) -> bool:
        """The punch-out is behind, and the input has caught all that was played until then."""
        if self.punch is None or not self._passes or pos < self.punch[1]:
            return False
        if not self.audio_tracks or pos > self.punch[1] + PATIENCE * self.sr:
            return True
        for p in self._passes:
            span = self._span(p)
            frames = self._frames_of(p, span, latency) if span else (0, 0)
            if frames is None or frames[1] > self.frames:
                return False
        return True

    def finish(self, pos: int, latency: int, turn: int = 0) -> RecordingResult:
        """End the take at `pos`: keys that are still down come up. One that ends in its count-in is empty."""
        for track, pitch in list(self._held):
            self.release(track, pitch, pos, turn)
        runs = [list(passes) for _run, passes in groupby(self._passes, key=attrgetter("run"))]
        pieces = [piece for passes in runs if (piece := self._piece(passes, latency))]
        if self.punch is not None:
            self._drop_replaced(pieces)
        result = RecordingResult(pieces=[piece for piece in pieces if piece.sounds or piece.notes])
        self._cut_audio(result)
        return result

    def _piece(self, passes: list[_Pass], latency: int) -> Piece | None:
        spans = [span for p in passes if (span := self._span(p))]
        if not spans:
            return None
        last = spans[-1][1]
        return Piece(self._sounds_of(passes, last, latency), self._notes_of(passes[0]),
                     (spans[0][0], last) if self.punch is not None else None)

    def _sounds_of(self, passes: list[_Pass], end: int, latency: int) -> list[Sound]:
        """The audio of passes that differ in their tempo. Each lies on its beats; the steps of a drag go on in one piece."""
        sounds: list[Sound] = []
        for p in passes if self.audio_tracks else ():
            span = self._span(p)
            frames = self._frames_of(p, span, latency) if span else None
            if frames is None:
                continue
            first, last = max(0, frames[0]), min(frames[1], self.frames)
            if last <= first:
                continue
            if sounds and last - first < STEP * self.sr:
                sounds[-1].length = last - sounds[-1].frame
                continue
            sounds.append(Sound(span[0] + first - frames[0], first, last - first))  # the microphone may have opened later
        for i, sound in enumerate(sounds):
            limit = sounds[i + 1].start if i + 1 < len(sounds) else end
            sound.length = min(sound.length, limit - sound.start)
        return sounds if sum(sound.length for sound in sounds) > SHORTEST * self.sr else []

    def _notes_of(self, begun: _Pass) -> list[PlayedNote]:
        """The notes of the run that this pass begins."""
        notes = []
        for key in self._played:
            if key.run != begun.run or key.early and key.first != begun.start:  # early for a start that was moved then
                continue
            first, end = key.first, key.end
            if self.punch is not None:
                if key.pressed >= self.punch[1]:
                    continue
                first, end = max(first, self.punch[0]), min(end, self.punch[1])
            if first - key.pressed <= EARLY * self.sr:
                notes.append((key.track, key.pitch, first, max(end, first + 1), key.velocity))
        return notes

    @staticmethod
    def _drop_replaced(pieces: list[Piece]) -> None:
        """Whoever goes back and plays the region again wants the new one."""
        for i, piece in enumerate(pieces):
            for later in pieces[i + 1:]:
                if later.span[0] <= piece.span[0] and later.span[1] >= piece.span[1]:
                    piece.sounds = [] if later.sounds else piece.sounds
                    piece.notes = [] if later.notes else piece.notes

    def _captured(self, first: int, last: int) -> np.ndarray:
        """The captured frames `first` to `last`. The rest isn't touched: it may be minutes before a short punch-in."""
        parts, at = [], 0
        for chunk in self._chunks:
            if at < last and at + len(chunk) > first:
                parts.append(chunk[max(0, first - at):last - at])
            at += len(chunk)
        return np.concatenate(parts)

    def _cut_audio(self, result: RecordingResult) -> None:
        sounds = [sound for piece in result.pieces for sound in piece.sounds]
        if not sounds:
            return
        handle = int(HANDLE * self.sr)
        first = max(0, min(sound.frame for sound in sounds) - handle)
        kept = self._captured(first, max(sound.frame + sound.length for sound in sounds) + handle)
        result.audio = np.repeat(kept, 2, axis=1) if kept.shape[1] == 1 else kept[:, :2]
        for sound in sounds:
            sound.frame -= first
