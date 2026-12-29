"""Makes `models/stem-fission-v1-small.safetensors`, the network behind "Separate into tracks".

    uv run python packaging/stem_model.py

Downloads the weights that Meta published (MIT licence, 1.8 GB, once), checks them, and writes them in the layout and
number format of `grooveborn.audio.stems.weights`. The app itself never goes online: builds take the finished file along.
"""

import argparse
import hashlib
import json
import pickle
import urllib.request
import zipfile
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from grooveborn.audio.stems.weights import MODEL_FILE, SCALE

ROOT = Path(__file__).resolve().parents[1]
REVISION = "ae009a93ae9a4eeecc05568b55ce9f13056ca335"
BASE = f"https://huggingface.co/facebook/stem-fission/resolve/{REVISION}/"
CONFIG = {
    "stems": ["drums", "bass", "other", "vocals"], "encoder_dim": 1024, "encoder_depth": 24, "encoder_heads": 16,
    "pooled": 128, "dim": 384, "heads": 6, "bands": 128, "spectral_heads": 4, "strides": [1, 2, 4, 8, 8, 4, 2, 1],
}
type Arrays = dict[str, np.ndarray]


@dataclass(frozen=True, slots=True)
class Source:
    """A published checkpoint and the part of the network that it holds."""

    prefix: str
    name: str
    sha256: str


SOURCES = (
    Source("encoder.", "stem-fission-v1-Small-encoder-da2aaa09.pt",
           "da2aaa09c546e89a4cb7329797e0dc8c7430befb42652e62fe184f6b71b3ceee"),
    Source("separator.", "stem-fission-v1-Small-separator-967e9642.pt",
           "967e9642af28005e741453542be00846cccb0dbd58bff67c0164514f60ebcef3"),
)


# ---- the published files ---------------------------------------------------------------------------------------------
def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(source: Source, folder: Path) -> Path:
    """The checkpoint in `folder`, downloaded if it isn't there. Only the file with the known hash is ever used."""
    path = folder / source.name
    if not path.is_file():
        print(f"Downloading {source.name}…", flush=True)
        part = path.with_suffix(".part")
        with urllib.request.urlopen(BASE + source.name, timeout=60) as reply, part.open("wb") as f:
            while block := reply.read(1 << 20):
                f.write(block)
        part.replace(path)
    if sha256(path) != source.sha256:
        raise SystemExit(f"{path} isn't the file that was published: delete it and start again")
    return path


class _Reader(pickle.Unpickler):
    """Reads PyTorch's list of tensors and nothing else: every other name in the pickle is refused."""

    def __init__(self, archive: zipfile.ZipFile, root: str) -> None:
        super().__init__(archive.open(f"{root}/data.pkl"))
        self._archive, self._root = archive, root

    def find_class(self, module: str, name: str) -> object:
        known: dict[tuple[str, str], object] = {
            ("collections", "OrderedDict"): OrderedDict, ("torch", "FloatStorage"): np.dtype("<f4"),
            ("torch._utils", "_rebuild_tensor_v2"): self._tensor}
        if (module, name) not in known:
            raise pickle.UnpicklingError(f"{module}.{name} isn't allowed")
        return known[module, name]

    def persistent_load(self, pid: tuple) -> np.ndarray:
        _storage, dtype, key, _device, _count = pid
        return np.frombuffer(self._archive.read(f"{self._root}/data/{key}"), dtype)

    @staticmethod
    def _tensor(storage: np.ndarray, offset: int, shape: tuple[int, ...], strides: tuple[int, ...], *_rest) -> np.ndarray:
        last = offset + sum((n - 1) * s for n, s in zip(shape, strides, strict=True))
        if min((offset, *shape, *strides), default=0) < 0 or last >= len(storage):
            raise pickle.UnpicklingError("a tensor reaches beyond its numbers")
        strides = tuple(s * storage.itemsize for s in strides)
        return np.lib.stride_tricks.as_strided(storage[offset:], shape, strides, writeable=False)


def read_checkpoint(path: Path) -> Arrays:
    with zipfile.ZipFile(path) as archive:
        root = archive.namelist()[0].split("/")[0]
        return dict(_Reader(archive, root).load())


