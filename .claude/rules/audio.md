---
paths:
  - "src/grooveborn/audio/**"
  - "tests/test_engine.py"
  - "tests/test_plugins.py"
  - "tests/mock_plugins.py"
---

# Audio engine, DSP and plug-ins (rules 3, 4, 9)

## The audio callback (`Engine.process`) is real-time
- Never in the callback: per-sample Python loops, file I/O, large allocations, locks, logging, or any
  access to `Project` objects. It reads only the compiled `Snapshot` and the current device objects.
- Vectorise with numpy/scipy; every DSP function processes a whole block (`np.ndarray` of frames).
- New DSP code goes in `audio/` (`dsp.py` helpers, `effects.py`, `instruments.py`).
- Keep state in preallocated arrays sized for the maximum block; reuse buffers (`out=` arguments).

## Rebuild vs sync
- `Engine.rebuild()`: the timeline or the device list changed. Builds a new `Snapshot` and new device
  objects on the UI thread, then swaps the references; the callback picks them up lock-free.
- `Engine.sync_params()`: only values changed (knob drags, automation edits). Cheap; never rebuild for it.
- UI code triggers them through `Context` scopes (`structure`/`content` → rebuild, `params` → sync).

## Timing
- Beats ↔ samples only through the tempo map: `Snapshot.sample()/beat()`,
  `Engine.beat_to_sample()/sample_to_beat()`. Never `60 / bpm`.
- Audio clips: `AudioClip.warp` (`off` / `stretch` / `repitch`) decides how source seconds map to beats
  (`Project.clip_end()`, `Project.audio_seconds_between()`); `warp.py` holds the stretch/repitch DSP.

## Devices
- Parameters are declared once as `ParamSpec` in `core/devices.py`; the engine, the knobs and automation
  use those ids. New effect or instrument: follow the `add-device` skill.
- Every effect must stay finite and bounded on silence, DC, full-scale noise and denormals
  (`test_all_effects_stable`).

## Plug-ins (`audio/plugins/`)
- VST3 and CLAP hosts are pure `ctypes`; no compiled extension.
- Instances are created/destroyed only on the UI thread (`Engine.rebuild`; `OfflineRenderer` is also
  built on the UI thread). `process()` runs only on the audio or render thread.
- Device: `Device(kind="plugin")`, `data` = format, path, uid, name, role, `state` (base64),
  `pinfo` (JSON parameter list); `params` keyed by `str(param_id)`.
- Call `engine.collect_plugin_states()` before saving or copying a project.
- Scanning runs `grooveborn --scan-plugin <format> <path>` in a child process: a crashing plug-in must
  never take the app down. Keep it so.
- Security: a plug-in is native code the user chose to load. `PluginDevice` loads only through
  `Engine.plugin_lookup` (the main window sets `PluginRegistry.find`; `OfflineRenderer`/`render_offline`
  take it as `plugin_lookup`): `find_scanned()` matches the project's format + uid against the user's scan
  and loads the *scanned* file. A path inside a project file is never loaded; without a lookup nothing
  loads, and the device shows `NOT_SCANNED` (translated by `plugins_ui.plugin_error_text`). Validate every
  pointer/length coming back through ctypes before reading memory.
- Tests use the ctypes mocks in `tests/mock_plugins.py`; never load a real plug-in in tests.

## Samples from files
- `SampleStore.load()` reads only source rates from `MIN_RATE` 1 kHz to `MAX_RATE` 768 kHz and charges a file its
  peak memory (`samples.decode_cost()`: decoded frames, the stereo copy, resample_poly's float64 and float32
  copies). A file may take `MAX_DECODE_RATIO` (1000) times its size; beyond that, all files of a store share
  `SHARED_ALLOWANCE` (256 MB) instead of a per-file floor, which 10,000 tiny files multiplied. Silent FLAC
  decodes 5000:1. A refused, damaged or unreadable file goes into `_failed` (`store.failed(path)`); its clips
  are silent and `MainWindow._report_unusable_samples()` names it after Open and Import. Everything that
  allocates is inside the `try`, so a MemoryError marks the file failed instead of escaping.
- soundfile reads no more frames than the header declares, so `info.frames` bounds the decode.
- `dsp.resample()` keeps up/down at about `MAX_RESAMPLE_TERM` 4096 (`resample_ratio()`): resample_poly's filter
  grows with them, and an odd rate (47,999 Hz) gets the nearest small ratio; every standard pair stays exact.

## Speed checks
- `uv run pytest tests/test_engine.py` must stay green; render time must not grow (block-time
  benchmark: see TASKS.md).
- Profile a hot path before optimising it; record the before/after numbers in the CHANGELOG entry.

## Pitfalls
- `sounddevice` 0.5.6 itself sets `ndarray.shape`, which NumPy 2.5 deprecates: the warning in the
  test run comes from the library, not from Grooveborn. A newer `sounddevice` will remove it.
- ASIO is chosen in Options → Audio Settings and needs a restart (PortAudio host API).
