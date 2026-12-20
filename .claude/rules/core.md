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
- Archives (`.grooveborn`, `.dawproject`) go through `project_io`'s guard, never `z.read()` or
  `z.open()` directly: `read_document()` for project.json / project.xml, then `plan_unpack()` for the members to
  unpack, then `unpack_member()`. Only stored and deflated members (`METHODS`): bzip2/lzma/zstd pack a bomb 1000x
  smaller and no writer we read uses them. Every ratio is measured against the archive's real size
  (`os.fstat`), never a member's declared packed size, which a crafted central directory can fake.
  - Song data: project.json at most `MAX_DOCUMENT` 1 GB, project.xml at most `dawproject.MAX_XML` 256 MB; above
    `DOCUMENT_FLOOR` 4 MB at most `MAX_RATIO` times the archive (Grooveborn's own JSON packs up to 35:1); read
    with `read(file_size)` so nothing inflates past the declared size. Memory is bounded by structure, which
    padding can't move: project.json at most `MAX_VALUES` 20 M values (`check_json_size()`), project.xml no DTD
    and at most `MAX_ELEMENTS` 2 M elements (`dawproject._check_xml()`).
  - Members: at most `MAX_MEMBERS` 10,000; total at most `MAX_TOTAL` 64 GB, deflated members at most
    `MAX_DEFLATED` 8 GB (padding buys ratio, never this; Grooveborn stores its audio as is), and above
    `RATIO_FLOOR` 64 MB at most `MAX_RATIO` 200x the archive; free space on the cache's drive for the audio
    plus as much again, up to `DISK_RESERVE` 1 GB (nothing for a project without audio). No per-file cap.
- A refusal is `ArchiveTooLarge(reason, size, limit, drive)`; `main_window.open_error_text()` gives each reason
  its own translated message. zipfile cuts every member at its declared size, so the planned sizes hold.
- Each member is unpacked once, however many samples or clips use it, under `project_io.unpacked_name()`:
  our own stem plus the member's suffix in lower case only if it is an audio one, never the archive's name
  (`..`, `CON.wav`). Any member a sample names is unpacked: versions up to 0.1.1 saved whatever file the user
  imported. A failed load (also a broken project.json after unpacking) removes what it unpacked
  (`remove_unpacked()`). The DAWproject plan counts only `<Audio><File>` paths, never video.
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
- Tests for the guard patch the limits down (`monkeypatch.setattr(project_io, "MAX_TOTAL", 1000)`) instead of
  writing gigabytes; one test builds a real 80 MB bomb against the real limits.

## Exports
- MIDI (`midifile.py`) and DAWproject (`dawproject.py`, XML via `xml.etree`) must round-trip with the
  tests in `test_core.py`; tempo changes are exported too.
