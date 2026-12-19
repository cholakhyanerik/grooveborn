# Grooveborn — rules for coding agents

Grooveborn is a cross-platform DAW (digital audio workstation). Owner: Erik Cholakhyan.
Read this file fully before changing anything.

## Non-negotiable stack
- Python **3.15** (pinned 3.15.3 in `.python-version`), **PySide6** (`pyside6-essentials`), **uv** (Astral).
- Use only uv commands: `uv sync`, `uv run …`, `uv add …`, `uv add --dev …`, `uv remove …`, `uv lock`.
  Never use pip, poetry, conda or requirements.txt.
- Runtime deps: numpy, scipy, sounddevice, soundfile. Ask before adding anything else and prefer
  packages that ship wheels for Python 3.15 on Windows, macOS and Linux.

## Rule 1: speed
The app must be optimised and feel instant.
- Audio callback (`Engine.process`) must never do per-sample Python loops, file I/O, allocations of
  large buffers, locks, or touch `Project` objects. Vectorise with numpy/scipy; read the compiled
  `Snapshot` only. New DSP goes in `audio/` and must process whole blocks.
- UI painting draws only what is visible (check `event.rect()`/viewport bounds); cache expensive
  things (waveform peaks are precomputed in `SampleStore`).
- Knob drags call `ctx.live_update("params")` (cheap `sync_params`), not a full rebuild.
- Heavy optional modules use Python 3.15 `lazy import` and must also be listed in
  `packaging/grooveborn.spec` `hiddenimports`.
- Measure: `tests/test_engine.py` and the block-time numbers must not get worse.

## Rule 2: three languages
Every user-visible string goes through `tr("key")` and the key must exist in **en, ru and hy**
in `src/grooveborn/i18n_strings.py` with the same `{placeholders}`. `tests/test_i18n.py` enforces it.
Armenian uses Armenian punctuation (։ ․ ՝).

## Architecture
- `core/` is pure Python (no Qt, no audio). `Document` = project + snapshot undo + change scopes:
  wrap every edit in `with doc.edit(label, *scopes):` or `doc.begin()` … `doc.commit(scope)`.
  Scopes: `structure`, `content`, `params`, `transport`, `all`.
- `audio/engine.py`: `rebuild()` (timeline/devices changed) and `sync_params()` (values changed)
  prepare new objects in the UI thread and swap references; the callback reads them lock-free.
- `ui/context.py` `Context` connects document → engine → views (signal `changed(scopes)`).
- Device parameters are described once in `core/devices.py` (`ParamSpec`); UI knobs, automation and
  the engine all use those ids. Adding an effect = spec in `devices.py` + class in `audio/effects.py`
  (+ translations).
- Timing: always convert beats ↔ samples/seconds through the tempo map (`Project.tempo_map()`,
  `Snapshot.sample()/beat()`, `Engine.beat_to_sample()/sample_to_beat()`), never with a fixed `60/bpm`.
  Audio clips: `AudioClip.warp` (`off`/`stretch`/`repitch`) decides how `Project.clip_end()` and
  `Project.audio_seconds_between()` map beats to source seconds.
- Plug-ins (`audio/plugins/`): instances are created/destroyed only on the UI thread (`Engine.rebuild`,
  `OfflineRenderer` is built on the UI thread too); `process()` only on the audio/render thread.
  Plug-in devices are `Device(kind="plugin")` with `data` (format, path, uid, name, role, state=base64,
  pinfo=JSON parameter list) and `params` keyed by `str(param_id)`. Call `engine.collect_plugin_states()`
  before saving or copying a project. Test hosts with the ctypes mocks in `tests/mock_plugins.py`.
- Project files: `.grooveborn` = zip with `project.json` + `samples/`. Keep old files loadable
  (bump `version` in `Project.to_dict()` and migrate in `from_dict`).

## Workflow
- Run `uv run pytest` before finishing any change; add tests for new behaviour.
- UI tests run headless (`QT_QPA_PLATFORM=offscreen`).
- Keep functions small and typed; no dead code; no `print` in app code.
- The first store is the **Microsoft Store** (MSIX via `packaging/windows/build_msix.ps1`);
  keep macOS/Linux working too. Do not add telemetry or network calls.
- Bump `__version__` in `src/grooveborn/__init__.py` for each release.
