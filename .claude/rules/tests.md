---
paths:
  - "tests/**"
---

# Tests (rule 4)

- Run everything with `uv run pytest` (about 20 s). Must be green before every commit; the Stop hook
  runs it when code changed.
- Offline and deterministic: no network, no audio device, no real plug-ins (use `tests/mock_plugins.py`),
  fixed random seeds.
- UI tests run headless: `tests/test_ui.py` sets `QT_QPA_PLATFORM=offscreen` and its own `QSettings`
  path, so the user's settings are never touched. On Windows and macOS it also points `QT_QPA_FONTDIR`
  at the system fonts: without fonts, text widths (and every layout check) are wrong.
- The `window` fixture replaces `MainWindow.start_audio` (no sound card) and `main_window.app_dir`
  (a temp folder, not `%APPDATA%`); a test that builds its own `MainWindow` must do the same.
- `processEvents()` doesn't run `deleteLater()`: a widget removed from a layout stays alive (and found by
  `findChildren`) until a real event loop runs, unless the code also hides and unparents it.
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
  `test_claude_md.py` (CLAUDE.md size and rules files), `test_claude_hooks.py` (the guard hook),
  `test_web.py` (the website, and that the privacy policy matches the code: links, settings, no networking),
  `test_snap.py` (the screenshot tool leaves nothing behind).
