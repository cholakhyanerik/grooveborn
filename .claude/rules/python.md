---
paths:
  - "**/*.py"
  - "pyproject.toml"
trigger: model_decision
description: "Read before you open or change **/*.py, pyproject.toml: Python code (rules 1, 3, 4, 9, 19)"
---

# Python code (rules 1, 3, 4, 9, 19)

- Python 3.15 (`.python-version`); use its features where they help: `lazy import` for heavy optional
  modules (also list them in `hiddenimports`, `packaging.md`), modern typing (`X | None`, `type` aliases).
- uv only: `uv sync`, `uv run …`, `uv add …`, `uv add --dev …`, `uv remove …`, `uv lock`. Never pip,
  poetry, conda, `venv` or `requirements.txt` (the guard hook blocks them).
- Runtime dependencies: numpy, scipy, sounddevice, soundfile, PySide6 (`pyside6-essentials`). A new
  one must ship wheels for Python 3.15 on Windows, macOS and Linux and be justified in DECISIONS.md;
  prefer the standard library or numpy/scipy.
- No `print` in app code (tests and hook scripts may print).
- Handle errors where they can be handled; a broad `except Exception` only at a boundary (a plug-in
  call, a file load, a worker) and it must tell the user or log, never silently `pass`.
- Security: no `eval`/`exec`/`pickle` on data, no `shell=True`, subprocess with an argument list,
  paths from files resolved inside the intended folder (`core.md`).

## Best practices (rule 19)
- Functions do one job and fit on a screen; a name says what, a comment or docstring says why. No dead code, no copy of
  something that exists: look for it first.
- Type hints on every parameter and result. Records are `@dataclass(slots=True)`, `frozen=True` when nothing changes them.
- `pathlib` for paths, `with` for whatever must be closed, f-strings, comprehensions instead of loops that only collect.
- No mutable default arguments, no `import *`. Constants in capitals at the top of the module.
- `except` names the errors it expects; `raise … from exc` keeps the cause.
- Text files: always `encoding="utf-8"`, and `newline="\n"` when the bytes matter; Windows would choose something else.
- numpy: whole arrays, never a loop over samples; say the `dtype`; write into existing arrays (`out=`) in hot paths.
- The standard library first, then numpy/scipy, then a new dependency.
- Lint: ruff is configured in `pyproject.toml` but not enforced yet (see TASKS.md); don't add new
  findings: `uvx ruff check <file>`.
