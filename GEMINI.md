# Grooveborn: rules for every AI agent

One text in three files: `CLAUDE.md` (Claude Code), `GEMINI.md` (Gemini in Antigravity), `AGENTS.md` (other agents). Edit
any of them; a hook copies it to the other two. It loads into every session, so it holds only the owner's rules, the
architecture and pointers (rule 17). `.claude/rules/*.md` hold the details: read the ones for the files you touch.

## The project

**Grooveborn** is a fast, cross-platform digital audio workstation (DAW): step sequencer, synth/drums/sampler,
audio + MIDI recording, mixer with effects, sends and automation, VST3/CLAP plug-ins, export.
- **Stack:** Python 3.15 · PySide6 (`pyside6-essentials`) · numpy · scipy · sounddevice · soundfile · uv · pytest.
- **Platforms:** Windows first (Microsoft Store, MSIX); macOS and Linux must keep working.
- **Repo:** public, `cholakhyanerik/grooveborn`. Licence: all rights reserved, source published to read (`LICENSE`).
- **Owner:** Erik Cholakhyan. **Status:** 0.x; the road to 1.0 is in [TASKS.md](TASKS.md).

## One setup for Claude and Gemini

The owner switches between the two. What one of them learns or changes, the other must have at once:

| What | The one real place | How Gemini gets it |
|---|---|---|
| Rules | `CLAUDE.md` = `GEMINI.md` = `AGENTS.md` | the same text |
| Details | `.claude/rules/*.md` | `.agents/rules.json` points there |
| Skills | `.claude/skills/<name>/SKILL.md` | `.agents/skills.json` points there |
| Subagents | `.claude/agents/*.md` | `.agents/agents/*.md`, made from them |
| Hooks | `.claude/hooks/*.py` | `.agents/hooks.json` runs the same checks |
| Memory | Claude Code's folder for this project, outside the repo | the session hook gives the folder and its index |

