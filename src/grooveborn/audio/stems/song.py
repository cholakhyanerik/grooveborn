"""Separates a whole song: chunks of eight seconds, joined with short crossfades."""

import math
from collections.abc import Callable

import numpy as np

from grooveborn.audio.stems.layers import F32, Workers
from grooveborn.audio.stems.network import CHUNK, Encoder, Separator
from grooveborn.audio.stems.weights import Weights

FADE = CHUNK // 10  # samples: two chunks share so much. Twice the work (each second in two chunks) gains 0.05 dB
STEP = CHUNK - FADE
BATCH = 8  # chunks that go through the encoder together: each batch unpacks its layers once
ENCODER_SHARE = 0.25  # of the time that a chunk takes
SILENCE = 1e-6  # peak
VOCALS, INSTRUMENTAL, DRUMS, BASS, OTHER = "vocals", "instrumental", "drums", "bass", "other"
PARTS = {"two": (VOCALS, INSTRUMENTAL), "four": (VOCALS, DRUMS, BASS, OTHER)}  # by mode, in the order of the new tracks


def chunk_starts(frames: int) -> list[int]:
    """The first one begins a fade before the song and the last one ends a fade after it, so that both sound whole."""
    return [i * STEP - FADE for i in range(max(1, math.ceil((frames + FADE) / STEP)))]


def chunk_at(song: np.ndarray, start: int) -> np.ndarray:
    """(2, CHUNK) of the song (frames, 2) from `start`. Beyond its ends the song is mirrored: the network expects music."""
    turn = max(1, 2 * (len(song) - 1))
    place = np.abs(np.arange(start, start + CHUNK)) % turn
    return np.ascontiguousarray(song[np.minimum(place, turn - place) % len(song)].T, F32)


def _window() -> np.ndarray:
    ramp = (np.arange(FADE, dtype=F32) + F32(0.5)) / FADE
    window = np.ones(CHUNK, F32)
    window[:FADE], window[-FADE:] = ramp, ramp[::-1]  # where two chunks meet they add up to 1
    return window


def separate(song: np.ndarray, wanted: tuple[str, ...], weights: Weights, workers: Workers,
             progress: Callable[[float], None]) -> dict[str, np.ndarray]:
    """The `wanted` parts of the song (frames, 2) at 44.1 kHz, each as long as the song."""
    encoder, separator = Encoder(weights, workers), Separator(weights, workers)
    parts = {name: np.zeros_like(song) for name in wanted}
    chunks = [start for start in chunk_starts(len(song)) if np.abs(chunk_at(song, start)).max() > SILENCE]
    window, done = _window(), 0.0

    def tick(share: float) -> Callable[[float], None]:
        def add(work: float) -> None:
            nonlocal done
            done += work * share
            progress(min(1.0, done / len(chunks)))
        return add

    for first in range(0, len(chunks), BATCH):
        starts = chunks[first:first + BATCH]
        sounds = [chunk_at(song, start) for start in starts]
        conditions = encoder.conditions(sounds, tick(ENCODER_SHARE))
        for start, chunk, condition in zip(starts, sounds, conditions, strict=True):
            found = separator.separate(chunk, condition, tick(1 - ENCODER_SHARE)) * window
            begin, end = max(0, start), min(len(song), start + CHUNK)
            for name, part in parts.items():
                part[begin:end] += found[separator.config.stems.index(name)][:, begin - start:end - start].T
    return parts


def split(song: np.ndarray, mode: str, weights: Weights, workers: Workers,
          progress: Callable[[float], None]) -> dict[str, np.ndarray]:
    """The parts of `mode`. The last one is what the others leave of the song, so together they are the song. It is made
    in the song's own memory: an hour of music takes more than a gigabyte."""
    *wanted, last = PARTS[mode]
    parts = separate(song, tuple(wanted), weights, workers, progress)
    for part in parts.values():
        song -= part
    return {**parts, last: song}
