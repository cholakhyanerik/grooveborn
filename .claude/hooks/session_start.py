"""SessionStart hook: a short status report that Claude sees at the start of every session.

- Python: `.python-version` vs the newest stable CPython installed on the system (rule 1).
- Dependencies: outdated direct dependencies and known vulnerabilities (rules 2, 9); the uv tool itself.
- CLAUDE.md size (rule 17).
- Leftovers: uncommitted files and unpushed commits (rules 8, 10).
- CI: the last workflow run (rule 11).
- TASKS.md: the card in progress and the next cards (rule 5).

Lines that need work start with `ACTION`. Checks that need the network stay quiet when offline.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLAUDE_MD_LIMIT = 400


def run(*args: str, timeout: float = 40) -> tuple[int, str]:
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv
            args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, type(exc).__name__
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


def python_status() -> str:
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    code, out = run("uv", "python", "list", "--only-installed", "--output-format", "json")
    if code != 0:
        return f"Python: pinned {pinned} (could not list installed Pythons)"
    stable = [
        p["version"] for p in json.loads(out or "[]")
        if p.get("implementation") == "cpython" and p.get("variant") == "default"
        and re.fullmatch(r"\d+\.\d+\.\d+", p.get("version", "")) and ".venv" not in p.get("path", "")
    ]
    if not stable:
        return f"Python: pinned {pinned}; no stable CPython found on the system"
    newest = max(stable, key=version_tuple)
    if version_tuple(newest) > version_tuple(pinned):
        return f"ACTION (rule 1): the system has Python {newest}, the project pins {pinned}. Run the update-deps skill."
    return f"Python: {pinned} (matches the system)"


def deps_status() -> list[str]:
    lines: list[str] = []
    code, out = run("uv", "tree", "--outdated", "--depth", "1", "--all-groups", timeout=60)
    if code == 0:
        behind = [
            f"{m.group(1)} {m.group(2)} → {m.group(3)}"
            for m in re.finditer(r"── (\S+) v(\S+).*?\(latest: v?([^)]+)\)", out)
        ]
        if behind:
            lines.append("ACTION (rule 2): outdated dependencies: " + ", ".join(behind) + ". Run update-deps.")
        else:
            lines.append("Dependencies: all direct dependencies are current")
    code, out = run("uv", "audit", "--preview-features", "audit-command", timeout=60)
    if code == 0 and "no known vulnerabilities" in out:
        lines.append("Audit: no known vulnerabilities")
    elif code > 0:
        lines.append("ACTION (rule 9): `uv audit` reports problems:\n" + "\n".join(out.splitlines()[-8:]))
    return lines


def uv_status() -> str:
    _, out = run("uv", "--version")
    installed = (re.findall(r"\d+\.\d+\.\d+", out) or ["?"])[0]
    try:
        with urllib.request.urlopen("https://pypi.org/pypi/uv/json", timeout=5) as resp:  # noqa: S310 - fixed URL
            latest = json.load(resp)["info"]["version"]
    except (OSError, ValueError, KeyError):
        return f"uv: {installed}"
    if version_tuple(latest) > version_tuple(installed):
        return f"ACTION (rule 2): uv {latest} is out (installed {installed}): `py -m pip install --upgrade uv`."
    return f"uv: {installed} (latest)"


def git_status() -> list[str]:
    lines: list[str] = []
    _, status = run("git", "status", "--porcelain")
    if status:
        lines.append(f"ACTION (rules 8, 10): {len(status.splitlines())} uncommitted file(s) from an earlier session: "
                     "finish and ship them, or delete scratch files.")
    code, ahead = run("git", "rev-list", "--count", "@{u}..HEAD")
    if code == 0 and ahead.isdigit() and int(ahead):
        lines.append(f"ACTION (rule 8): {ahead} unpushed commit(s): `git push`.")
    return lines


def ci_status() -> str:
    code, out = run("gh", "run", "list", "--workflow", "ci.yml", "--limit", "1",
                    "--json", "workflowName,status,conclusion,displayTitle", timeout=20)
    if code != 0 or not out.startswith("["):
        return ""
    runs = json.loads(out)
    if not runs:
        return "CI: no runs yet"
    r = runs[0]
    state = r.get("conclusion") or r.get("status")
    line = f"CI: last run «{r.get('displayTitle')}» ({r.get('workflowName')}): {state}"
    return ("ACTION (rule 4): " + line + ". Fix it first.") if state == "failure" else line


def claude_md_status() -> str:
    lines = len((ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines())
    if lines > CLAUDE_MD_LIMIT:
        return f"ACTION (rule 17): CLAUDE.md has {lines} lines (limit {CLAUDE_MD_LIMIT}): move details to .claude/rules/."
    return f"CLAUDE.md: {lines} lines"


def tasks_status() -> list[str]:
    try:
        text = (ROOT / "TASKS.md").read_text(encoding="utf-8")
    except OSError:
        return ["ACTION (rule 5): TASKS.md is missing: create the board."]
    def cards(section: str) -> list[str]:
        match = re.search(rf"^## {section}\b(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
        return re.findall(r"^### (GB-\d+ · .+)$", match.group(1), re.MULTILINE) if match else []
    doing, todo = cards("In Progress"), cards("To Do")
    lines = [f"In progress: {c}" for c in doing]
    lines += [f"Next: {c}" for c in todo[:3]]
    return lines or ["TASKS.md: no cards in To Do"]


def main() -> int:
    with ThreadPoolExecutor(max_workers=4) as pool:
        python = pool.submit(python_status)
        deps = pool.submit(deps_status)
        uv = pool.submit(uv_status)
        ci = pool.submit(ci_status)
        report = [python.result(), *deps.result(), uv.result(), claude_md_status(), *git_status(), ci.result(),
                  *tasks_status()]
    print("Grooveborn session check (.claude/hooks/session_start.py):")
    print("\n".join(f"- {line}" for line in report if line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
