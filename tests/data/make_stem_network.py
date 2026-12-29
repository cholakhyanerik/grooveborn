"""How `stem_network.npz` was made: what Meta's own code answers for a tiny network with made-up numbers.

    git clone https://github.com/facebookresearch/stem-fission <folder>   # 68b464e
    uv run --no-project --with torch==2.16.0 --with numpy python tests/data/make_stem_network.py <folder>

The code needs torchaudio for two functions; where it has no wheel, put a stand-in with `functional.resample` and
`functional.melscale_fbanks` on PYTHONPATH.
"""

import json
import sys
from pathlib import Path

sys.path[:0] = [sys.argv[1], str(Path(__file__).parents[1])]

import numpy as np
import torch
from stem_fission import encoder, separator
from stem_network import EVERY, made_up, sound

encoder.POOLED_DIM, encoder.FEATURE_DIM, separator.HEAD_DIM = 8, 64, 8
parts = {
    "encoder.": encoder.AudioEncoder(encoder.EncoderConfig(dim=32, depth=2, heads=2)),
    "separator.": separator.Separator(separator.SeparatorConfig(
        stems=4, dim=16, heads=2, bands=6, spectral_dim=8, spectral_heads=2, feature_layers=3, feature_dim=64,
        strides=(1, 2, 1), conv_kernel=9, value_gain=True)),
}
shapes = {prefix + name: list(a.shape) for prefix, net in parts.items() for name, a in net.state_dict().items()}
arrays = made_up(shapes)
for prefix, net in parts.items():
    net.load_state_dict({name: torch.from_numpy(arrays[prefix + name]) for name in net.state_dict()})
with torch.inference_mode():
    chunk = torch.from_numpy(sound(8.0).T.copy())[None]
    stems = parts["separator."](chunk, parts["encoder."](chunk), 1)[0].numpy()
np.savez_compressed(Path(__file__).with_name("stem_network.npz"), shapes=json.dumps(shapes), stems=stems[:, :, ::EVERY])
