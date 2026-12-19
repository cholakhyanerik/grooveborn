<p align="center"><img src="packaging/icon.png" width="96" alt="Grooveborn logo"></p>

<h1 align="center">Grooveborn</h1>
<p align="center"><b>Fast, cross-platform music studio</b> · Windows · macOS · Linux<br>
UI in Հայերեն · Русский · English</p>

Grooveborn is a digital audio workstation written in Python 3.15 with Qt (PySide6).
Program beats in the step sequencer, play the built-in synth, drums and sampler,
record audio and MIDI, mix with effects, sends and automation, and export your
song. The first store release targets the **Microsoft Store**.

![Grooveborn](store/screenshots/01-arrangement.png)

## Features

| Area | What you get |
|---|---|
| Arrangement | Tracks, MIDI & audio clips, move / resize / trim / split / duplicate, linked (pattern) clips with *Make unique*, loop region, snap grid incl. triplets, zoom, rubber-band selection, copy/paste, drag & drop of audio and MIDI files |
| Piano roll | Draw, move, resize, erase notes, velocity lane, quantize, transpose, duplicate, copy/paste, note preview |
| Step sequencer | FL-style drum grid (8 pads × 16 steps per bar), accents, any pattern length |
| Instruments | **Synth** (2 oscillators with PolyBLEP, noise, ADSR, resonant LP/HP/BP filter with its own envelope, 7 presets), **Drums** (synthesised factory kit + load your own samples per pad, choke, tune, decay), **Sampler** (chromatic, root/tune/attack/release) |
| Effects | EQ (3 band), filter, compressor, limiter, delay (tempo-synced, ping-pong), reverb (Freeverb), distortion, chorus, utility (gain/width/mono) |
| Mixer | Faders with peak meters, pan, mute/solo, record arm, insert chains with bypass, return tracks with post-fader sends, master chain |
| Automation | Volume, pan and every device parameter (built-in and plug-in), drawn on lanes under each track |
| Tempo | Tempo lane (View → Tempo Lane, `Ctrl+Shift+M`): tempo changes and linear ramps; notes, audio, automation, metronome, tempo-synced effects and plug-ins follow it; exported to MIDI and DAWproject |
| Audio warping | Per clip: *Off* (audio keeps its speed), *Stretch* (phase-vocoder time-stretch, pitch stays) or *Repitch* (tape-style); original tempo set by hand or *Detect tempo*; follows tempo automation too |
| Plug-ins | **VST3** and **CLAP** instruments and effects on Windows, macOS and Linux: scanning in a separate process (a crashing plug-in can't take the app down), native editor windows, parameters as knobs, automation, state saved in the project, offline export |
| Audio drivers | WASAPI (default on Windows), **ASIO** (Options → Audio Settings, restart), Core Audio, ALSA/JACK/PulseAudio through PortAudio |
| Recording | Audio from any input (latency-compensated), MIDI from a MIDI keyboard or the computer keyboard |
| Files | Self-contained `.grooveborn` projects (zip with samples), autosave & crash recovery, import WAV/FLAC/OGG/MP3/AIFF and MIDI, export WAV 16/24/32f, FLAC, OGG, stems, MIDI, **DAWproject** (open in Bitwig, Studio One / Fender Studio Pro, Cubase) |
| Speed | Lock-free audio thread, vectorised DSP (no per-sample Python loops), only visible items painted, waveform peak caches, Python 3.15 `lazy import` for a quick start |

## Quick start (uv)

```bash
# install uv once: https://docs.astral.sh/uv/getting-started/installation/
uv sync                 # creates .venv with Python 3.15.3 and all dependencies
uv run grooveborn          # start the app
uv run pytest           # run the test-suite
```

Managing dependencies:

```bash
uv add <package>        # add a runtime dependency
uv add --dev <package>  # add a development tool
uv remove <package>     # remove a dependency
uv lock --upgrade       # refresh uv.lock to the newest allowed versions
```

MIDI keyboards work out of the box on Windows. On macOS/Linux install the
optional extra: `uv sync --extra midi`. On Linux PortAudio must be present
(`sudo apt install libportaudio2`).

## Using Grooveborn

* **Space** play/pause · **Enter** stop (twice: back to start) · **R** record · **L** loop · **M** metronome
* Double-click an empty spot on an instrument track to create a clip, double-click a clip to edit its notes.
* **Ctrl+K** turns the computer keyboard into a piano (Z…M and Q…U, `[` `]` change octave).
* Right-click any knob → *Show Automation Lane*. Click the lane to add points, right-click to delete.
* Press **F1** for all shortcuts.
* **Plug-ins:** Browser → *Plug-ins* → *Scan*. Double-click an instrument to create a track, an effect to add it
  to the selected track (or use *+ Effect → Plug-ins*). The *Editor* button opens the plug-in's own window.
  Default folders: `C:\Program Files\Common Files\VST3` / `…\CLAP` (Windows), `/Library/Audio/Plug-Ins/VST3|CLAP`
  and `~/Library/…` (macOS), `~/.vst3`, `~/.clap`, `/usr/lib/vst3|clap` (Linux); add more with *Add folder…*.
* **Tempo automation:** show the tempo lane, click to add points (the first click also pins the current tempo at
  bar 1), drag them, right-click to delete, double-click to type an exact value.
* **Warping:** right-click an audio clip → *Warp*. New clips remember the tempo at the place they were dropped.

## Project layout

```
src/grooveborn/
  core/      model, document (snapshot undo), project files, MIDI, DAWproject, presets
  audio/     engine (real-time + offline render), instruments, effects, DSP, samples, MIDI input,
             warp (time-stretch / repitch), plugins/ (CLAP + VST3 hosts written with ctypes, scanner)
  ui/        main window, arrangement, piano roll, step sequencer, mixer, devices, browser, dialogs
  i18n.py, i18n_strings.py   translations (hy / ru / en)
packaging/   PyInstaller spec, MSIX manifest + build script, icons
store/       Microsoft Store listing texts, privacy policy, screenshots
tests/       pytest suite (core, engine, i18n completeness, UI smoke tests, export)
```

### Architecture in one minute

* **Document** holds the project (pure dataclasses). Every edit runs inside
  `doc.edit(...)` / `begin()`…`commit()`, which snapshots the project for
  undo and notifies listeners with a scope (`content`, `params`, …).
* **Engine** compiles the project into an immutable snapshot of sample-accurate
  note/clip arrays (`rebuild()`), or just updates parameters (`sync_params()`).
  The audio callback reads that snapshot – no locks, no project access.
* Offline export uses the same engine code with its own instances, in a worker thread.
* **Tempo map** (`core/tempo.py`): beats ↔ seconds with exact maths for linear ramps; the engine converts
  every beat position to an absolute sample position when it compiles the timeline.
* **Plug-ins** are created and destroyed on the UI thread; `process()` runs on the audio thread.
  The hosts talk to the C ABIs directly through `ctypes` (no compiled extension, no GPL wrapper):
  CLAP (MIT) and VST 3 (MIT since VST SDK 3.8). Scanning runs `grooveborn --scan-plugin` in a child process.

## Publishing to the Microsoft Store

1. **Partner Center** → *Apps and games* → *New product* → *MSIX or PWA app* → reserve the name **Grooveborn**.
2. Open *Product management → Product identity* and copy *Package/Identity/Name*,
   *Package/Identity/Publisher* and *Package/Properties/PublisherDisplayName* into
   `packaging/windows/store.env` (start from `store.env.example`).
3. On Windows with the Windows SDK installed:
   ```powershell
   powershell -ExecutionPolicy Bypass -File packaging\windows\build_msix.ps1 -Register  # local test install
   powershell -ExecutionPolicy Bypass -File packaging\windows\build_msix.ps1            # makes dist\Grooveborn-x.y.z.0-x64.msix
   ```
4. Create a submission: upload the `.msix` (the Store signs it), fill the listing
   from `store/listing.md`, add the screenshots from `store/screenshots/`, and set the privacy
   policy URL to a published copy of `store/PRIVACY.md` (for example via GitHub Pages).
   The package declares the `runFullTrust` and `microphone` capabilities — explain them
   in the submission notes ("desktop app; microphone is used only for recording").
5. Bump `__version__` in `src/grooveborn/__init__.py` for every new submission.

macOS (`Grooveborn.app`) and Linux builds use the same spec:
`uv run pyinstaller packaging/grooveborn.spec --noconfirm`.

## Roadmap

* Plug-in delay compensation (PDC), sidechain inputs, multi-output instruments, plug-in presets browser
* Warp markers inside a clip (the current warp follows one original tempo per clip), time-signature automation
* MIDI CC, pitch bend and MPE, MIDI learn for knobs
* Take lanes / comping, punch-in recording, count-in
* Multi-channel audio interfaces
* Store version: paid edition / in-app purchase (through the author's ԱՁ)

## Support

Grooveborn is free. If it helps you, please consider sponsoring development:
https://github.com/sponsors/cholakhyanerik

## License

Copyright © 2026 Erik Cholakhyan. All rights reserved — see [LICENSE](LICENSE) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
