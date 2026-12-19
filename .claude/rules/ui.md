---
paths:
  - "src/grooveborn/ui/**"
  - "src/grooveborn/app.py"
  - "tests/test_ui.py"
---

# User interface (rules 3, 14, 15)

## Speed
- `paintEvent` draws only what is visible: clip to `event.rect()` / the viewport, and loop only over
  items in that range.
- Cache expensive drawing: waveform peaks come precomputed from `SampleStore`; cache `QPainterPath`s
  and pixmaps that don't change while scrolling.
- Knob drags call `ctx.live_update("params")` (cheap `sync_params`), never a full rebuild; commit the
  undo step on release.
- Nothing slow on the UI thread: file loading, exports and plug-in scans go to workers or child processes.

## Data flow
- `ui/context.py` `Context` connects Document → Engine → views through the `changed(scopes)` signal.
  Views refresh only for the scopes they show.
- Every edit goes through `Document` (`core.md`); widgets never mutate the project directly.

## Design (rule 15)
- Colours, fonts and the stylesheet live in `ui/theme.py` (`BG…BG4`, `LINE`, `TEXT`, `TEXT_DIM`,
  `ACCENT`, `ACCENT2`, `REC`, `GREEN`, `SOLO`, `MUTE`). Use these tokens; never hard-code a colour.
- Dark theme, compact 9.5 pt UI, rounded 4–5 px controls, orange accent for the active state.
- New controls look and behave like their neighbours (same widget class from `ui/widgets.py`).
- UX: every action reachable by mouse and keyboard, a shortcut for frequent actions (listed in F1),
  a tooltip for icon-only buttons, undo for every edit, no modal dialog where an inline control works.
- Check a visual change with the `run-app` skill (screenshot) in all three languages: Armenian and
  Russian strings are longer than English ones.

## Text
- Every visible string goes through `tr("key")` (`i18n.md`). Layouts must not cut long translations.
- Text from files (track, pattern, sample, plug-in and parameter names, and errors that quote them) is shown
  only through `widgets.plain_label()`, `plain_tip()` or `show_message()`, never a bare `QLabel`, `setToolTip`
  or a static `QMessageBox` helper: Qt renders HTML-looking text, and `<img src="//host/…">` would load from
  another computer (rule 9). `test_names_from_a_file_are_never_read_as_html` checks the whole window.
- Colours from files go into stylesheets only as `QColor(c).name()`, after `core.model.safe_color()`.

## Tests
- `tests/test_ui.py` runs headless (`QT_QPA_PLATFORM=offscreen`) with its own `QSettings` path; add a
  smoke test for every new window, dialog or panel.
