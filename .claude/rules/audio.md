---
paths:
  - "src/grooveborn/audio/**"
  - "tests/test_engine.py"
  - "tests/test_recording.py"
  - "tests/sound_card.py"
  - "tests/test_block_time.py"
  - "tests/test_stems.py"
  - "tests/test_plugins.py"
  - "tests/mock_plugins.py"
trigger: model_decision
description: "Read before you open or change src/grooveborn/audio/**, tests/test_engine.py, tests/test_recording.py, tests/sound_card.py, tests/test_block_time.py, tests/test_stems.py, tests/test_plugins.py, tests/mock_plugins.py: Audio engine, DSP and plug-ins (rules 3, 4, 9)"
---

# Audio engine, DSP and plug-ins (rules 3, 4, 9)

## The audio callback (`Engine.process`) is real-time
- Never in the callback: per-sample Python loops, file I/O, large allocations, locks, logging, or any
  access to `Project` objects. It reads only the compiled `Snapshot` and the current device objects.
- Vectorise with numpy/scipy; every DSP function processes a whole block (`np.ndarray` of frames).
- New DSP code goes in `audio/` (`dsp.py` helpers, `effects.py`, `instruments.py`).
- Keep state in preallocated arrays sized for the maximum block; reuse buffers (`out=` arguments).
- Nor may anything be imported there: scipy.signal took a second. `Engine.open_stream()` loads what is `lazy` first
  (`dsp.load()`); `test_the_audio_callback_imports_nothing` watches the synth and all effects.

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
- A beat is rounded to a sample, at most tempos often up, so the beat of a sample may lie just behind the one that was meant.
  Whoever cuts or begins something at a sample asks for the beat that was meant (`Recorder._beat()`). Test at 125, 140 and 174 BPM:
  at 120 nothing is rounded.
- Playing from behind the loop region goes on: only what reaches the loop's end from inside goes back.
- The metronome clicks each beat of the signature (`4 / denominator` beats). A beat's sample may be rounded up, so
  `Snapshot.beat()` of it lies just behind it: look for the first click from the beat before (`_metronome()`).

## Recording (`audio/recording.py`, `Engine.start_recording()` … `stop_recording()`)
- The count-in is no part of the song: `play(count_in_bars)` sets a `CountIn`, and `process()` renders clicks and live notes
  while the position waits. The block in which it ends is rendered in two parts, so the music starts on its own sample.
- A `Take` is made of passes: as long as the transport runs on in one tempo, one. A jump of the playhead (a click on the ruler is
  enough) begins a new run of them, and each run becomes a `Piece`. Another tempo (`retime()`) only begins a new pass: the notes of
  the run stay together, its audio becomes a `Sound` for each tempo. All of them play one audio file. Never compute a position
  from "where the take began plus the time since".
- Where a sound lies: `Take.moves()` and `capture()` note when their blocks came. A callback may be late, never early, so the
  earliest of 2 s tells the time, for the output and the input (`_origin()`); one callback alone may be milliseconds off. They are
  looked up where the sound begins, not where the pass does: a stream may lose samples in a long lead-in. Both sound cards'
  latency is added at the end (`_round_trip()`).
- Raw notes and frames are kept, and cut to the punch region only in `finish()`: the region may still be moved.
- Keys come from the UI thread and the MIDI input's: `Take._keys` is a lock for them, which no audio callback takes.
- `RecordingResult.audio` has up to `HANDLE` (2 s) more on both sides: an attack before the first beat can be pulled out of the
  clip's edge. Notes up to `EARLY` (0.12 s) before the start are moved onto it.
- Punch: the loop region is `Take.punch` and doesn't loop meanwhile. The tracks of the take are silent inside it (`outside()`
  for audio; notes that begin there aren't played, but every note's end is). `take_over` says when the input has caught all of
  it; then the window ends the take and the song plays on.
- Tests: `tests/sound_card.py` is a card whose input hears its output, with a clock of its own. A click that goes round has to
  come back on its sample.

## Solo, buses and exports
- Solo on a bus: the tracks that feed it are heard only through it (`TrackRuntime.direct`), and a soloed track with all
  of its buses. A stem is a soloed track, so it has its reverb and delay in it, and buses get no stem of their own.
- The music of an export ends at its last beat (`Engine.finish()`): held notes are released, clips end, and instruments
  see a stopped transport. Effects and automation go on, because they shape the tail: a volume shaper, a fade.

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
- One engine renders all stems: `Engine.reset_dsp()` must leave nothing of the render before. An effect's
  `reset()` clears its state and nothing else, because `dirty` isn't set any more: an EQ that lost its filters there
  ended the export (`test_renders_of_one_engine_dont_hear_each_other`).