# ---- the app's layout ------------------------------------------------------------------------------------------------
def _pairs_apart(qkv: np.ndarray, heads: int) -> np.ndarray:
    """Rotary embeddings turn channels in pairs. For q and k, the first ones of all pairs come before the second ones,
    so that numpy turns them in one go; their product stays the same."""
    parts = qkv.reshape(3, heads, -1, qkv.shape[1])
    q_and_k = np.concatenate([parts[:2, :, ::2], parts[:2, :, 1::2]], axis=2)
    return np.concatenate([q_and_k, parts[2:]]).reshape(qkv.shape)


def _bias_pairs_apart(bias: np.ndarray, heads: int) -> np.ndarray:
    return _pairs_apart(bias[:, None], heads)[:, 0]


def convert(name: str, a: np.ndarray, config: dict) -> np.ndarray:
    """An array of PyTorch's in the layout that `network.py` multiplies with: inputs first, outputs last."""
    heads = config["encoder_heads"] if name.startswith("encoder.") else config["heads"]
    if name.endswith("qkv.weight"):
        return _pairs_apart(a, heads).T
    if name.endswith("qkv.bias"):
        return _bias_pairs_apart(a, heads)
    if name.endswith("value_gain"):
        return a.ravel()
    if name == "encoder.patch_embedding.weight":
        return a.reshape(len(a), -1).T
    if a.ndim == 4:  # 3x3 convolutions
        return a.transpose(2, 3, 1, 0)
    if a.ndim == 3 and a.shape[1] == 1:  # one channel at a time
        return a[:, 0].T
    if a.ndim == 2 and name.endswith(".weight"):
        return a.T
    return a


def quantize(a: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """One byte per number, and the scale of every output."""
    scale = np.abs(a).max(axis=0) / 127
    scale[scale == 0] = 1
    return np.rint(a / scale).astype(np.int8), scale.astype(np.float32)


def write_model(path: Path, arrays: Arrays, config: dict, small: Callable[[str, np.ndarray], bool],
                expected: str | None = None) -> None:
    """`small` says which arrays are worth one byte per number. A file with another hash than `expected` isn't kept: a
    build would take it along."""
    header: dict = {"__metadata__": {"config": json.dumps(config), "licence": "MIT", "copyright":
                                     "Meta Platforms, Inc. and affiliates; PupuM2D contributors"}}
    data: list[np.ndarray] = []
    end = 0

    def add(name: str, a: np.ndarray, dtype: str) -> None:
        nonlocal end
        header[name] = {"dtype": dtype, "shape": a.shape, "data_offsets": [end, end + a.nbytes]}
        data.append(np.ascontiguousarray(a))
        end += a.nbytes

    for name, a in arrays.items():
        if small(name, a):
            numbers, scale = quantize(a)
            add(name + SCALE, scale, "F32")
            add(name, numbers, "I8")
        else:
            add(name, a.astype("<f4"), "F32")
    text = json.dumps(header).encode()
    text += b" " * (-len(text) % 64 + 56)  # the numbers begin at a multiple of 64
    part = path.with_suffix(".part")
    with part.open("wb") as f:
        f.write(len(text).to_bytes(8, "little") + text)
        for a in data:
            f.write(a.tobytes())
    if expected and (found := sha256(part)) != expected:
        part.unlink()
        raise SystemExit(f"The model has the hash {found}, not the expected one: numpy or this script calculates "
                         "differently now")
    part.replace(path)


def worth_a_byte(name: str, a: np.ndarray) -> bool:
    """The big matrices, 98 % of the numbers: one byte each changes the sound by -38 to -53 dB, far below what the network
    itself gets wrong. The small tables have single values that matter: with them it was -3 to -10 dB."""
    return a.ndim == 2 and a.size >= 100_000 and not name.endswith("layer_weight")


MODEL_SHA256 = "5196d66f5f0c71f631cd6f18e15d732e8d3158a7941c4efc068385044d91313a"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--downloads", type=Path, default=ROOT / "build" / "stem-model", help="where the weights are kept")
    folder = parser.parse_args().downloads
    path = ROOT / "models" / MODEL_FILE
    if path.is_file() and sha256(path) == MODEL_SHA256:
        print(f"{path} is up to date")
        return
    folder.mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(exist_ok=True)
    arrays = {source.prefix + name: convert(source.prefix + name, a, CONFIG)
              for source in SOURCES for name, a in read_checkpoint(fetch(source, folder)).items()}
    write_model(path, arrays, CONFIG, worth_a_byte, MODEL_SHA256)
    print(f"{path}: {path.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
