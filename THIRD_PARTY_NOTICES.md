# Third-party software

Grooveborn ships with the following open-source components. Their licences apply
to those components only.

| Component | Used for | Licence |
|---|---|---|
| Qt 6 / Qt for Python (PySide6, Shiboken6) | User interface | LGPL-3.0 (dynamically linked, unmodified) |
| NumPy | Audio maths | BSD-3-Clause |
| SciPy | Filters, resampling | BSD-3-Clause |
| python-sounddevice | Audio I/O | MIT |
| PortAudio (bundled with sounddevice) | Audio I/O | MIT |
| python-soundfile | Audio files | BSD-3-Clause |
| libsndfile (bundled with soundfile) | WAV/FLAC/OGG/MP3 reading & writing | LGPL-2.1-or-later |
| CPython | Runtime | PSF License |
| Stem Fission v1-Small (Meta): weights, and the maths of the network | Separating a song into tracks | MIT |
| PupuM2D (the audio encoder inside Stem Fission) | Separating a song into tracks | MIT |

## LGPL compliance (Qt, libsndfile)

The Windows build is a PyInstaller "one-folder" build: the Qt and libsndfile
libraries are separate DLL files next to `Grooveborn.exe`, unmodified, so users can
replace them with their own builds. Source code of these libraries is available
from https://download.qt.io/ and https://github.com/libsndfile/libsndfile.
A copy of the LGPL-3.0 is available at https://www.gnu.org/licenses/lgpl-3.0.txt.

DAWproject is an open format by Bitwig GmbH and PreSonus Software Ltd (MIT).

## Stem Fission and PupuM2D

`models/stem-fission-v1-small.safetensors` holds the published weights of
[Stem Fission](https://github.com/facebookresearch/stem-fission) v1-Small, stored with one byte per number. Its audio
encoder is derived from [PupuM2D](https://github.com/sizigi/PupuM2D). `src/grooveborn/audio/stems/` runs the network in
NumPy, written after Stem Fission's code. Both are under the MIT licence:

> Copyright (c) Meta Platforms, Inc. and affiliates.
> Copyright (c) 2026 PupuM2D contributors
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
> documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
> rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
> persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
> Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
> WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
> COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
> OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Plug-in standards and drivers

* **VST 3** — Grooveborn implements a host for the VST 3 interfaces in its own Python code (`ctypes`),
  following the VST 3 SDK headers, which Steinberg Media Technologies GmbH publishes under the MIT
  licence since VST SDK 3.8. No SDK code is bundled. VST is a registered trademark of Steinberg Media
  Technologies GmbH; check Steinberg's logo/trademark guidelines before using the VST logo in the
  store listing.
* **CLAP** — host implemented from the CLAP headers (MIT, free-audio/clap). No CLAP code is bundled.
* **ASIO** — builds for users contain only PortAudio without ASIO: `packaging/grooveborn.spec` leaves the other DLL
  out, and the app then hides its ASIO setting. Run from source on Windows, sounddevice's own package has the ASIO-enabled
  DLL, which is used only when the user enables ASIO in the audio settings. ASIO is a trademark and software of Steinberg Media
  Technologies GmbH; the ASIO SDK is offered under a free Steinberg licence agreement (for closed-source
  products) or GPLv3. Before publishing a build with ASIO enabled, sign Steinberg's ASIO licence agreement (GB-59).