## Plug-ins (`audio/plugins/`)
- VST3 and CLAP hosts are pure `ctypes`; no compiled extension.
- Instances are created/destroyed only on the UI thread (`Engine.rebuild`; `OfflineRenderer` is also
  built on the UI thread). `process()` runs only on the audio or render thread.
- Device: `Device(kind="plugin")`, `data` = format, path, uid, name, role, `state` (base64),
  `pinfo` (JSON parameter list); `params` keyed by `str(param_id)`.
- Call `engine.collect_plugin_states()` before saving or copying a project.
- Between two renders a plug-in is reset the way its format has for it (CLAP `reset`, VST3 `setProcessing(false)`) and
  hears that the notes it holds are over; so `kill_all()` must not forget them.
- An instrument rests after `SILENT_BLOCKS` only while the transport stands still and its window is closed: some play by
  themselves. Every event lies inside its block (offset < frames), or a plug-in may ignore it.
- Threads: `set_param_ui()` is called only by `idle()` (UI thread), because `set_params()` also runs in an export's
  worker. What CLAP marks [audio-thread] goes inside `_audio_thread()`, whichever thread calls it.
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

## Separating songs (`audio/stems/`)
- The network (Stem Fission v1-Small) runs in numpy, in a process of its own: `grooveborn --separate-stems`, a request on
  stdin, answers as JSON lines. Never in the app's process: it would hold the interpreter lock that the audio callback needs.
- The process ends when its stdin closes (the app is gone). It reads the pipe with `os.read()`: Python can't end while a thread
  waits inside `sys.stdin`, and crashes.
- `layers.Workers` shares the work out, so BLAS must have one thread (`job.ONE_THREAD`, set before numpy is loaded).
- Speed is lost to the interpreter lock first: few numpy calls on big pieces (`BLOCK`), `sys.setswitchinterval(SWITCH)`. With
  pieces half as big and Python's usual interval, 5 of 8 threads worked and it took 1.7 times as long. A laptop's own speed
  changes by a third under load: compare runs of a minute, in turn.
- New results go into arrays that a thread keeps (`layers.work`): a name is good until it is asked for again, so a helper
  must not use the names of its callers.
- The model file (`models/`, git-ignored, 455 MB) comes from `packaging/stem_model.py`, which checks its sum. A change of
  `convert()`, `quantize()` or the layout needs a new `MODEL_SHA256`, and `tests/test_stems.py` compares with Meta's code.
- Parts are FLAC; WAV if they are louder than full scale or so silent that `SampleStore` would refuse the FLAC file.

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
- The time of a block must not grow. `uv run pytest tests/test_block_time.py` renders the demo's busiest bars and prints
  the mean in ms, its share of the block budget, the heaviest block (the fastest of its three passes, so a stall doesn't
  show), and the mean in yardsticks: a fixed piece of numpy/scipy work, timed between the blocks. Compare the means.
- Milliseconds compare only on the same quiet computer. Yardsticks hold within about 20 % on a busy one and in CI's
  logs, but a new numpy, scipy or Python can move them: then find the new usual value, and the limit with it.
- It fails from `MAX_YARDSTICKS` on: a slow loop over the samples in one effect is enough (7.6 and more in those tried),
  a cheap one is not, so compare the means. Raise the limit only for a feature that is worth it, with the numbers in the
  CHANGELOG. The budget says little about the engine: with a filter written as a Python loop the demo took a third of
  it.
- The demo plays drums, synths, chorus, reverb, delay and limiter. Everything else (other effects, the sampler, audio
  clips, automation, plug-ins) needs a project of its own and `block_times()` from that file. Before its `rebuild()`:
  `eng.warp.synchronous = True`, `eng.plugin_lookup` (without it plug-ins are bypassed), and the project's loop off.
- Profile a hot path before optimising it; record the before/after numbers in the CHANGELOG entry.

## Pitfalls
- `sounddevice` 0.5.6 itself sets `ndarray.shape`, which NumPy 2.5 deprecates: the warning in the
  test run comes from the library, not from Grooveborn. A newer `sounddevice` will remove it.
- ASIO is chosen in Options → Audio Settings and needs a restart (PortAudio host API). Builds for users don't have it:
  ask `asio_available()` (`packaging.md`).
