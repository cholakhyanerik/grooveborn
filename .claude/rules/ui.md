---
paths:
  - "src/grooveborn/ui/**"
  - "src/grooveborn/app.py"
  - "tests/test_ui.py"
---

# User interface (rules 3, 14, 15)

## Speed
- `paintEvent` draws only what is visible: clip to `event.rect()` / the viewport, and loop only over
  items in that range. Imported songs have thousands of steps, points and clips: `ArrangementView._in_view()` for
  points, `clip_notes(…, window)` for looped notes, `StepGrid` from `event.rect()`, `_placed()` for clips (a cheap guess
  first, then their ends in one go; for painting and the mouse) and `_on_top()` for piles of them. Notes and clips are
  compared in beats before a rectangle is made.
- Look things up once per paint, not per item: `Project.tempo_map()` and `pattern_uses()` go through the whole project.
- Style only the widgets that change (`MixerPanel._highlight()`): a new stylesheet goes through all of their children.
- Cache expensive drawing: waveform peaks come precomputed from `SampleStore`; cache `QPainterPath`s
  and pixmaps that don't change while scrolling.
- Knob drags call `ctx.live_update("params")` (cheap `sync_params`), never a full rebuild; commit the
  undo step on release.
- Nothing slow on the UI thread: file loading, exports and plug-in scans go to workers or child processes.

## Data flow
- `ui/context.py` `Context` connects Document → Engine → views through the `changed(scopes)` signal.
  Views refresh only for the scopes they show.
- Every edit goes through `Document` (`core.md`); widgets never mutate the project directly.
- Opening a file (`MainWindow.load()`, DAWproject import) either works or changes nothing: the open project, its view and
  playhead stay, what was unpacked is removed, and `open_error_text()` says why in the user's language. Every way to
  another project goes through `_confirm_discard()` (which ends a recording first), `_halt()` and `_switch_to()`.
- After scope `all` nothing a view held is valid any more: drags end, and boxes show the new value even with the focus.
- The arrangement's clipboard holds the patterns and samples its clips play: a cut removes an unused pattern, and
  another project has neither (or a different pattern under the same id).
- A box (`QSpinBox`…) that can't show the project's value would write its own on the next touch: widen its range on
  demand, and compare with what was shown before writing (`PianoRollPanel._shown_length`).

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
- Names are cut to their place with `widgets.elided()` (it measures only what could fit; Qt's own `elidedText()` takes
  milliseconds for a long name) or shown in an `ElidedLabel`, which never makes the window wider.
- Python's error text is never shown (rule 14): `tr()` says what happened, a `MemoryError` is `msg.no_memory`.
- Colours from files go into stylesheets only as `QColor(c).name()`, after `core.model.safe_color()`.

## Layout and painting pitfalls
- An exception in a `paintEvent` can end the process (Qt aborts with an active painter), not just show an error: no
  division, `int()` or list access there on a value that `core/validate.py` hasn't bounded.
- Qt counts pixels in 32 bits (`setRange`, widget sizes at most 16.7 million): bound what is computed from beats.
- A layout added with `addLayout()` inherits its parent's spacing, often 0: a header row of labels and
  fields gets its own `QWidget` (piano roll, step sequencer), or its controls touch.
- Emptying a panel's row before filling it again: `widgets.clear_layout(panel, row)` (devices, mixer). It
  moves the focus to the panel first (hiding a focused child sends the focus down the tab chain to the
  tempo box), then hides and unparents each widget: `deleteLater()` alone leaves it drawn until the event
  loop deletes it.
- Text that shares a row with other text is elided against what is left, not a fixed width: track headers
  use `arrangement.header_labels()` (the type, which is a plug-in's own name for a plug-in track, gets at
  most 45 %). Painted labels in fixed columns are elided too (the piano roll's velocity heading).
- Keyboard focus starts in the arrangement (`MainWindow.__init__`): a field focused at start takes Space
  and the computer-keyboard piano keys.

## Tests
- `tests/test_ui.py` runs headless (`QT_QPA_PLATFORM=offscreen`) with its own `QSettings` path; add a
  smoke test for every new window, dialog or panel. The `slot_errors` fixture fails a test for an exception in a slot
  or paint event (Qt doesn't pass them on), `shown` collects the message boxes.
