---
paths:
  - "**/*.py"
  - "pyproject.toml"
---

# Python code (rules 1, 3, 4, 9)

- Python 3.15 (`.python-version`); use its features where they help: `lazy import` for heavy optional
  modules (also list them in `hiddenimports`, `packaging.md`), modern typing (`X | None`, `type` aliases).
- uv only: `uv sync`, `uv run …`, `uv add …`, `uv add --dev …`, `uv remove …`, `uv lock`. Never pip,
  poetry, conda, `venv` or `requirements.txt` (the guard hook blocks them).
- Runtime dependencies: numpy, scipy, sounddevice, soundfile, PySide6 (`pyside6-essentials`). A new
  one must ship wheels for Python 3.15 on Windows, macOS and Linux and be justified in DECISIONS.md;
  prefer the standard library or numpy/scipy.
- Small, typed functions; no dead code; no `print` in app code (tests and hook scripts may print).
- Handle errors where they can be handled; a broad `except Exception` only at a boundary (a plug-in
  call, a file load, a worker) and it must tell the user or log, never silently `pass`.
- Security: no `eval`/`exec`/`pickle` on data, no `shell=True`, subprocess with an argument list,
  paths from files resolved inside the intended folder (`core.md`).
- Lint: ruff is configured in `pyproject.toml` but not enforced yet (see TASKS.md); don't add new
  findings: `uvx ruff check <file>`.
