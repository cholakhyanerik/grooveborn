"""How long the engine takes for a block of audio (CLAUDE.md rule 3). How to read it: `audio.md`, "Speed checks".

The numbers are printed on every run, so CI's logs keep them too. Alone: `uv run pytest tests/test_block_time.py`.
"""

import time

import numpy as np
import scipy.signal as sps

from grooveborn.audio.engine import Engine
from grooveborn.audio.samples import SampleStore
from grooveborn.core.document import Document
from grooveborn.core.presets import build_demo

SR, BLOCK = 48000, 512  # what the app starts with
BUDGET_MS = BLOCK / SR * 1000  # a block that takes longer is a gap in the sound
MAX_YARDSTICKS = 7.0  # for a block, on average: 4.7 to 5.4 on every system, from 7.6 with a slow loop in one effect
PASSES = 3


def yardstick() -> None:
    """A fixed piece of work of the engine's kind, small numpy and scipy calls, but none of the engine's own code. A
    slow or busy computer needs longer for both, so their ratio changes with the engine (or a new numpy or scipy)."""
    x, out, zi = np.linspace(0.0, 1.0, BLOCK, endpoint=False), np.zeros(BLOCK), np.zeros(2)
    for voice in range(8):
        y = 2.0 * (x * (3 + voice) % 1.0) - 1.0
        for i in range(0, BLOCK, 128):
            y[i:i + 128], zi = sps.lfilter([0.02, 0.04, 0.02], [1.0, -1.5, 0.58], y[i:i + 128], zi=zi)
        out += y * np.interp(x, (0.0, 0.1, 1.0), (0.0, 1.0, 0.5))


def block_times(eng: Engine, start: float, end: float) -> tuple[np.ndarray, float]:
    """Milliseconds for each block between two beats, and how many yardsticks a block takes on average.

    Every block is rendered PASSES times, with a yardstick after it, and the fastest time of each counts: whatever else
    the computer does can only make them slower. A pass begins in silence, without the tails of the notes before it."""
    blocks = (eng.beat_to_sample(end) - eng.beat_to_sample(start)) // BLOCK
    times = np.empty((PASSES, blocks, 2))
    for row in times:
        eng.reset_dsp()
        eng.set_position(start)
        eng.play()
        for i in range(blocks):
            t0 = time.perf_counter()
            eng.process(BLOCK)
            t1 = time.perf_counter()
            yardstick()
            row[i] = t1 - t0, time.perf_counter() - t1
    eng.stop()
    ms, reference = times.min(axis=0).T * 1000
    return ms, ms.mean() / reference.mean()


def test_the_engine_is_fast_enough(capsys):
    doc = Document()
    build_demo(doc)
    eng = Engine(SampleStore(SR), SR, BLOCK, realtime=False)
    eng.rebuild(doc.project)
    ms, yardsticks = block_times(eng, 16, 24)  # the busiest bars: every instrument plays, into both buses
    levels = eng.meters()
    eng.shutdown()
    assert [t.name for t in doc.project.tracks if not max(levels[t.id])] == ["Vocals"]  # silence would be fast, too
    mean, heaviest = ms.mean(), ms.max()
    with capsys.disabled():
        print(f"\nBlock time of the demo: mean {mean:.2f} ms ({mean / BUDGET_MS:.0%} of {BUDGET_MS:.2f} ms), "
              f"heaviest block {heaviest:.2f} ms; {yardsticks:.2f} yardsticks")
    assert yardsticks < MAX_YARDSTICKS, "the engine got slower, not the computer (or numpy, scipy or Python changed)"
    assert mean < BUDGET_MS, "this computer can't play the demo without gaps"
