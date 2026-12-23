---
name: add-device
description: Recipe for adding a built-in effect or instrument to Grooveborn, or a parameter to an existing one - spec in core/devices.py, DSP class in audio/, translations in three languages, tests. Use whenever a task adds or changes a device.
---

# Add a device (effect, instrument) or a parameter

Read `.claude/rules/audio.md` and `core.md` first.

## 1. Spec (`src/grooveborn/core/devices.py`)
- Add a `DeviceSpec(kind, "dev.<kind>", "effect" | "instrument", (ParamSpec(...), ...))` to `SPECS`.
- `ParamSpec(id, "p.<id>", lo, hi, default, unit, scale)`: `scale` is `lin`, `log`, `int` or `choice`
  (with `choices` = i18n keys). Reuse existing `p.*` labels where the meaning is the same.
- Ids are forever: they are saved in projects and automation. Never rename or remove one; a new
  parameter needs a default that reproduces the old sound, so old projects sound the same (rule 4).

## 2. DSP (`src/grooveborn/audio/effects.py` or `instruments.py`)
- Subclass `Effect` with `kind = "<kind>"`; allocate state in `reset()`, process a whole block in
  `process(x)` (`x`: float array, frames × 2) and return a block of the same shape.
- `reset()` also runs between two renders: it clears the sound of the last one, never the coefficients.
- Read parameters from `self.p`; recompute coefficients only when `self.dirty` is set, then clear it.
  Tempo-synced devices use `self.bpm` (`set_tempo`).
- No per-sample Python loops; vectorise or use `scipy.signal.lfilter` with carried `zi` state.
- Register the class in `EFFECT_CLASSES` (or the instrument table).

## 3. Text (rule 14)
- Add `dev.<kind>`, each new `p.<id>` and choice key to `en`, `ru` and `hy` in
  `src/grooveborn/i18n_strings.py` (use the `translator` subagent).

## 4. Tests
- `test_all_effects_stable` and `test_renders_of_one_engine_dont_hear_each_other` cover every class in
  `EFFECT_CLASSES` automatically; add a test of what the device does (for example the filter really
  attenuates above the cutoff, the delay time matches).
- Speed: the demo doesn't play the new device. Time a project with it (`audio.md`, "Speed checks").
- Instruments: a rendered note starts on the exact sample (`test_note_timing_is_sample_accurate` style).
- `uv run pytest`.

## 5. UI and docs
- The device panel builds knobs from the spec; check it with `run-app` (tab 3, hy/ru/en).
- README features table, CHANGELOG (`Added`), then `finish-task`.
