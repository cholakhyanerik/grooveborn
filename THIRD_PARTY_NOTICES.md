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

## LGPL compliance (Qt, libsndfile)

The Windows build is a PyInstaller "one-folder" build: the Qt and libsndfile
libraries are separate DLL files next to `Grooveborn.exe`, unmodified, so users can
replace them with their own builds. Source code of these libraries is available
from https://download.qt.io/ and https://github.com/libsndfile/libsndfile.
A copy of the LGPL-3.0 is available at https://www.gnu.org/licenses/lgpl-3.0.txt.

DAWproject is an open format by Bitwig GmbH and PreSonus Software Ltd (MIT).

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
  products) or GPLv3. Before publishing a build with ASIO enabled, sign Steinberg's ASIO licence agreement (GB-42).
