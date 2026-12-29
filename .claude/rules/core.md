---
paths:
  - "src/grooveborn/core/**"
  - "tests/test_core.py"
  - "tests/test_validate.py"
trigger: model_decision
description: "Read before you open or change src/grooveborn/core/**, tests/test_core.py, tests/test_validate.py: Core model, document and files (rules 3, 4, 9)"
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
- The label of an edit is an i18n key (`"undo.add_track"`): the core has no `tr()`, the Edit menu and the status bar
  translate it. `test_i18n.py` finds a label that isn't a key.
- The history's states share every track and pattern an edit didn't change (`_share()`): never change a dict that came
  from it. Undo holds at most `MAX_UNDO` steps and `MAX_HISTORY_NOTES` notes; the redo list is never cut, its front is
  the newest work.
- `Document.reset()` (new, open, import) is atomic: if a listener fails (the engine runs out of memory), the open
  project, its path and its undo history come back and the error goes to the caller. It ends an edit still going on
  (a held mouse button). `Document.serial` tells projects apart; ids don't: two versions of a song share them.
- Copying a track or device gives it new ids: automation targets (`dev:<id>:<parameter>`) must follow.

- `Document.clear_range()` cuts a hole into a track (a punched take): muted clips stay, linked patterns too.

## Time
- `core/tempo.py` is the only place that converts beats ↔ seconds (exact maths for linear ramps).
  Use `Project.tempo_map()`; never a fixed `60 / bpm`.
- `AudioClip.warp` (`off` / `stretch` / `repitch`): `Project.clip_end()` and
  `Project.audio_seconds_between()` map beats to source seconds.
- `Project.tempo_map()` hashes every tempo point: call it once, not in a loop.
- `timeline.loops()` says which repeats of a pattern a clip plays; `clip_notes(clip, pattern, window)` expands only
  those that sound in the window (views), and never more than `MAX_NOTES`: a note clicked into the pattern of an
  endlessly looped clip must not take all the memory. A pattern under `SHORTEST_LOOP` isn't looped. Clips may start
  before beat 0 (imports): those notes are never played, and MIDI files can't hold them.
- Many clips: `Project.clip_ends(clips)`, not `clip_end()` for each (20 µs under tempo automation).

## Project files (`.grooveborn`) — never break old files (rule 4)
- A zip with `project.json` and `samples/<id>.<ext>`, written atomically (temp file + `os.replace`).
- Format change: bump `model.FORMAT_VERSION` and migrate in `from_dict()`; add a test that loads a project saved in
  the old format. Unknown keys are ignored, missing keys get defaults. A file with a higher version than ours is
  refused ("a newer version saved it"), so bump it only for what an older app can't open.
- A new key, clip or device kind, or parameter also goes into `validate.py` and into `full_project()` of
  `tests/test_validate.py`, which fuzzes every place in it.
- Never rename a device id, parameter id or JSON key without a migration.

## Untrusted input (rule 9)
Project, MIDI and DAWproject files come from anywhere. Treat them as hostile:
- `validate.read_project()` is the only way from a file's data to a `Project`: parsed project.json, or `to_dict()` of
  what the DAWproject importer built. `Project.from_dict()` alone is for our own dicts (undo, copies).
  - Refused with `InvalidProject(where, why)`: wrong types, missing keys, unknown kinds, NaN, ids that aren't
    `[A-Za-z0-9_-]{1,64}`, positions beyond `MAX_BEATS`, and counts (`MAX_TRACKS`, `MAX_CLIPS`, `MAX_NOTES` as played…).
    Count what a thing costs, not only what it holds: tracks × buses are send knobs (`MAX_SENDS`), a delay is 9 MB
    (`MAX_DELAYS`), an empty pattern is one note away from being played, a clip without length is painted.
  - Brought into range: numbers that only left their control's range (volume, pan, knobs, velocity, tempo,
    signature). Older versions saved such values from imported files.
  - **Never refuse what Grooveborn itself can save**: the user's work would be locked in its file. A plug-in may
    report NaN, so its own values are dropped, not refused. Notes above 127 (recorded up to 0.1.5) are folded by 8 on
    drum tracks and by 12 elsewhere, not cut: every drum pad keeps its sound.
  - A limit a user can reach is also asked where projects grow: `check_opens_again()` runs inside an import's edit (which
    is then taken back) and before every save: a project over a limit goes to a new file beside the last one that
    opens and stays unsaved, and autosave leaves the last good one alone.
  - Values reach the audio thread and `paintEvent` unchecked after this: an exception there silences the engine or
    ends the process.
- `project_io.file_content(where)` wraps the reading of a file: any error the content causes (zipfile, zlib, json, XML,
  conversions) becomes `InvalidProject`; `OSError`, `MemoryError` and `ArchiveTooLarge` pass. `where` is built from our
  own key names, never from the file's text: `main_window.open_error_text()` shows it.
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
  imported. The document is checked before anything is unpacked; a load that fails later removes what it unpacked
  (`remove_unpacked()`). The DAWproject plan counts only `<Audio><File>` paths, never video.
- No `eval`, `pickle` or `exec` on file contents.
- MIDI parsing (`midifile.py`): bounds-check every length before slicing. A variable-length number has at most 4
  bytes, a signature or tempo that can't be true is ignored (some programs write 6/8 as `(6, 8)`), and notes stay
  within `MAX_BEATS`, `MAX_STORED_NOTES` and `MAX_TRACKS`.
- Names pass `model.one_line()` on their way in (project files, MIDI) and out (DAWproject): a control character or half of
  a surrogate pair breaks labels, UTF-8 or XML. They have at most `MAX_NAME` (256) characters.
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
