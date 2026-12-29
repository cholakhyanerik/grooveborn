"""A sound card without hardware for the recording tests: its input hears its own output, as through a cable."""

import random
from types import SimpleNamespace

import numpy as np

from grooveborn.audio import engine as engine_module
from grooveborn.audio.engine import Engine

BLOCK = 512


class SoundCard:
    """Runs the engine's callbacks in turn on a clock of its own. What the engine plays leaves the card `out_lag` samples
    later; what comes in reaches the engine `in_lag` samples after its first sample; the input is asked `phase` samples
    after the output. On a busy computer the callbacks come up to `late` seconds late, each by itself."""

    def __init__(self, engine: Engine, monkeypatch, out_lag: int = 700, in_lag: int = 900, phase: int = 200,
                 late: float = 0.0) -> None:
        self.delay = lambda dice=random.Random(5): dice.uniform(0.0, late)
        self.engine, self.out_lag, self.in_lag, self.phase = engine, out_lag, in_lag, phase
        self.now = 16 * BLOCK  # samples; there was silence before the card was switched on
        self.clock = 0.0  # seconds
        self.air = np.zeros(60 * engine.sr, np.float32)  # what can be heard, by time
        self.played: list[np.ndarray] = []
        engine.latency = out_lag / engine.sr
        monkeypatch.setattr(engine, "stream", SimpleNamespace(stop=lambda: None, close=lambda: None))
        monkeypatch.setattr(engine_module, "time", SimpleNamespace(perf_counter=lambda: self.clock))
        # Through the module's dict: `setattr` would first look the lazy import up, and load the real library.
        monkeypatch.setitem(vars(engine_module), "sd", SimpleNamespace(
            query_devices=lambda *_args: {"max_input_channels": 1}, InputStream=self._open_input))

    def _open_input(self, callback, **_options) -> SimpleNamespace:
        return SimpleNamespace(latency=self.in_lag / self.engine.sr, callback=callback, start=lambda: None,
                               stop=lambda: None, close=lambda: None)

    def run(self, blocks: int) -> None:
        sr = self.engine.sr
        for _ in range(blocks):
            self.clock = self.now / sr + self.delay()
            out = self.engine.process(BLOCK)
            self.played.append(out)
            heard = self.now + self.out_lag
            self.air[heard:heard + BLOCK] = out[:, 0]
            if self.engine.in_stream is not None:
                self.clock = (self.now + self.phase) / sr + self.delay()
                first = self.now + self.phase - self.in_lag
                self.engine.in_stream.callback(self.air[first:first + BLOCK, None], BLOCK, None, None)
            self.now += BLOCK

    def run_to(self, beat: float) -> None:
        while self.engine.beat() < beat:
            self.run(1)

    def output(self) -> np.ndarray:
        """Everything played so far, left channel."""
        return np.concatenate(self.played)[:, 0]
