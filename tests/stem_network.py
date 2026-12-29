"""A tiny network in place of the real one (455 MB): the same code, made-up numbers. It separates nothing."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import numpy as np

DATA = Path(__file__).parent / "data" / "stem_network.npz"
EVERY = 2003  # each so many-th sample of Meta's answer is kept
CONFIG = {"stems": ["drums", "bass", "other", "vocals"], "encoder_dim": 32, "encoder_depth": 2, "encoder_heads": 2,
          "pooled": 8, "dim": 16, "heads": 2, "bands": 6, "spectral_heads": 2, "strides": [1, 2, 1]}


def made_up(shapes: dict[str, list[int]]) -> dict[str, np.ndarray]:
    numbers, out = np.random.RandomState(7), {}  # this generator never changes, unlike default_rng()
    for name, shape in shapes.items():
        a = numbers.standard_normal(tuple(shape)).astype(np.float32) * np.float32(0.3 if len(shape) > 1 else 0.5)
        out[name] = (a + np.float32("norm" in name and name.endswith("weight"))).astype(np.float32)
    return out


def sound(seconds: float) -> np.ndarray:
    """(frames, 2) at 44.1 kHz: two tones and some noise."""
    n = int(seconds * 44100)
    t, noise = np.arange(n) / 44100, np.random.RandomState(3)
    left = 0.3 * np.sin(2 * np.pi * 220 * t) + 0.05 * noise.standard_normal(n)
    right = 0.2 * np.sin(2 * np.pi * 554 * t) * (t % 0.5 < 0.1) + 0.05 * noise.standard_normal(n)
    return np.stack([left, right], 1).astype(np.float32)


def stem_model() -> ModuleType:
    """`packaging/stem_model.py`, which makes the model file"""
    path = Path(__file__).parents[1] / "packaging" / "stem_model.py"
    spec = importlib.util.spec_from_file_location("stem_model", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["stem_model"] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def write_tiny_model(path: Path, small: bool = False) -> Path:
    tool = stem_model()
    arrays = made_up(json.loads(str(np.load(DATA)["shapes"])))
    arrays = {name: tool.convert(name, a, CONFIG) for name, a in arrays.items()}
    tool.write_model(path, arrays, CONFIG, lambda _name, a: small and a.ndim == 2)
    return path
