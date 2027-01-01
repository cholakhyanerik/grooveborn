---
paths:
  - "tests/**"
trigger: model_decision
description: "Read before you open or change tests/**: Tests (rule 4)"
---

# Tests (rule 4)

- Run everything with `uv run pytest` (1 minute on Linux, 2 to 3 on Windows). Must be green before every commit; the
  Stop hook runs it when code changed.
- Offline and deterministic: no network, no audio device, no real plug-ins (use `tests/mock_plugins.py`),
  fixed random seeds.
- UI tests run headless: `tests/conftest.py` sets `QT_QPA_PLATFORM=offscreen`, and on Windows and macOS points
  `QT_QPA_FONTDIR` at the system fonts: without fonts, text widths (and every layout check) are wrong. Each UI test file
  has its own `QSettings` path, so the user's settings are never touched.
- Ubuntu's font is wider than Segoe UI, so a name that fits here ends in "…" there: use short names in tests, or ask only
  for the beginning. To try it on Windows, point `QT_QPA_FONTDIR` at a folder with only `verdana*.ttf`: just as wide.
- A panel that can live without the window gets its own file and fixture (`test_mixer.py`): it is quicker, and its edits
  don't pile up in the shared `window`.
- Widgets that are updated instead of built anew: after random edits compare them with new ones, and with the project
  itself, or a defect that both have goes unnoticed (`test_kept_strips_show_what_new_ones_would`).
- Never patch a method that Qt calls (`paintEvent`, `eventFilter`…) on a widget that outlives the test: PySide keeps a
  pointer to the function it called last, and after the patch that is freed memory. Watch events with an event filter of
  the test's own, calls with `sys.setprofile()`.
- Which widget is where in a layout: `layout.indexOf(widget)`, never `layout.itemAt(i)`. That makes a Python object for the
  item, Qt deletes the item by itself when the widget moves (`insertWidget()`), and another object at the same address
  then crashes the process, on Linux once in 20 runs. The `mixer` fixture checks it (`layout_items()`).
- A crash (segmentation fault) only in CI: repeat the test many times in a Linux container, before and after the fix.
- Mouse events that a dialog must block go through the window (`QTest.mousePress(w.windowHandle(), …)`): sent to a
  widget, they always arrive.
- The `window` fixture replaces `MainWindow.start_audio` (no sound card) and `main_window.app_dir`
  (a temp folder, not `%APPDATA%`); a test that builds its own `MainWindow` must do the same.
- `processEvents()` doesn't run `deleteLater()`: a widget removed from a panel stays alive and is found by
  `findChildren()`, hidden, until a real event loop runs. Look for visible ones, or call
  `QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)`; benchmarks, too, or they miss that part.
- Waiting for a worker thread: `processEvents()` and `time.sleep()` in turn (`test_separation.py`), never `QTest.qWait()`:
  it keeps the interpreter lock while it waits, so the thread hardly runs.
- Separating songs: `tests/stem_network.py` makes a tiny network with made-up numbers. No test needs the real model.
- GitHub's Ubuntu has no sound: loading `sounddevice` fails there. Replace a `lazy import` of a module with
  `monkeypatch.setitem(vars(module), "sd", fake)`, never `setattr`, which loads the real one to remember it.
- Recording: `tests/sound_card.py` plays and records without hardware; the `studio` fixture (`test_ui.py`) has a window with it.
- The files don't depend on each other: started side by side, each group with its own `--basetemp` and `-p no:cacheprovider`,
  `OPENBLAS_NUM_THREADS=2` and `test_block_time.py` alone afterwards, all of them take 40 to 50 s in eight processes.
- Engine tests render offline (`Engine(..., realtime=False)`) and check sample-accurate timing, loops,
  mute/solo and that every effect stays finite.
- Speed: a limit in milliseconds misses a slow loop on a fast computer and fails on a busy one. Limit the ratio to a
  fixed piece of work timed next to the code instead, the fastest of several passes (`test_block_time.py`).
- Every bug fix gets a test that fails without the fix. Every new feature gets a test of its behaviour.
- Old project files: when the format changes, add a fixture saved in the old format and test that it
  still loads (rule 4).
- Hostile files: `test_validate.py` puts every hostile value in every place of `full_project()`; what opens must play,
  save and open again. Add new keys and kinds to `full_project()`, not a test per value.
- Repo rules are tests too: `test_i18n.py` (three languages), `test_packaging.py` (versions),
  `test_claude_md.py` (size of the instruction files, rules files), `test_claude_hooks.py` (the hooks),
  `test_shared_setup.py` (Claude and Gemini share one setup: the sync, Antigravity's files and hooks),
  `test_tasks.py` (TASKS.md is a board of whole epics), `test_web.py` (the website, and that the privacy policy matches the code: links, settings, no networking),
  `test_snap.py` (the screenshot tool leaves nothing behind).
