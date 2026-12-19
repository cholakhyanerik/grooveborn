"""Stop hook: don't end a turn with broken code or unshipped work (rules 4, 7, 8).

1. If code, tests, packaging, CLAUDE.md, `.claude/` or the dependency files changed (or a file was
   deleted or renamed): run the test suite. On failure Claude is sent back (exit code 2) with the output.
2. If the tree is dirty or commits are unpushed: remind Claude once to finish the task with the
   finish-task skill, or to say why it stops mid-task.

`stop_hook_active` is honoured, so the hook never loops. A passing run is remembered by a hash of the
working tree's changes (in `.git/`), so an unchanged tree isn't tested again at every turn end.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTED = (".py", "pyproject.toml", "uv.lock", ".python-version", "CLAUDE.md")
TESTED_DIRS = ("src/", "tests/", "packaging/", ".claude/")
TEST_TIMEOUT = 240  # below the hook's 300 s in settings.json, so a slow run still reports


def tree_fingerprint(changed: list[str]) -> str:
    """A hash of everything that differs from HEAD: the diff plus the untracked files' contents."""
    digest = hashlib.sha256(run("git", "diff", "HEAD", "--binary", timeout=30)[1].encode("utf-8", "replace"))
    for name in sorted(changed):
        file = ROOT / name
        if file.is_file():
            digest.update(name.encode() + file.read_bytes())
    return digest.hexdigest()


def stamp_file() -> Path | None:
    code, git_dir = run("git", "rev-parse", "--git-dir", timeout=15)
    return (ROOT / git_dir.strip() / "claude-stop-check") if code == 0 else None


def run(*args: str, timeout: float = TEST_TIMEOUT) -> tuple[int, str]:
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv
            args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False, env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, type(exc).__name__
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def main() -> int:
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        event = {}
    if event.get("stop_hook_active"):
        return 0

    _, status = run("git", "status", "--porcelain", "--untracked-files=all", timeout=15)
    entries = status.splitlines()
    changed = [line[3:].strip().strip('"') for line in entries]
    code, ahead = run("git", "rev-list", "--count", "@{u}..HEAD", timeout=15)
    unpushed = int(ahead) if code == 0 and ahead.isdigit() else 0
    if not changed and not unpushed:
        return 0

    moved = any(flag in line[:2] for line in entries for flag in "DR")
    if moved or any(name.endswith(TESTED) or name.startswith(TESTED_DIRS) for name in changed):
        stamp, fingerprint = stamp_file(), tree_fingerprint(changed)
        if not (stamp and stamp.is_file() and stamp.read_text(encoding="utf-8") == fingerprint):
            code, out = run("uv", "run", "--frozen", "--quiet", "pytest", "-q", "-x")
            if code != 0:
                tail = "\n".join(out.splitlines()[-40:])
                print(f"Tests fail. New code must not break old code (rule 4). Fix this first:\n{tail}",
                      file=sys.stderr)
                return 2
            if stamp:
                stamp.write_text(fingerprint, encoding="utf-8")

    parts = [f"{len(changed)} uncommitted file(s)"] if changed else []
    if unpushed:
        parts.append(f"{unpushed} unpushed commit(s)")
    print(
        "Unshipped work: " + ", ".join(parts) + ". If the task is done, run the finish-task skill now "
        "(TASKS.md, CHANGELOG, version, README, CLAUDE.md, commit, push, cleanup). "
        "If you are deliberately stopping mid-task, say why in your reply.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
