"""The model file: numbers of one byte with a scale per output, in the layout of `safetensors`.

`packaging/stem_model.py` makes it from the published weights. It comes with the app, so it is trusted; what is checked here
only tells a damaged or cut file from a good one.
"""

import json
import math
import sys
from pathlib import Path

import numpy as np

MODEL_FILE = "stem-fission-v1-small.safetensors"
SCALE = ".scale"
MAX_HEADER = 1 << 20
TYPES = {"I8": np.dtype(np.int8), "F32": np.dtype("<f4")}


class ModelError(Exception):
    """The model file is missing or damaged."""


def model_path() -> Path:
    """Where the model is: inside a built app, or in `models/` of the repository (`packaging/stem_model.py`)."""
    root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).parents[4]
    return root / "models" / MODEL_FILE


class Weights:
    """The arrays of a model file by name. The file is mapped into memory, not read: one layer is used at a time."""

    def __init__(self, path: Path) -> None:
        try:
            self._data = np.memmap(path, np.uint8, mode="r")
            size = int.from_bytes(self._data[:8].tobytes(), "little")
            if not 0 < size <= min(MAX_HEADER, len(self._data) - 8):
                raise ValueError(f"a header of {size} bytes")
            header = json.loads(self._data[8:8 + size].tobytes())
            self.config: dict = json.loads(header.pop("__metadata__")["config"])
            self._start = 8 + size
            self._entries = {name: (TYPES[e["dtype"]], tuple(e["shape"]), *e["data_offsets"]) for name, e in header.items()}
            if self._start + max(end for *_, end in self._entries.values()) != len(self._data):
                raise ValueError("the file is cut")
            if any(math.prod(shape) * dtype.itemsize != end - start for dtype, shape, start, end in self._entries.values()):
                raise ValueError("an array isn't as long as its shape says")
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            raise ModelError(f"{path.name}: {exc}") from exc

    def __call__(self, name: str) -> np.ndarray:
        """The array as float32."""
        array = self._stored(name)
        if name + SCALE not in self._entries:
            return array.astype(np.float32)
        return np.multiply(array, self._stored(name + SCALE), dtype=np.float32)

    def _stored(self, name: str) -> np.ndarray:
        dtype, shape, start, end = self._entries[name]
        return self._data[self._start + start:self._start + end].view(dtype).reshape(shape)

    def group(self, prefix: str) -> dict[str, np.ndarray]:
        """All arrays whose names begin with `prefix`, by the rest of their names."""
        return {name.removeprefix(prefix): self(name) for name in self._entries
                if name.startswith(prefix) and not name.endswith(SCALE)}
