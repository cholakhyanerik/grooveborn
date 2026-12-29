"""The steps that neural networks are made of, for float32 arrays (rows, channels).

They write into work arrays that every thread keeps: fresh megabytes for each step would cost more than the arithmetic.
"""

import math
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import numpy as np

F32 = np.float32
BLOCK = 32_768  # numbers that one simple step goes through at a time: they stay in the cache of a processor core
SCORES = 3 * BLOCK  # attention scores that are held at a time
type Rotation = tuple[np.ndarray, np.ndarray]  # cosines and sines (rows, half of the channels)


class Scratch(threading.local):
    """Work arrays by name, one set per thread. The content is only good until the name is asked for again."""

    def __init__(self) -> None:
        self._held: dict[str, np.ndarray] = {}

    def __call__(self, name: str, *shape: int) -> np.ndarray:
        size = math.prod(shape)
        held = self._held.get(name)
        if held is None or held.size < size:
            held = self._held[name] = np.empty(size, F32)
        return held[:size].reshape(shape)


work = Scratch()


class Workers:
    """Threads that share the rows of a step: numpy lets go of the interpreter lock while it calculates."""

    def __init__(self, count: int) -> None:
        self.count = count
        quiet = partial(np.seterr, over="ignore", under="ignore")  # what overflows here ends as an exact 0 or 1
        self._pool = ThreadPoolExecutor(count, "stems", quiet)

    def each(self, step: Callable[[int, int], None], count: int, grain: int = 1) -> None:
        """Call `step(start, stop)` for pieces of `count` rows, `grain` at a time, and wait for all of them."""
        for _ in self._pool.map(lambda start: step(start, min(start + grain, count)), range(0, count, grain)):
            pass

    def close(self) -> None:
        self._pool.shutdown(cancel_futures=True)


def rms_norm(x: np.ndarray, weight: np.ndarray, eps: float, out: np.ndarray) -> np.ndarray:
    size = np.vecdot(x, x)[..., None]
    size /= x.shape[-1]
    size += F32(eps)
    np.divide(x, np.sqrt(size, out=size), out=out)
    out *= weight
    return out


def layer_norm(x: np.ndarray, out: np.ndarray, weight: np.ndarray | None = None,
               bias: np.ndarray | None = None) -> np.ndarray:
    np.subtract(x, x.mean(-1, keepdims=True), out=out)
    size = np.vecdot(out, out)[..., None]
    size /= x.shape[-1]
    size += F32(1e-5)
    out /= np.sqrt(size, out=size)
    if weight is not None:
        out *= weight
        out += bias
    return out


def linear(x: np.ndarray, weight: np.ndarray, bias: np.ndarray | None, out: np.ndarray) -> np.ndarray:
    np.matmul(x, weight, out=out)
    if bias is not None:
        out += bias
    return out


# erfc(z) = 1 / (1 + a1 z + … + a6 z^6)^16 to 3e-7 (Abramowitz and Stegun 7.1.28), for z = |x| / sqrt 2
_ERFC = [F32(a / 2 ** (n / 2)) for n, a in enumerate(
    (1.0, 0.0705230784, 0.0422820123, 0.0092705272, 0.0001520143, 0.0002765672, 0.0000430638))]


def gelu(x: np.ndarray) -> np.ndarray:
    """x * (1 + erf(x / sqrt 2)) / 2, in place; `x` lies in one piece."""
    flat = x.reshape(-1)
    for start in range(0, flat.size, BLOCK):
        part = flat[start:start + BLOCK]
        size, missing = np.abs(part, out=work("gelu size", part.size)), work("gelu missing", part.size)
        np.multiply(size, _ERFC[6], out=missing)
        for a in _ERFC[5:0:-1]:
            missing += a
            missing *= size
        missing += _ERFC[0]
        for _ in range(4):
            np.square(missing, out=missing)
        np.divide(size, missing, out=missing)  # |x| erfc(…): half of it is what separates the result from max(x, 0)
        missing *= F32(0.5)
        np.maximum(part, 0, out=part)
        part -= missing
    return x


def sigmoid(x: np.ndarray) -> np.ndarray:
    """In place."""
    np.exp(np.negative(x, out=x), out=x)
    x += F32(1)
    return np.reciprocal(x, out=x)


def silu(x: np.ndarray) -> np.ndarray:
    """x * sigmoid(x), in place; `x` lies in one piece."""
    flat = x.reshape(-1)
    for start in range(0, flat.size, BLOCK):
        part = flat[start:start + BLOCK]
        gate = work("silu", part.size)
        np.copyto(gate, part)
        part *= sigmoid(gate)
    return x


def attention(q: np.ndarray, k: np.ndarray, v: np.ndarray, out: np.ndarray, bias: np.ndarray | None = None) -> None:
    """softmax(q kT / sqrt(channels) + bias) v for one head, a few rows of `q` at a time."""
    rows, scale = max(8, SCORES // len(k)), F32(1 / math.sqrt(q.shape[1]))
    for start in range(0, len(q), rows):
        part = slice(start, min(start + rows, len(q)))
        scores = work("scores", part.stop - start, len(k))
        np.matmul(q[part], k.T, out=scores)
        scores *= scale
        if bias is not None:
            scores += bias[part]
        scores -= scores.max(1, keepdims=True)
        np.exp(scores, out=scores)
        scores /= scores.sum(1, keepdims=True)
        np.matmul(scores, v, out=out[part])


def rotation(angles: np.ndarray) -> Rotation:
    return np.cos(angles).astype(F32), np.sin(angles).astype(F32)


def rotate(x: np.ndarray, turn: Rotation, name: str) -> np.ndarray:
    """Rotary position embedding of `x`, in the work array `name`: channel i and i + half are a pair."""
    half = x.shape[1] // 2
    real, imaginary = x[:, :half], x[:, half:]
    cos, sin = turn
    out, other = work(name, *x.shape), work("rotate", len(x), half)
    np.multiply(real, cos, out=out[:, :half])
    out[:, :half] -= np.multiply(imaginary, sin, out=other)
    np.multiply(real, sin, out=out[:, half:])
    out[:, half:] += np.multiply(imaginary, cos, out=other)
    return out


def depthwise(x: np.ndarray, kernel: np.ndarray, bias: np.ndarray, out: np.ndarray) -> np.ndarray:
    """Every channel's own convolution along the rows: `x` has len(kernel) - 1 more rows than `out`."""
    np.copyto(out, bias)
    for i, weights in enumerate(kernel):
        out += np.multiply(x[i:i + len(out)], weights, out=work("depthwise", *out.shape))
    return out


def convolve3(rows: list[np.ndarray | None], weight: np.ndarray, bias: np.ndarray, out: np.ndarray) -> np.ndarray:
    """3x3 convolution for one frame. `rows`: the frame before it, itself and the one after it (bins, channels), None
    outside the song; `weight` (3, 3, channels in, channels out)."""
    np.copyto(out, bias)
    bins = len(out)
    for frame, row in enumerate(rows):
        if row is None:
            continue
        for shift in (-1, 0, 1):
            first, last = max(0, -shift), bins - max(0, shift)
            part = work("convolve3", last - first, out.shape[1])
            out[first:last] += np.matmul(row[first + shift:last + shift], weight[frame, shift + 1], out=part)
    return out
