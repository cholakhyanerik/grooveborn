<p align="center"><img src="packaging/icon.png" width="96" alt="Grooveborn logo"></p>

<h1 align="center">Grooveborn</h1>
<p align="center"><b>Fast, cross-platform music studio</b> · Windows · macOS · Linux<br>
UI in Հայերեն · Русский · English</p>

- A digital audio workstation written in Python 3.15 with Qt (PySide6).
- Program beats in the step sequencer, play the built-in synth, drums and sampler, record audio and MIDI.
- Mix with effects, sends and automation, use your VST3/CLAP plug-ins, export your song.
- **Windows:** free in the [Microsoft Store](https://apps.microsoft.com/detail/9PN2BQL0TGLS). macOS and Linux run from
  source.

![Grooveborn](store/screenshots/en/01-arrangement.png)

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
| Separate into tracks | Splits a finished song into vocals + instrumental, or vocals, drums, bass and other: right-click an audio clip. Runs on your own computer, offline, in the background; takes about 3.5 times the length of the music on a laptop |
| Plug-ins | **VST3** and **CLAP** instruments and effects on Windows, macOS and Linux: scanning in a separate process (a crashing plug-in can't take the app down), native editor windows, parameters as knobs, automation, state saved in the project, offline export |
| Audio drivers | WASAPI (default on Windows), **ASIO** (from source only: Options → Audio Settings, restart), Core Audio, ALSA/JACK/PulseAudio through PortAudio |
| Recording | Audio from any input, MIDI from a MIDI keyboard or the computer keyboard; **count-in** of 1 or 2 bars; **punch in/out**: only the loop region is recorded and replaced, the song plays on around it. Takes lie where they were played, also after a jump of the playhead |
| Files | Self-contained `.grooveborn` projects (zip with samples), autosave & crash recovery, import WAV/FLAC/OGG/MP3/AIFF and MIDI, export WAV 16/24/32f, FLAC, OGG, stems, MIDI, **DAWproject** (open in Bitwig, Studio One / Fender Studio Pro, Cubase) |
| Speed | Lock-free audio thread, vectorised DSP (no per-sample Python loops), only visible items painted, waveform peak caches, Python 3.15 `lazy import` for a quick start |

## Quick start (uv)

A new computer? [Clean computer](#clean-computer) has every step.

```bash
# install uv once: https://docs.astral.sh/uv/getting-started/installation/
uv sync                 # creates .venv with the right Python and all dependencies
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

## Clean computer

From nothing to the running app. Tried on Windows 11 with a fresh clone; on Ubuntu, CI installs and tests the same way.

| Program | Version | What for |
|---|---|---|
| Git | any current one | the code |
| uv | 0.14 or newer | dependencies, starting, testing |
| Python | 3.15.3 | the app; uv downloads it if the computer has none |
| Google Drive | any current one | owner only: the private copy of what git ignores |
| GitHub CLI | any current one | only to push, and to see CI |
| Node.js | 22.19 or newer | only for the website in `web/` |
| Windows SDK | any for Windows 10 or 11 | only for a Store package built by hand |

**Windows**, in PowerShell:

```powershell
# 1. Programs. Afterwards close PowerShell and open it again.
winget install Git.Git astral-sh.uv Python.Python.3.15

# 2. The code. The folder's name has to stay "grooveborn".
git clone https://github.com/cholakhyanerik/grooveborn C:\dev\grooveborn
cd C:\dev\grooveborn

# 3. Owner only, before an AI agent starts here: what git ignores, and the agents' memory.
#    First `winget install Google.GoogleDrive`, sign in, and wait for the folder G:\My Drive\dev. Some computers give it another
#    letter, or the name "Мой диск": then change the line.
uv run --no-project python "G:/My Drive/dev/private_sync.py" restore .

# 4. Dependencies, then the app.
uv sync
uv run grooveborn
```

**Does everything work?**

- The window opens with the song *Grooveborn Demo*, and Space plays it.
- `uv run pytest`: every test passes, in 1 to 3 minutes.
- Owner only: step 3 ended with `[OK]`, and an agent's session starts with the "Grooveborn session check". A line with `ACTION` in it
  says what is missing.

**Only for some work** (open a new PowerShell after each `winget install`):

- *Separate into Tracks*: `uv run python packaging/stem_model.py`, once (downloads 1.8 GB, keeps 455 MB).
- Commits: `git config --global user.name "<name>"`, and `git config --global user.email "<address>"` with the `noreply` address from
  GitHub → Settings → Emails. Every commit here is public, and so is the address in it.
- Pushing: `winget install GitHub.cli`, then `gh auth login`.
- The website: `winget install OpenJS.NodeJS.LTS`, then `npm.cmd ci --ignore-scripts --prefix web` (a clean Windows blocks plain `npm`
  in PowerShell). To publish it, the owner signs in once: `node web/node_modules/wrangler/bin/wrangler.js login`.
- A Store package by hand: `winget install Microsoft.WindowsSDK.10.0.28000`, then
  [Builds and the Microsoft Store](#builds-and-the-microsoft-store).

**Linux and macOS:** uv from [its installer](https://docs.astral.sh/uv/getting-started/installation/), then:

```bash
git clone https://github.com/cholakhyanerik/grooveborn
cd grooveborn
uv sync
uv run grooveborn
```

- Ubuntu first: `sudo apt install git libportaudio2 libegl1 libgl1 libxkbcommon0 libxcb-cursor0`.
- MIDI keyboards work out of the box on Windows. Elsewhere `uv sync --extra midi` builds their driver, which needs a compiler: on
  Ubuntu `sudo apt install build-essential pkg-config libasound2-dev`, on macOS `xcode-select --install`.

## Using Grooveborn

* **Space** play/pause · **Enter** stop (twice: back to start) · **R** record · **L** loop · **P** punch in/out · **M** metronome
* **Recording:** turn on ● on a track (or just select it), then press **R**. The arrow at the metronome button sets a count-in.
* **One bad place in a take:** drag over it on the ruler, press **P**, start a little earlier and press **R**. Only that region is
  recorded again; one Undo brings the old take back.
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
* **Separating a song:** right-click an audio clip → *Separate into Tracks…*. The parts come below it, the clip is muted. From
  source it needs the network's file once ([Clean computer](#clean-computer)).
* **Warping:** right-click an audio clip → *Warp*. New clips remember the tempo at the place they were dropped.

## Project layout

```
src/grooveborn/
  core/      model, document (snapshot undo), project files and what they may hold, MIDI, DAWproject, presets
  audio/     engine (real-time + offline render), recording, instruments, effects, DSP, samples, MIDI input,
             warp (time-stretch / repitch), plugins/ (CLAP + VST3 hosts written with ctypes, scanner),
             stems/ (separates songs into tracks: a neural network in NumPy, in a process of its own)
  ui/        main window, arrangement, piano roll, step sequencer, mixer, devices, browser,
             recording, dialogs
  i18n.py, i18n_strings.py   translations (hy / ru / en)
packaging/   PyInstaller spec, MSIX manifest + build script, icons
store/       Microsoft Store listing texts and screenshots, and the script that sends them with a version
web/         privacy-policy website (Cloudflare Workers static assets)
tests/       pytest suite (core, engine, block time, plug-in mocks, i18n, UI, packaging, website, AI tooling)
.claude/     rules, skills, subagents and hooks for the AI agents that work on the code
.agents/     shows Gemini (Google Antigravity) the way to them
```

### How it works

* **Document**: the project as plain dataclasses; every edit is one undo step with a change scope.
* **Engine**: compiles the project into an immutable, sample-accurate snapshot; the audio callback reads only
  that (no locks). Offline export runs the same code in a worker.
* **Tempo map**: beats ↔ seconds with exact maths for tempo ramps.
* **Plug-ins**: VST3 and CLAP hosts written with `ctypes` (no compiled extension); scanning runs in a child
  process, so a crashing plug-in can't take the app down.

## Builds and the Microsoft Store

* The tag of a version (`vX.Y.Z`) builds its package on GitHub and submits it to the Microsoft Store, if "What's new" in
  [store/listing.md](store/listing.md) speaks of that version (`.github/workflows/store.yml`).
* By hand, the package is an MSIX built on Windows (Windows SDK) with
  `powershell -ExecutionPolicy Bypass -File packaging\windows\build_msix.ps1` (`-Register` installs it locally).
* The Store identity comes from `packaging/windows/store.env` (git-ignored; template `store.env.example`).
* Listing texts (en/ru/hy) and screenshots are in [store/](store/).
* Privacy policy: https://grooveborn.cholakhyanerik.workers.dev/privacy/ (also in Armenian and Russian);
  source in [web/](web/), deployed with Wrangler (`.claude/rules/web.md`).
* macOS (`Grooveborn.app`) and Linux use the same PyInstaller spec:
  `uv run pyinstaller packaging/grooveborn.spec --noconfirm --clean`.

## Roadmap

The road to 1.0 is the board of epics in [TASKS.md](TASKS.md): pitch bend / mod wheel / sustain / MIDI learn, plug-in
delay compensation, quicker big projects and macOS/Linux downloads.
Changes per version: [CHANGELOG.md](CHANGELOG.md).

## Development

* Rules for contributors and AI agents: [CLAUDE.md](CLAUDE.md), the same text in [GEMINI.md](GEMINI.md) and
  [AGENTS.md](AGENTS.md); details in `.claude/rules/`.
* Claude Code and Gemini share one setup: edit in `.claude/`, the hooks do the rest. If you use both, Gemini also gets the
  index of your own Claude Code notes about this project.
* Decisions are logged in [DECISIONS.md](DECISIONS.md).
* Security reports: [SECURITY.md](SECURITY.md).

## Support

Grooveborn is free. If it helps you, please consider sponsoring development:
https://github.com/sponsors/cholakhyanerik

## License

Copyright © 2026 Erik Cholakhyan. All rights reserved — see [LICENSE](LICENSE) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
