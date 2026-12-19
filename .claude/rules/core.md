---
paths:
  - "src/grooveborn/core/**"
  - "tests/test_core.py"
---

# Core model, document and files (rules 3, 4, 9)

## Purity
- `core/` is pure Python: no Qt, no audio, no I/O except in `project_io.py`, `midifile.py`,
  `dawproject.py` and `presets.py`.

## Editing the project
- `Document` = project + snapshot undo + change scopes. Wrap every edit:
  `with doc.edit(label, *scopes):` or `doc.begin()` … `doc.commit(scope)`.
- Scopes: `structure` (tracks/devices), `content` (clips/notes), `params` (values), `transport`, `all`.
  Pick the narrowest scope: it decides whether the engine rebuilds or only syncs.
- A no-op edit must not create an undo step (`test_noop_edit_not_recorded`).

## Time
- `core/tempo.py` is the only place that converts beats ↔ seconds (exact maths for linear ramps).
  Use `Project.tempo_map()`; never a fixed `60 / bpm`.
- `AudioClip.warp` (`off` / `stretch` / `repitch`): `Project.clip_end()` and
  `Project.audio_seconds_between()` map beats to source seconds.

## Project files (`.grooveborn`) — never break old files (rule 4)
- A zip with `project.json` and `samples/<id>.<ext>`, written atomically (temp file + `os.replace`).
- Format change: bump `version` in `Project.to_dict()` and migrate in `from_dict()`; add a test that
  loads a project saved in the old format. Unknown keys are ignored, missing keys get defaults.
- Never rename a device id, parameter id or JSON key without a migration.

## Untrusted input (rule 9)
Project, MIDI and DAWproject files come from anywhere. Treat them as hostile:
- Zip members: extract by basename only into the project's cache folder (`load_project` does this);
  never join a member name to a path as-is.
- Validate types and ranges from JSON before use; a bad file must raise a clear error, never crash
  the app or run code. No `eval`, `pickle` or `exec` on file contents.
- MIDI parsing (`midifile.py`): bounds-check every length before slicing.
- A `.grooveborn` file keeps its audio inside (`samples/…`, every version wrote it so): any other sample
  path in one is a crafted file's and becomes "missing" (`""`). A DAWproject's outside file must pass
  `project_io.local_audio_path()`: a local absolute path to an audio file, checked as text before any
  file-system call (even `is_file()` on a UNC path connects to that host).
- Saving (`save_project`, `export_dawproject`) embeds only files with an `AUDIO_EXTENSIONS` suffix; an
  unreadable one is reported missing, never a failed save.
- Names and colours: `Project.from_dict` passes the name through `safe_file_stem()` (default save/export paths
  are built from it) and track colours through `safe_color()` (`#rrggbb` only; they reach Qt stylesheets).
- Unpacked audio goes into a new folder per load (`MainWindow._temp_dir`), removed on a normal close;
  `sweep_cache()` removes folders untouched for two days (a running window touches its own every 2 minutes).
- Limits for very large or compressed-bomb files: see TASKS.md.

## Exports
- MIDI (`midifile.py`) and DAWproject (`dawproject.py`, XML via `xml.etree`) must round-trip with the
  tests in `test_core.py`; tempo changes are exported too.