- Never put a rule, skill or subagent only into `.agents/`: Claude Code doesn't read that folder.
- The hooks keep all this in step. After edits without them: `uv run --no-project python .claude/hooks/sync_agents.py`.
- No session report at the start of a session? Then the hooks are off (Gemini: the folder isn't trusted yet), and nothing
  checks for secrets. Say so, and don't commit or push. (Subagents never get a report.)

## The private copy on the owner's Google Drive

What git ignores and the memory have a private copy in `dev/grooveborn` on the owner's Google Drive. One script for all projects
makes it; it lies beside the copies. From the root of the repo:

```bash
uv run --no-project python "G:/My Drive/dev/private_sync.py" check .     # or: save, restore
```

- **Start of a session: `check`**, before anything creates files here. Files are missing because the computer is new → `restore`.
- **End of a session: `save`**, if those files or the memory changed. Its last line goes into the report.
- An error, or no Drive (then the script can't be opened)? Say so in the report. On another computer the letter may differ, and
  the folder may be called «Мой диск».
- The owner wants this copy, keys included. Never print what is in the files, never commit them, never share the folder.
- Not in it: the network in `models/`, which `packaging/stem_model.py` makes again.

## Architecture

```
src/grooveborn/
  __init__.py   __version__, APP_NAME, REPO_URL; main() (also the child modes `--scan-plugin`, `--separate-stems`)
  app.py        QApplication bootstrap: settings, language, theme, error log, main window
  core/         pure Python (no Qt, no audio): model (Project, Track, Clip, Device), document (snapshot undo +
                change scopes), tempo (beats <-> seconds), timeline, devices (ParamSpec: every parameter),
                validate (what a project file may hold), project_io (.grooveborn zip), midifile, dawproject, presets
  audio/        engine (real-time callback + offline render), recording (count-in, takes, punch), instruments, effects, dsp,
                warp (stretch/repitch), samples (SampleStore, waveform peaks), drumgen, midi_in,
                plugins/ (VST3 + CLAP hosts in ctypes, scanner),
                stems/ (separates a song into tracks: a neural network in numpy, in a child process)
  ui/           main_window, arrangement, piano_roll, step_seq, mixer, devices, browser, dialogs, transport,
                recording, widgets, plugins_ui, separation, context (Document -> Engine -> views),
                theme (design tokens + stylesheet)
  i18n.py, i18n_strings.py   tr("key") and the hy / ru / en tables
tests/          core, engine, block time, plug-in mocks, headless UI, i18n, packaging, website, Claude tooling
packaging/      PyInstaller spec, launch.py, windows/ (AppxManifest template, build_msix.ps1, Assets), linux/, icons
store/          Microsoft Store listing (en/ru/hy), screenshots, submit.py (sends them with the package)
web/            the privacy-policy website (hy/ru/en): Cloudflare Workers static assets, Wrangler pinned
.claude/        agents/, skills/, hooks/, rules/, settings.json        .agents/  how Antigravity finds them
.github/        workflows/ci.yml, store.yml (a tag sends its version to the Store), dependabot.yml
TASKS.md · CHANGELOG.md · DECISIONS.md · SECURITY.md · README.md · THIRD_PARTY_NOTICES.md
```

- Every edit: `with doc.edit(label, *scopes):` → `Context.changed(scopes)` → `Engine.rebuild()` (structure/content)
  or `Engine.sync_params()` (params) → views refresh. Scopes: `structure`, `content`, `params`, `transport`, `all`.
- The engine compiles the project into an immutable `Snapshot` and swaps references; the audio callback reads
  only that, lock-free. Offline export runs the same code on its own instances.
- Beats ↔ samples only through the tempo map (`Project.tempo_map()`, `Snapshot.sample()/beat()`).
- Device parameters are declared once in `core/devices.py`; knobs, automation and the engine share the ids.
- Plug-ins: created/destroyed on the UI thread, `process()` on the audio/render thread; scanning in a child process.

## Commands

uv is mandatory: never pip, poetry, conda, `venv` or `requirements.txt` (the guard hook blocks them).

```bash
uv sync                                   # install exactly what uv.lock says
uv run grooveborn                         # the app
uv run pytest                             # all tests, offline, 1 to 3 minutes (UI headless)
uv add <pkg> · uv add --dev <pkg> · uv remove <pkg>       # never hand-edit dependency lists
uv tree --outdated --depth 1 --all-groups · uv audit --preview-features audit-command
uv version --bump patch|minor             # then the same __version__ in src/grooveborn/__init__.py
uv run python .claude/skills/run-app/snap.py --out <dir>  # headless screenshots in hy/ru/en
uv run python .claude/skills/run-app/snap.py --store --out store/screenshots  # the Store pictures, 1920x1080
uv run --no-project python .claude/skills/cleanup/cleanup.py   # remove junk
npm ci --ignore-scripts --prefix web && node web/node_modules/wrangler/bin/wrangler.js deploy -c web/wrangler.json  # the site
uv run python packaging/stem_model.py     # the network for "Separate into Tracks", once per computer (455 MB)
uv run pyinstaller packaging/grooveborn.spec --noconfirm --clean                 # app folder / .app
powershell -ExecutionPolicy Bypass -File packaging\windows\build_msix.ps1         # Store MSIX (Windows SDK)
```

## The owner's rules (always follow)

1. **Python version = system Python.** `.python-version` and `requires-python` follow the newest stable CPython
   on the system; upgrade together with it (`update-deps`). The SessionStart hook reports a mismatch.
   *Why:* one interpreter to maintain, and the project gets the newest language features and speed-ups.
2. **Dependencies first.** At the start of work check all dependencies (the SessionStart hook does it, Dependabot
   opens weekly PRs); update what is outdated and adapt the code (`update-deps`).
   *Why:* small regular upgrades are cheap; late big ones break things and leave known holes open.
3. **Optimised code always.** The audio callback never loops per sample, allocates, locks, does I/O or touches
   `Project`; DSP is vectorised per block; painting draws only the visible rect; caches for expensive drawing;
   knob drags use `ctx.live_update("params")`; heavy imports are `lazy import`. Measure before/after.
   *Why:* a DAW that stutters or lags is unusable. Details: `audio.md`, `ui.md`; agent `perf-auditor`.
4. **Never break what works.** Old `.grooveborn` files keep loading (bump `version` in `Project.to_dict()` and
   migrate in `from_dict`); device/parameter ids, JSON keys, shortcuts and menus stay. Tests stay green (the
   Stop hook runs them); every fix and feature gets a test. *Why:* users' projects and habits depend on it.
5. **TASKS.md is the board, and it holds epics,** as in Jira/Trello, not many small tasks. Missing? Create it.
   - One epic = one large, finished part of the project, with everything that belongs to it: the goal, what to do, when it is
     done. Its size: one session can complete it. "Task" in these rules means an epic.
   - A session takes **one epic and completes all of it**, never half. A new project starts with the epics that lead to 1.0.
   - Every session: update and improve the epics, delete finished ones, add new work. It must always be current.
   *Why:* each session ends with something whole, and the next one starts from a clean board.
6. **Bugs are fixed now.** A bug or defect found during a task is fixed in the same session, never filed.
   New features and improvements go into an epic of TASKS.md. *Why:* filed bugs pile up and ship to users.
7. **After every task:** CHANGELOG entry, version bump, README update, and improve this file or the matching
   `.claude/rules/` file. All in **English** (`finish-task`). *Why:* the docs stay as current as the code.
8. **Commit and push after every task, without asking** (`finish-task`). Never force-push.
   *Why:* finished work is never lost; force-pushing rewrites published history.
9. **Security is a top priority.** *Why:* the repo is public and the app runs on users' PCs.
   - Project, MIDI, DAWproject and audio files are untrusted input; plug-ins are native code the user chose:
     validate, bound, never `eval`/`pickle`; the scanner stays in a child process (`core.md`, `audio.md`).
   - The app makes no network calls and collects no data; the privacy policy (`web/public/`) must stay true
     (`web.md`, `tests/test_web.py`).
   - No secrets in the repo: `store.env`, signing keys (`.pfx`), tokens and `.env` are git-ignored, and the
     guard hook scans every `git add`/`commit`/`push`.
   - The owner's private details (business, tax and bank data, address, phone, email) never appear in the repo,
     commits, issues or requests to external services. The guard reads them from
     `~/.claude/private-patterns.txt` (outside the repo; never copy or print it).
   - GitHub secret scanning, push protection, Dependabot alerts and private vulnerability reporting
     (`SECURITY.md`) are on; `uv audit` runs at session start. Agent `security-auditor` reviews risky changes.
10. **Clean up after the push:** temp files, caches, build output, scratch screenshots (`cleanup`).
    *Why:* junk in the tree ends up in commits and packages.
11. **Save GitHub Actions minutes.** CI runs only for code changes, cancels outdated runs, macOS only on PRs;
    run the tests locally before every push and check the run once (`.claude/rules/ci.md`).
    *Why:* the owner runs Actions in many repositories.
12. **Autonomy.** Always rely on yourself. Don't ask anyone or wait for an answer. Don't hand tasks to the user
    (don't ask them to do something by hand): do everything that needs doing yourself. If something is unclear,
    choose the most reasonable option, note it and why in [DECISIONS.md](DECISIONS.md), and carry on.
    *Why:* the owner wants work to move without them.
13. **Use the project's subagents, skills and hooks** (tables below), in Claude and in Gemini. Subagents run on the
    session's model and effort: `model: inherit` and no `effort` field; keep it so for new agents (a hook and a test
    check it). *Why:* they carry the project's checklists; a fixed model would silently differ from the session.
14. **Three languages by default: Armenian (hy), Russian (ru), English (en)** for everything the user sees:
    every string through `tr("key")` with the key in all three (`tests/test_i18n.py`), and the Store listing.
    *Why:* the users are Armenian- and Russian-speaking, and English opens the app to everyone else. `i18n.md`.
15. **Follow the project's design** (`ui/theme.py` tokens, existing widgets) and improve the UI/UX where possible;
    check visible changes in all three languages (`run-app`). Larger UX ideas go into an epic.
    *Why:* one consistent, professional look. Details: `ui.md`.
16. **Web means Cloudflare.** Anything web (website, privacy-policy page, downloads, update feed) is hosted on
    Cloudflare (Workers with static assets, R2, DNS, Registrar for domains) and lives in `web/` (`web.md`).
    The app itself still makes no network calls.
    *Why:* one provider for hosting, data and domains.
17. **This file stays short** (`CLAUDE.md` = `GEMINI.md` = `AGENTS.md`): about 200 lines, 400 at most.
    *Why:* it loads into every session in full; a long file eats context and its rules are followed worse.
    - Here: only these rules with the same numbers (what and why), the architecture and pointers.
    - Details (features, pitfalls of platforms and libraries, rules for one folder) go to `.claude/rules/*.md`
      with `paths:` in the frontmatter. `paths:` is required: a rules file without it loads in every session. The
      trigger that Gemini needs is made from it.
    - No `@` imports: an imported file loads at startup and saves nothing.
    - History ("since version X, task N") goes to CHANGELOG and git.
    - A new feature or pitfall goes into the matching rules file, not here.
    - `tests/test_claude_md.py` and the post-edit hook fail when one of the three is longer than 400 lines.
    - README is short lists too, without long paragraphs.
18. **The Microsoft Store account exists.** The owner already publishes apps through Partner Center: never plan an
    account registration. Grooveborn reaches Store users as MSIX submissions with a higher version each time
    (`store-release`, `packaging.md`). *Why:* the Store is the main channel to users.
19. **Python best practices, always:** typed, idiomatic Python 3.15; small functions with one job; dataclasses, `pathlib`
    and context managers; specific exceptions; no dead or copied code; no new lint findings. Details: `python.md`.
    *Why:* several people and AIs change this code; it stays correct only if each of them can read it at once.
20. **A clean computer needs no guesswork.** README's section "Clean computer" says which programs and versions the project
    needs, the commands in their order (clone, `restore` the private copy, dependencies, run) and how to check that everything
    works. No secrets in it. *Why:* computers get formatted and replaced, and the project has to run again from the text alone.
    - A new program, version or step: change that section in the same session (`docs.md`).
    - The owner's new projects live in `C:\dev` and go at once into `G:\My Drive\dev\POSLE-FORMATIROVANIYA.txt`, step 3: into the
      clone command and into the `restore` command. A deleted project comes out of both.
    - Only GitHub and Google Drive count as copies. OneDrive doesn't.
    - A database with other people's personal data (names, phone numbers) stays outside the project's folder: `save` would take it
      to the Drive.

## How a task runs

1. `start-task`: handle `ACTION` lines from the session report, take the top ready epic (or a given `GB-id`),
   move it to In Progress, check the tests are green, plan all of it.
2. Implement, following the matching `.claude/rules/` files. `test-engineer` for tests, `translator` for text,
   `add-device` for effects/instruments, `run-app` to look at the UI, `perf-auditor` for hot paths.
3. `finish-task`: verify → `code-reviewer` (+ `security-auditor` / `perf-auditor` when relevant) → TASKS.md →
   version → CHANGELOG → README → this file / rules → DECISIONS.md → commit → push → CI → `cleanup` → report.

## Where the details are

Claude Code loads a rules file when it reads a file that `paths:` lists. Gemini sees their list and reads them itself.

| Rules file (`.claude/rules/`) | Loads with | What is in it |
|---|---|---|
| `audio.md` | `audio/**`, engine and plug-in tests | real-time rules, rebuild vs sync, timing, devices, plug-in threading and security |
| `core.md` | `core/**`, `test_core.py`, `test_validate.py` | document scopes, tempo map, project file format and migration, untrusted input |
| `ui.md` | `ui/**`, `app.py`, `test_ui.py` | painting speed, data flow, design tokens, UX principles |
| `i18n.md` | `i18n*.py`, `ui/**`, `test_i18n.py`, `store/listing.md` | `tr()`, key prefixes, Armenian/Russian style |
| `packaging.md` | `packaging/**`, `store/**`, `pyproject.toml`, `uv.lock`, `.python-version`, `__init__.py` | version, uv, lazy imports, builds, MSIX, the Store |
| `python.md` | `**/*.py`, `pyproject.toml` | Python 3.15 style, dependencies, error handling, lint |
| `tests.md` | `tests/**` | offline tests, headless UI, mocks, what every change needs |
| `ci.md` | `.github/**` | what CI runs, the Actions budget, workflow security |
| `web.md` | `web/**`, `test_web.py` | the Cloudflare site, Wrangler, page rules, keeping the privacy policy true |
| `docs.md` | README, CHANGELOG, TASKS, DECISIONS, SECURITY, notices | formats of the project documents |
| `claude-tooling.md` | `.claude/**`, `CLAUDE.md`, hook tests | hooks, agents, skills, rules-file format |
| `antigravity.md` | `.agents/**`, `GEMINI.md`, `AGENTS.md`, its hooks and test | what Antigravity loads, its hooks, the sync, memory |

## Subagents, skills and hooks in `.claude/` (for Claude and Gemini)

| Kind | Name | Use |
|---|---|---|
| agent | `code-reviewer` | read-only review of pending changes before a commit |
| agent | `security-auditor` | read-only audit: untrusted files, ctypes plug-ins, subprocess, deps, CI, secrets |
| agent | `perf-auditor` | real-time and painting speed, before/after block-time numbers |
| agent | `translator` | hy/ru/en strings and the Store listing |
| agent | `test-engineer` | tests (core, engine, mocks, headless UI) and running the suite |
| skill | `start-task` / `finish-task` | the task workflow above |
| skill | `update-deps` | rules 1–2: Python version, packages, uv, uv_build, action pins |
| skill | `add-device` | recipe for a new effect, instrument or parameter |
| skill | `run-app` | launch the app for the user, or headless screenshots in three languages |
| skill | `store-release` | texts for the Store, the tag that sends a version there, the way by hand |
| skill | `cleanup` | rule 10 |
| hook | `session_start.py` | SessionStart: Python, deps, audit, uv, this file's size, one setup, unshipped work, CI, next epics |
| hook | `guard.py` | PreToolUse: non-uv tooling, force pushes and lost-work git commands, dangerous deletes, secrets and private details in what gets committed or pushed |
| hook | `post_edit_check.py` | PostToolUse: Python syntax, i18n test, this file's size, rules `paths:`, agents' model/effort, JSON; the sync |
| hook | `stop_check.py` | Stop: tests when code changed (once per tree state); reminds to ship unshipped work |
| hook | `sync_agents.py` | keeps one setup for Claude and Gemini; run by the hooks above, or by hand |
| hook | `antigravity_hooks.py` | gives Gemini the same four hooks, and Claude Code's memory of the project |
