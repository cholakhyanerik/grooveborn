---
name: run-app
description: Launch Grooveborn for the user to watch, or render its window headless to PNGs in Armenian, Russian and English to check a UI change (rules 14, 15). Use when asked to run or show the app, and after every visible change.
---

# Run Grooveborn

`uv sync` first if `.venv` is missing.

## Check a UI change (headless, no window, no audio device)
```bash
uv run python .claude/skills/run-app/snap.py --out <scratchpad>/snap --tab 0   # 0 piano roll, 1 step seq, 2 mixer, 3 devices
```
- Writes `grooveborn-<lang>-tab<N>.png` for hy, ru and en (`--lang hy` for one) with the demo project.
- Open every PNG with the Read tool and look: text cut off or overlapping, controls out of line with
  their neighbours, colours outside `ui/theme.py`. Armenian is the longest language, check it first.
  Zoom into anything doubtful (crop and scale with `QImage` in a scratch script) before judging it.
- It sets `QT_QPA_FONTDIR` to the system fonts; without it the offscreen platform draws boxes. It also adds
  `Segoe UI Symbol` as a substitute, because the offscreen platform has no system glyph fallback (a "↳"
  next to Armenian text came out as a box the real window never shows).
- It never opens the sound card (the status bar shows only `<rate> Hz · <block>`, never a device name) and
  keeps settings and app data in a temp folder it removes. Delete the PNGs when done (`cleanup`).

## Microsoft Store screenshots
```bash
uv run python .claude/skills/run-app/snap.py --store --out store/screenshots
```
- 1920×1080, into `store/screenshots/<lang>/01-arrangement.png`, `02-step-sequencer`, `03-mixer`,
  `04-instrument-effects` for hy, ru and en. The scene: the demo at bar 6, the Lead melody open, a filter
  sweep on the Pad, meters and CPU from actually rendering the demo, the browser on Instruments (never the
  user's own folders). Look at all twelve before committing them.
- It finds tracks by their demo names (Drums, Pad, Lead): if the demo changes, update `stage_scene()`.

## Launch it for the user (Windows desktop)
1. Run `uv run grooveborn` in the background (Bash `run_in_background`), output to a log in the
   scratchpad. Note the task id: stop only that process.
2. After ~6 s, check the window (PowerShell):
   `Get-Process | Where-Object { $_.MainWindowTitle -like '*Grooveborn*' } | Select Id, MainWindowTitle, Responding`
   and read the log (empty = no errors; crashes also go to `%APPDATA%\Grooveborn\Grooveborn\logs\errors.log`).
3. To see what the user sees, capture only that window: `powershell -File .claude/skills/run-app/window_shot.ps1
   -ProcessId <id> -Out <scratchpad>\window.png`, then Read the PNG. Never capture the whole screen.
4. The demo project opens on start; the user closes the window to end it.

macOS/Linux: `uv run grooveborn` the same way; use `snap.py` for pictures.
