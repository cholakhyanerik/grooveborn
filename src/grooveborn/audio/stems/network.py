"""Stem Fission v1-Small (Meta, MIT licence) in numpy: separates chunks of eight seconds.

An encoder, a transformer that has heard millions of songs, describes the music (`Encoder`). With that, a second
transformer decides for every point of the spectrogram how much of it belongs to each part (`Separator`). The maths is
that of https://github.com/facebookresearch/stem-fission; `tests/test_stems.py` compares the two.

What takes the time is matrix multiplication. Steps therefore work on pieces that fit into the cache of one processor
core, and every core takes the next piece. The BLAS library itself has to run on one thread (`job.py` sees to that).
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from grooveborn.audio.stems.layers import (
    F32,
    Rotation,
    Workers,
    attention,
    convolve3,
    depthwise,
    gelu,
    layer_norm,
    linear,
    rms_norm,
    rotate,
    rotation,
    sigmoid,
    silu,
    work,
)
from grooveborn.audio.stems.spectral import BINS, HOP, MEL_HOP, MEL_RATE, MELS, RATE, mel_spectrogram, sound, spectrum
from grooveborn.audio.stems.weights import Weights

CHUNK = 8 * RATE  # samples
PATCH_FRAMES, PATCH_MELS = 4, 16  # a token of the encoder
PATCHES = MELS // PATCH_MELS
TOKENS = 128  # rows that a thread takes through the feed-forward layers at a time
SLAB = 64  # spectrogram frames that `Separator._expand()` holds at a time
EPS, SPECTRAL_EPS = 1e-24, 1e-6
type Layer = dict[str, np.ndarray]
type Tick = Callable[[float], None]  # called with the work that was done since the last call, in seconds of a chunk


@dataclass(frozen=True, slots=True)
class Config:
    """The sizes of the network, from the model file."""

    stems: tuple[str, ...]
    encoder_dim: int
    encoder_depth: int
    encoder_heads: int
    pooled: int  # numbers that a patch of the encoder is described with
    dim: int
    heads: int
    bands: int
    spectral_heads: int
    strides: tuple[int, ...]

    @classmethod
    def from_dict(cls, d: dict) -> Config:
        return cls(**{**d, "stems": tuple(d["stems"]), "strides": tuple(d["strides"])})


class Encoder:
    """Describes chunks for the separator. Only one of its layers is in memory at a time."""

    def __init__(self, weights: Weights, workers: Workers) -> None:
        self.weights, self.workers = weights, workers
        self.config = Config.from_dict(weights.config)
        self.strides = (1, *self.config.strides)
        self.adapters = [weights.group(f"separator.adapters.{i}.") for i in range(len(self.strides))]

    def conditions(self, chunks: list[np.ndarray], tick: Tick) -> list[list[np.ndarray]]:
        """For each chunk (2, samples) what is added to the separator's layers: arrays (frames, dim)."""
        tokens = [self._tokens(chunk.mean(0)) for chunk in chunks]
        frames = math.ceil(CHUNK / HOP)
        width = PATCHES * self.config.pooled
        sums = [[np.zeros((len(range(0, frames, s)), width), F32) for s in self.strides] for _ in chunks]
        turn = self._rotation(len(tokens[0]) // PATCHES)
        self._collect(0, tokens, sums, frames)
        for i in range(self.config.encoder_depth):
            layer = self.weights.group(f"encoder.blocks.{i}.")
            for x in tokens:
                self._block(layer, x, turn)
                tick(1 / self.config.encoder_depth)
            if i == self.config.encoder_depth - 1:
                weight, bias = self.weights("encoder.norm.weight"), self.weights("encoder.norm.bias")
                tokens = [layer_norm(x, x, weight, bias) for x in tokens]
            self._collect(i + 1, tokens, sums, frames)
        return [[self._adapt(a, s) for a, s in zip(self.adapters, chunk, strict=True)] for chunk in sums]

    def _tokens(self, mono: np.ndarray) -> np.ndarray:
        """The mel spectrogram as (steps * PATCHES, dim)"""
        mel = mel_spectrogram(mono)
        steps = len(mel) // PATCH_FRAMES
        x = mel[:steps * PATCH_FRAMES].reshape(steps, PATCH_FRAMES, PATCHES, PATCH_MELS).swapaxes(1, 2)
        first, norm = self.weights.group("encoder.patch_embedding."), self.weights.group("encoder.patch_norm.")
        x = x.reshape(steps * PATCHES, -1) @ first["weight"] + first["bias"]
        return layer_norm(x, x, norm["weight"], norm["bias"])

    def _rotation(self, steps: int) -> Rotation:
        """Half of each head turns with the time, half with the pitch, 1 to 112 half turns from end to end."""
        speeds = np.pi * 2 ** np.linspace(0, math.log2(112), self.config.encoder_dim // self.config.encoder_heads // 4)
        time = np.linspace(-1, 1, steps)[:, None, None] * speeds
        pitch = np.linspace(-1, 1, PATCHES)[None, :, None] * speeds
        return rotation(np.concatenate(np.broadcast_arrays(time, pitch), -1).reshape(steps * PATCHES, -1))

    def _collect(self, index: int, tokens: list[np.ndarray], sums: list[list[np.ndarray]], frames: int) -> None:
        """Add what layer `index` says about each frame to the sums, with the weight each adapter gives it."""
        steps = len(tokens[0]) // PATCHES
        place = (np.arange(frames) * HOP / RATE * MEL_RATE / MEL_HOP - (PATCH_FRAMES - 1 / MEL_HOP) / 2) / PATCH_FRAMES
        place = np.clip(place, 0, steps - 1)
        left = place.astype(np.intp)
        share = (place - left).astype(F32)[:, None]
        for x, chunk in zip(tokens, sums, strict=True):
            pooled = x.reshape(len(x), self.config.pooled, -1).mean(-1).reshape(steps, -1)
            said = pooled[left] * (1 - share) + pooled[np.minimum(left + 1, steps - 1)] * share
            layer_norm(said, said)
            for adapter, stride, total in zip(self.adapters, self.strides, chunk, strict=True):
                total += said[::stride] * adapter["layer_weight"][index]

    @staticmethod
    def _adapt(adapter: Layer, total: np.ndarray) -> np.ndarray:
        x = gelu((total + adapter["layer_bias"]) @ adapter["proj_in.weight"] + adapter["proj_in.bias"])
        x = np.pad(x @ adapter["proj_out.weight"] + adapter["proj_out.bias"], ((1, 1), (0, 0)))
        return depthwise(x, adapter["conv.weight"], adapter["conv.bias"], np.empty((len(x) - 2, x.shape[1]), F32))

    def _block(self, w: Layer, x: np.ndarray, turn: Rotation) -> None:
        rows, dim = x.shape
        size = dim // self.config.encoder_heads
        qkv, attended = np.empty((rows, 3 * dim), F32), np.empty((rows, dim), F32)

        def project(start: int, stop: int) -> None:
            x_ = layer_norm(x[start:stop], work("norm", stop - start, dim), w["attention_norm.weight"], w["attention_norm.bias"])
            linear(x_, w["qkv.weight"], w["qkv.bias"], qkv[start:stop])

        def attend(head: int, _stop: int) -> None:
            q, k, v = (qkv[:, i * dim + head * size:i * dim + (head + 1) * size] for i in range(3))
            attention(rotate(q, turn, "q"), rotate(k, turn, "k"), v, attended[:, head * size:(head + 1) * size])

        def feed_forward(start: int, stop: int) -> None:
            count, own = stop - start, x[start:stop]
            step = work("out", count, dim)
            own += linear(attended[start:stop], w["attention_out.weight"], w["attention_out.bias"], step)
            x_ = layer_norm(own, work("norm", count, dim), w["feed_forward_norm.weight"], w["feed_forward_norm.bias"])
            both = linear(x_, w["feed_forward_in.weight"], w["feed_forward_in.bias"], work("wide", count, 8 * dim))
            gate = work("gate", count, 4 * dim)
            np.copyto(gate, both[:, :4 * dim])
            silu(gate)
            gate *= both[:, 4 * dim:]
            own += linear(gate, w["feed_forward_out.weight"], w["feed_forward_out.bias"], step)

        share = math.ceil(rows / self.workers.count)  # few big pieces: the weights are bigger than any cache
        self.workers.each(project, rows, share)
        self.workers.each(attend, self.config.encoder_heads)
        self.workers.each(feed_forward, rows, share)


class Separator:
    """Splits the spectrogram of a chunk into the parts, given the encoder's conditions."""

    def __init__(self, weights: Weights, workers: Workers) -> None:
        self.workers = workers
        self.config = Config.from_dict(weights.config)
        self.squeeze_, self.expand_ = weights.group("separator.encoder."), weights.group("separator.decoder.")
        self.layers = [(weights.group(f"separator.layers.{i}.time."), weights.group(f"separator.layers.{i}.band."))
                       for i in range(len(self.config.strides))]
        levels = range(int(math.log2(max(self.config.strides))))
        self.down_ = [weights.group(f"separator.downsample.{i}.") for i in levels]
        self.up_ = [weights.group(f"separator.upsample.{i}.") for i in levels]

    def separate(self, chunk: np.ndarray, conditions: list[np.ndarray], tick: Tick) -> np.ndarray:
        """(2, CHUNK) -> (stems, 2, CHUNK)"""
        spec = np.stack([spectrum(channel) for channel in chunk])  # (2, frames, bins)
        x = np.stack([spec[0].real, spec[0].imag, spec[1].real, spec[1].imag], -1)
        masks = self._expand(self._transform(self._squeeze(x), conditions, tick))
        out = np.empty((len(self.config.stems), *chunk.shape), F32)
        parts = 2 * len(self.config.stems)

        def back(i: int, _stop: int) -> None:
            stem, channel = divmod(i, 2)
            sound((masks[..., i] + 1j * masks[..., parts + i]) * spec[channel], out[stem, channel])

        self.workers.each(back, parts)
        return out

    def _transform(self, x: np.ndarray, conditions: list[np.ndarray], tick: Tick) -> np.ndarray:
        """The transformer over tokens (frames, bands, dim): in the middle layers with up to 8 times fewer frames."""
        x[:len(conditions[0])] += conditions[0][:, None]
        band_turn = self._rotation(self.config.bands)
        kept: list[np.ndarray] = []
        stride, work_left = 1, sum(1 / s for s in self.config.strides)
        for (time, band), next_stride, condition in zip(self.layers, self.config.strides, conditions[1:], strict=True):
            if next_stride > stride:
                kept.append(x)
                x = self._down(self.down_[len(kept) - 1], x)
            elif next_stride < stride:
                before = kept.pop()
                x = self._up(self.up_[len(kept)], x, before)
            stride = next_stride
            self._along_time(time, x, self._rotation(len(x)))
            self._along_bands(band, x, band_turn)
            x[:len(condition)] += condition[:, None]
            tick(1 / stride / work_left)
        return x

    def _rotation(self, length: int) -> Rotation:
        size = self.layers[0][0]["attention.qkv.weight"].shape[1] // 3 // self.config.heads
        return rotation(np.outer(np.arange(length), 10_000.0 ** (-np.arange(0, size, 2) / size)))

    def _along_time(self, w: Layer, x: np.ndarray, turn: Rotation) -> None:
        def one(band: int, _stop: int) -> None:
            tokens = work("band", len(x), x.shape[2])
            np.copyto(tokens, x[:, band])
            self._block(w, tokens, turn)
            x[:, band] = tokens

        self.workers.each(one, x.shape[1])

    def _along_bands(self, w: Layer, x: np.ndarray, turn: Rotation) -> None:
        def some(start: int, stop: int) -> None:
            for frame in x[start:stop]:
                self._block(w, frame, turn)

        self.workers.each(some, len(x), 4)

    def _block(self, w: Layer, x: np.ndarray, turn: Rotation) -> None:
        """Attention, a convolution (only along the time) and a feed-forward layer over one row of tokens, in place."""
        self._attend(w, x, turn)
        if "conv.conv.weight" in w:
            self._convolve(w, x)
        dim = x.shape[1]
        for start in range(0, len(x), TOKENS):
            part = x[start:start + TOKENS]
            x_ = rms_norm(part, w["feed_forward.0.weight"], EPS, work("norm", *part.shape))
            wide = gelu(linear(x_, w["feed_forward.1.weight"], w["feed_forward.1.bias"], work("wide", len(part), 4 * dim)))
            part += linear(wide, w["feed_forward.3.weight"], w["feed_forward.3.bias"], work("out", *part.shape))
            rms_norm(part, w["norm.weight"], EPS, part)

    def _attend(self, w: Layer, x: np.ndarray, turn: Rotation) -> None:
        heads, rows = self.config.heads, len(x)
        x_ = rms_norm(x, w["attention.norm.weight"], EPS, work("norm", *x.shape))
        width = w["attention.qkv.weight"].shape[1] // 3
        size = width // heads
        qkv = linear(x_, w["attention.qkv.weight"], None, work("qkv", rows, 3 * width))
        gate = sigmoid(linear(x_, w["attention.gate.weight"], w["attention.gate.bias"], work("gate", rows, heads)))
        joined = work("joined", rows, width)
        for head in range(heads):
            q, k, v = (qkv[:, i * width + head * size:i * width + (head + 1) * size] for i in range(3))
            out = work("head", rows, size)
            attention(rotate(q, turn, "q"), rotate(k, turn, "k"), v, out)
            v *= w["attention.value_gain"][head]
            out += v
            np.multiply(out, gate[:, head, None], out=joined[:, head * size:(head + 1) * size])
        x += linear(joined, w["attention.out.weight"], None, work("out", *x.shape))

    @staticmethod
    def _convolve(w: Layer, x: np.ndarray) -> None:
        rows, dim = x.shape
        kernel = w["conv.conv.weight"]
        half = len(kernel) // 2
        padded = work("padded", rows + 2 * half, dim)
        padded[:half] = padded[half + rows:] = 0
        for start in range(0, rows, TOKENS):
            part = x[start:start + TOKENS]
            x_ = rms_norm(part, w["conv.norm_in.weight"], EPS, work("norm", *part.shape))
            both = linear(x_, w["conv.proj_in.weight"], w["conv.proj_in.bias"], work("both", len(part), 2 * dim))
            np.multiply(both[:, :dim], sigmoid(both[:, dim:]), out=padded[half + start:half + start + len(part)])
        for start in range(0, rows, TOKENS):
            part = x[start:start + TOKENS]
            mixed = depthwise(padded[start:], kernel, w["conv.conv.bias"], work("mixed", *part.shape))
            silu(rms_norm(mixed, w["conv.norm_out.weight"], EPS, mixed))
            part += linear(mixed, w["conv.proj_out.weight"], w["conv.proj_out.bias"], work("out", *part.shape))

    def _down(self, w: Layer, x: np.ndarray) -> np.ndarray:
        """Half as many frames."""
        out = np.empty(((len(x) + 1) // 2, *x.shape[1:]), F32)
        half = len(w["conv.weight"]) // 2

        def some(start: int, stop: int) -> None:
            for i in range(start, stop):
                mixed = work("mixed", *x.shape[1:])
                np.copyto(mixed, w["conv.bias"])
                for j, weights in enumerate(w["conv.weight"], 2 * i - half):
                    if 0 <= j < len(x):
                        mixed += np.multiply(x[j], weights, out=work("depthwise", *mixed.shape))
                silu(rms_norm(linear(mixed, w["proj.weight"], w["proj.bias"], out[i]), w["norm.weight"], EPS, out[i]))

        self.workers.each(some, len(out), 8)
        return out

    def _up(self, w: Layer, x: np.ndarray, before: np.ndarray) -> np.ndarray:
        """Twice as many frames, and what the layer with that many frames had said."""
        out = np.empty_like(before)

        def some(start: int, stop: int) -> None:
            for i in range(start, stop):
                linear(before[i], w["proj.weight"], w["proj.bias"], out[i])
                out[i] += x[i // 2] if i % 2 == 0 else (x[i // 2] + x[min(i // 2 + 1, len(x) - 1)]) / 2

        self.workers.each(some, len(out), 8)
        return out

    def _between(self, w: Layer, x: np.ndarray, out: np.ndarray) -> None:
        """Attention between the bins and the bands of one frame, whichever way: (keys, dim) -> (queries, dim)"""
        queries, bias = w["attention.queries"], w["attention.bias"]
        heads, count, size = queries.shape
        dim = heads * size
        x_ = rms_norm(x, w["attention.norm.weight"], SPECTRAL_EPS, work("norm", *x.shape))
        pairs = linear(x_, w["attention.key_value.weight"], None, work("pairs", len(x), 2 * dim))
        joined = work("joined", count, dim)
        for head in range(heads):
            k, v = (pairs[:, (2 * head + i) * size:(2 * head + i + 1) * size] for i in range(2))
            attention(queries[head], k, v, joined[:, head * size:(head + 1) * size], bias[head])
        linear(joined, w["attention.out.weight"], None, out)
        x_ = rms_norm(out, w["attention.feed_forward_norm.weight"], SPECTRAL_EPS, work("norm", *out.shape))
        both = linear(x_, w["attention.feed_forward_in.weight"], w["attention.feed_forward_in.bias"],
                      work("wide", count, 4 * dim))
        gate = work("gate", count, 2 * dim)
        np.copyto(gate, both[:, 2 * dim:])
        silu(gate)
        gate *= both[:, :2 * dim]
        out += linear(gate, w["attention.feed_forward_out.weight"], w["attention.feed_forward_out.bias"],
                      work("out", *out.shape))

    def _squeeze(self, x: np.ndarray) -> np.ndarray:
        """The spectrogram (frames, bins, 4) as tokens (frames, bands, dim)."""
        w, frames = self.squeeze_, len(x)
        dim = w["norm_in.weight"].size
        middle = np.empty((frames, self.config.bands, dim), F32)
        out = np.empty((frames, self.config.bands, self.config.dim), F32)

        def first(start: int, stop: int) -> None:
            for i in range(start, stop):
                bins = convolve3(_around(x, i), w["conv_in.weight"], w["conv_in.bias"], work("bins", BINS, dim))
                self._between(w, rms_norm(bins, w["norm_in.weight"], SPECTRAL_EPS, bins), middle[i])

        def second(start: int, stop: int) -> None:
            for i in range(start, stop):
                bands = convolve3(_around(middle, i), w["conv_out.weight"], w["conv_out.bias"], out[i])
                rms_norm(bands, w["norm_out.weight"], SPECTRAL_EPS, bands)

        self.workers.each(first, frames, 4)
        self.workers.each(second, frames, 4)
        return out

    def _expand(self, x: np.ndarray) -> np.ndarray:
        """Tokens as masks (frames, bins, 2 * stems * 2): real parts, then imaginary ones. A few frames at a time: all
        of them would take half a gigabyte between the two steps."""
        w, frames = self.expand_, len(x)
        dim = w["conv_in.bias"].size
        middle = np.empty((SLAB + 2, BINS, dim), F32)  # the frames first - 1 … first + SLAB
        out = np.empty((frames, BINS, w["conv_out.bias"].size), F32)
        for first in range(0, frames, SLAB):
            count = min(SLAB, frames - first)

            def attend(start: int, stop: int, first: int = first) -> None:
                for i in range(start, stop):
                    bands = convolve3(_around(x, i), w["conv_in.weight"], w["conv_in.bias"], work("bins", x.shape[1], dim))
                    self._between(w, bands, middle[i - first + 1])

            def mask(start: int, stop: int, first: int = first) -> None:
                for i in range(start, stop):
                    rows = [middle[j - first + 1] if 0 <= j < frames else None for j in range(i - 1, i + 2)]
                    convolve3(rows, w["conv_out.weight"], w["conv_out.bias"], out[i])

            begin, end = first + 1 if first else 0, min(first + count + 1, frames)  # the slab before made two of them
            self.workers.each(lambda a, b, at=begin: attend(at + a, at + b), end - begin, 4)
            self.workers.each(lambda a, b, at=first: mask(at + a, at + b), count, 4)
            middle[:2] = middle[SLAB:]
        return out


def _around(x: np.ndarray, i: int) -> list[np.ndarray | None]:
    return [x[j] if 0 <= j < len(x) else None for j in range(i - 1, i + 2)]
