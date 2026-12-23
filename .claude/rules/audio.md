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

## Another project
- `Engine.forget()` before `Document.reset()` (`MainWindow._switch_to()`): devices, saved plug-in states and renders of
  the old project go. The same file opened again has the same ids, and would keep what was never saved.
- A `rebuild()` that fails releases the plug-ins it had loaded and leaves the last snapshot playing.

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
- A loop shorter than `MIN_LOOP` samples isn't looped: every pass splits the block, and each piece renders alone.
- A clip's `source_offset` may be negative (imports): silence until the audio begins, never a negative index.

## Warped audio in memory
- A warped clip is rendered whole (8 bytes a frame) and kept while it plays, so nothing about its size may come from
  the project alone: `_compile()` renders only as far as the decoded audio reaches, whatever `duration` says.
- `WarpCache`: `begin()`, `get()` per clip, `end()` in every `rebuild()`. Renders of one audio file may take
  `MAX_WARP_RATIO` (20) times its length; what goes beyond shares `SHARED_SECONDS` (93 minutes; seconds, so that an export
  at 96 kHz has the same room), and all of them end at half of the computer's memory. `end()` drops what no clip plays,
  except the newest `SPARE_FRAMES` (undo, redo).
- No room, or a `MemoryError` (in the worker thread too): the clip is silent, its file is in `WarpCache.starved` and the
  window shows `Engine.unwarped`; the next rebuild tries again. `OfflineRenderer` raises `WarpMemoryError` instead: an
  export never leaves audio out quietly.
- A stretch is written piece by piece over the clip's placeholder (`render_stretch(out=…)`), so it needs no second copy;
  it stops when nothing plays the clip any more. `Engine.shutdown()` closes the cache.
- "Half of the memory" is what the clips of one snapshot take. For a moment after a tempo change the old and the new
  renders exist, and an export has its own store and cache.

## Levels and notes without end
- `TrackRuntime.level()` silences a block past `RUNAWAY` before it reaches a bus: a chain of gains ends in inf and NaN,
  and filters, echoes, meters and the sound card would keep the NaN. The next rebuild starts that track's effects afresh.
- A rebuild expands at most `MAX_NOTES` notes for all clips together (`_notes_left`).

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
- Values from the project reach a plug-in only through `PluginDevice._accepted()`: a parameter it has, in its range.
  A plug-in can report NaN: `_publish()` leaves such parameters out, `devices._parameter_rows()` reads the stored list
  (`pinfo`) for the knobs and the menus and skips damaged rows: anything but [whole id, text, numbers…].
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
- `SampleStore.keep_only(paths)` forgets the audio of the last project and gives its part of the allowance back, before
  the next one loads.
- soundfile reads no more frames than the header declares, so `info.frames` bounds the decode. A float file can hold NaN
  and infinity: `load()` takes them out, so frames in the store are always finite.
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
