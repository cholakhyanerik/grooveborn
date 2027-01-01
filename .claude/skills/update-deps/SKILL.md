---
name: update-deps
description: Bring Grooveborn's Python version and dependencies up to date (CLAUDE.md rules 1 and 2) - match the system Python, upgrade packages, uv and the uv build backend, pinned GitHub Actions, and adapt the code. Use when the SessionStart report shows an ACTION for Python or dependencies, and at the start of each milestone.
---

# Update the Python version and dependencies

uv only (the guard hook blocks other tools).

## 1. Python = the system's (rule 1)
1. `uv python list --only-installed`: the newest stable CPython outside `.venv` is the "system" one.
2. Newer than `.python-version`? Check that every dependency has wheels for it on Windows, macOS and
   Linux (PySide6/shiboken6, numpy, scipy are the usual blockers): `uv lock --upgrade --python X.Y` in a
   scratch copy of the repo, outside it.
3. Supported: `uv python pin X.Y.Z`, `requires-python = ">=X.Y,<X.(Y+1)"`, `target-version` in
   `[tool.ruff]`, the classifier, `--python X.Y` in `.claude/settings.json` and `.agents/hooks.json`, README (its first
   lines and "Clean computer"); `uv lock`, `uv sync`. Then test (section 4).
4. Not supported yet: keep the pin, log it in DECISIONS.md, add an epic "Move to Python X.Y" under
   **Waiting** in TASKS.md (waits for: wheels of <package>).
5. A new patch of the same minor (3.15.3 → 3.15.4): `uv python pin 3.15.4`, README's "Clean computer", and test.

## 2. Packages (rule 2)
1. `uv tree --outdated --depth 1 --all-groups` lists what is behind.
2. `uv lock --upgrade` (or `--upgrade-package <name>`), then `uv sync`.
3. A major release (and every PySide6 minor): read the changelog for breaking changes and deprecations
   and adapt the code; run with `-W error::DeprecationWarning` once to see new deprecations in our code.
4. Raise the lower bound to the tested version: `uv add "numpy>=X.Y"` (never hand-edit the lists).
5. `uv audit --preview-features audit-command`: no known vulnerabilities.
6. Dependabot opens the same updates as PRs weekly; when you update by hand, close its matching PRs
   afterwards (`gh pr list`), or merge them when CI is green and nothing else is needed.

## 3. Tools
- **uv**: `uv --version` vs PyPI. Update it the way it was installed, or there are two of them; its path (`Get-Command uv`)
  tells: `WinGet` → `winget upgrade -e --id astral-sh.uv`; a Python's `Scripts` → `py -m pip install --upgrade uv` (the only
  pip command the guard allows); `.local/bin` → `uv self update`.
  `store.yml` names one exact uv and its checksum: raise both to the installed version, or its build may not know the Python
  of `.python-version`. `gh api repos/astral-sh/uv/releases/tags/<version> --jq '.assets[]|select(.name=="uv-x86_64-pc-windows-msvc.zip").digest'`,
  then try it: `gh workflow run store.yml --ref main` sends nothing.
- **uv_build**: `[build-system] requires = ["uv_build>=<floor>,<next minor>"]` must include the
  installed uv's version; this one table is edited by hand.
- **GitHub Actions**: pinned by SHA with a `# vX.Y.Z` comment. Latest release:
  `gh api repos/<owner>/<action>/releases/latest --jq .tag_name`, its SHA:
  `gh api repos/<owner>/<action>/commits/<tag> --jq .sha`. Read the release notes for breaking changes.
- **PyInstaller** (dev group): a new Qt minor may need new hooks; build once (`packaging.md`) and run
  the built app.
- A program or version that a clean computer needs changed? README, "Clean computer" (rule 20).

## 4. Verify and ship
`uv run pytest`, the `run-app` skill for a UI check, then `finish-task` with the changes under
`Dependencies` in the CHANGELOG. A new numpy, scipy or Python can move the yardsticks of
`test_block_time.py`: compare its milliseconds with the old version before touching the limit.
