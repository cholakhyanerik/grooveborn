"""Stop hook: don't end a turn with broken code or unshipped work (rules 4, 7, 8).

1. If anything changed: bring what Claude and Gemini share in step (`sync_agents.py`), also after edits in the shell.
2. If code, tests, packaging, the instruction files, `.claude/`, `.agents/` or the dependency files changed (or a file
   was deleted or renamed): run the test suite. On failure the agent is sent back with the output.
3. If the tree is dirty or commits are unpushed: remind the agent once to finish the task with the
   finish-task skill, or to say why it stops mid-task.

Claude Code runs `main()`, Antigravity `check()` through `antigravity_hooks.py`. `stop_hook_active` is honoured, so the
hook never loops. The answer is JSON: exit code 2 would not count when the output has "No such file" in it, as that of a
failed test may. A passing run is remembered by a hash of the working tree's changes (in `.git/`), so an unchanged tree
isn't tested again at every turn end.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # `python -I` leaves the script's folder out
lazy import sync_agents  # lazy: the tests must run even if it is broken

ROOT = Path(__file__).resolve().parents[2]
TESTED = (".py", "pyproject.toml", "uv.lock", ".python-version", "CLAUDE.md", "GEMINI.md", "AGENTS.md")
TESTED_DIRS = ("src/", "tests/", "packaging/", ".claude/", ".agents/")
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
    return proc.returncode, (proc.stdout + proc.stderr).rstrip()  # `git status` begins lines with a space


def git_status() -> list[str]:
    return run("git", "status", "--porcelain", "--untracked-files=all", timeout=15)[1].splitlines()


def check() -> str:
    """Why the agent should go on instead of stopping, or an empty text."""
    entries = git_status()
    code, ahead = run("git", "rev-list", "--count", "@{u}..HEAD", timeout=15)
    unpushed = int(ahead) if code == 0 and ahead.isdigit() else 0
    if not entries and not unpushed:
        return ""
    found: list[str] = []
    try:
        shared = sync_agents.sync(ROOT)
    except Exception as exc:  # noqa: BLE001 - the tests must run all the same
        found.append(f"sync_agents.py failed ({type(exc).__name__}: {exc}). Repair it.")
    else:
        if shared.problems:
            found.append("Claude and Gemini must share one setup:\n" + "\n".join(shared.problems))
        if shared.changed:
            entries = git_status()
    changed = [line[3:].strip().strip('"') for line in entries]

    moved = any(flag in line[:2] for line in entries for flag in "DR")
    if moved or any(name.endswith(TESTED) or name.startswith(TESTED_DIRS) for name in changed):
        stamp, fingerprint = stamp_file(), tree_fingerprint(changed)
        if not (stamp and stamp.is_file() and stamp.read_text(encoding="utf-8") == fingerprint):
            code, out = run("uv", "run", "--frozen", "--quiet", "pytest", "-q", "-x")
            if code != 0:
                tail = "\n".join(out.splitlines()[-40:])
                found.append(f"Tests fail. New code must not break old code (rule 4). Fix this first:\n{tail}")
            elif stamp:
                stamp.write_text(fingerprint, encoding="utf-8")
    if found:
        return "\n\n".join(found)

    parts = [f"{len(changed)} uncommitted file(s)"] if changed else []
    if unpushed:
        parts.append(f"{unpushed} unpushed commit(s)")
    return (
        "Unshipped work: " + ", ".join(parts) + ". If the task is done, run the finish-task skill now "
        "(TASKS.md, CHANGELOG, version, README, CLAUDE.md, commit, push, cleanup). "
        "If you are deliberately stopping mid-task, say why in your reply."
    )


def main() -> int:
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        event = {}
    try:
        found = "" if event.get("stop_hook_active") else check()
    except Exception as exc:  # noqa: BLE001 - silence would look like a passed check
        found = f"stop_check.py failed ({type(exc).__name__}: {exc}), so nothing was tested. Repair the hook."
    if found:
        print(json.dumps({"decision": "block", "reason": found}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
