---
paths:
  - "src/grooveborn/ui/**"
  - "src/grooveborn/app.py"
  - "tests/test_ui.py"
  - "tests/test_recording.py"
  - "tests/test_separation.py"
trigger: model_decision
description: "Read before you open or change src/grooveborn/ui/**, src/grooveborn/app.py, tests/test_ui.py, tests/test_recording.py, tests/test_separation.py: User interface (rules 3, 14, 15)"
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
- Update widgets, don't build them anew: Qt takes 2 to 6 ms for a mixer strip. A strip lives as long as its track;
  `Strip.show_track()` compares what it shows and changes only that. So its slots ask for `self.track` when they run: a
  `Track` caught in a lambda is the wrong object after Undo.
- A panel that isn't shown only notes that it is behind and catches up in `showEvent()` (`MixerPanel._behind`). It lets go
  of the project's objects on scope `all`, or it would keep those of a closed project in memory. An empty stand-in takes
  their place (`Strip.let_go()`): a button that is still held writes to it.
- A row that is filled with many widgets is hidden meanwhile (`MixerPanel.rebuild()`): on the screen, each new one appears
  with an event of its own, squeezed into a row that isn't wide enough yet.
- No event filter in Python on the application, except while it is needed (`MainWindow.set_piano()`): every event of every
  widget goes through it, and all of the window took a third longer.
- Cache expensive drawing: waveform peaks come precomputed from `SampleStore`; cache `QPainterPath`s
  and pixmaps that don't change while scrolling.
- Knob drags call `ctx.live_update("params")` (cheap `sync_params`), never a full rebuild; commit the
  undo step on release.
- Nothing slow on the UI thread: file loading, exports and plug-in scans go to workers or child processes.

## Data flow
- `ui/context.py` `Context` connects Document → Engine → views through the `changed(scopes)` signal.
  Views refresh only for the scopes they show.
- Every edit goes through `Document` (`core.md`); widgets never mutate the project directly.
- A value that two views show (bypass: mixer and devices) is refreshed in both on scope `params`.
- Filling a widget must not look like a click: `QListWidget.itemChanged` also comes from `setSizeHint()` or `setText()`,
  and switched effects off. Block the widget's signals while it is filled.
- A drag holds its edit open from press to release (`doc.begin()` before its first change, or Undo doesn't know of it). A
  dialog or menu that opens meanwhile gets the release, so `MainWindow.let_go()` ends drags when the window loses the
  focus and at the next tick without a mouse button. Hence: only a held button may keep an edit open across events, no
  dialog or other event loop runs inside `with doc.edit(…)`, and a view with drags has a `let_go()`.
- During a drag, shortcuts still work: what it holds (a track, a clip) may be deleted at the next mouse move.
- Opening a file (`MainWindow.load()`, DAWproject import) either works or changes nothing: the open project, its view and
  playhead stay, what was unpacked is removed, and `open_error_text()` says why in the user's language. Every way to
  another project goes through `_confirm_discard()` (which ends a recording first), `_halt()` and `_switch_to()`.
- Recording is `ui/recording.py` (`Recorder`): what is recorded, the count-in, punch, and the clips a take becomes (one step of
  Undo; a punched take cuts its region out first, `Document.clear_range()`). A punched take ends by itself in `tick()`, but not
  while a drag holds an edit open. Whatever changes the engine under a take (another project, audio settings) ends it first.
  A take is never thrown away: a full disk asks for another place, deleted tracks get a new one.
- After scope `all` nothing a view held is valid any more: drags end, and boxes show the new value even with the focus.
- The arrangement's clipboard holds the patterns and samples its clips play: a cut removes an unused pattern, and
  another project has neither (or a different pattern under the same id).
- A box (`QSpinBox`…) that can't show the project's value would write its own on the next touch: widen its range on
  demand, and compare with what was shown before writing (`PianoRollPanel._shown_length`).
- Work that takes minutes shows itself in the status bar with a Cancel button (`separation.SeparationPanel`), not in a
  dialog. Its result looks its clip up again (moved? deleted? another project?), waits while a drag holds an edit open. Its
  worker's signals carry a number: one that was under way when it was stopped must not reach the next. `sender()` can't
  tell: it is None once the worker is gone, and someone else's when a slot of another signal is running.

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
- On buttons, checkboxes and menu entries such text also passes `widgets.no_mnemonic()`: Qt takes "&" for the mark of a
  shortcut key, so "Drums & Bass" lost it and answered to Alt+Space.
- Names are cut to their place with `widgets.elided()` (it measures only what could fit; Qt's own `elidedText()` takes
  milliseconds for a long name) or shown in an `ElidedLabel`, which never makes the window wider.
- Python's error text is never shown (rule 14): `tr()` says what happened, a `MemoryError` is `msg.no_memory`.
- Colours from files go into stylesheets only as `QColor(c).name()`, after `core.model.safe_color()`.

## Layout and painting pitfalls
- The transport bar has to fit on 1366 pixels in all three languages, or Qt hides its end (CPU, level meter). It is nearly full
  in Russian: `test_the_whole_transport_bar_fits_on_a_small_laptop`.
- An exception in a `paintEvent` can end the process (Qt aborts with an active painter), not just show an error: no
  division, `int()` or list access there on a value that `core/validate.py` hasn't bounded.
- Qt counts pixels in 32 bits (`setRange`, widget sizes at most 16.7 million): bound what is computed from beats.
- A layout added with `addLayout()` inherits its parent's spacing, often 0: a header row of labels and
  fields gets its own `QWidget` (piano roll, step sequencer), or its controls touch.
- Taking widgets out of a panel: `widgets.discard(panel, widgets)`, or `clear_layout(panel, row)` for a whole row. It
  moves the focus to the panel if one of them has it (hiding a focused child sends the focus down the tab chain to the
  tempo box; `take_focus()`), then hides each widget: `deleteLater()` alone leaves it drawn until the event loop deletes
  it. It keeps its parent: without it, Qt styles all of its children anew. But the panel has to forget that it had the
  focus last (`clearFocus()`), or gives it back when it is shown again. Ask the window for its focus
  (`window().focusWidget()`): `QApplication.focusWidget()` is None while a dialog is open, and just after it closed.
- Widgets that stay while others come: Qt puts a new one last in the tab order and leaves a moved one where it was
  (`MixerPanel._order_tab_key()`).
- Rows of a `QListWidget` are as wide as the widest text. With a size hint of 1 pixel they get the list's width and end
  in "…" (`Strip._show_effects()`).
- Context menus: `widgets.context_menu(parent)`, never `QMenu(parent)`: that one stays in memory with its parent. One
  that is never opened needs a `deleteLater()`.
- A disabled `QAction` has no shortcut: grey entries only while their menu is open (`MainWindow._enable_undo()`).
- Text that shares a row with other text is elided against what is left, not a fixed width: track headers
  use `arrangement.header_labels()` (the type, which is a plug-in's own name for a plug-in track, gets at
  most 45 %). Painted labels in fixed columns are elided too (the piano roll's velocity heading).
- Keyboard focus starts in the arrangement (`MainWindow.__init__`): a field focused at start takes Space
  and the computer-keyboard piano keys.

## Tests
- `tests/test_ui.py` runs headless (`QT_QPA_PLATFORM=offscreen`) with its own `QSettings` path; add a
  smoke test for every new window, dialog or panel. The `slot_errors` fixture fails a test for an exception in a slot
  or paint event (Qt doesn't pass them on), `shown` collects the message boxes.
