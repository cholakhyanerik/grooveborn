"""SessionStart hook: a short status report that Claude sees at the start of every session.

- Python: `.python-version` vs the newest stable CPython installed on the system (rule 1).
- Dependencies: outdated direct dependencies and known vulnerabilities (rules 2, 9); the uv tool itself.
- The instruction files' size (rule 17), and that Claude and Gemini share one setup.
- The guard's list of the owner's private details (rule 9), which a clean computer doesn't have yet.
- Leftovers: uncommitted files and unpushed commits (rules 8, 10).
- CI: the last workflow run (rule 11).
- TASKS.md: the epic in progress and the next ones (rule 5).

Lines that need work start with `ACTION`. Checks that need the network stay quiet when offline. Antigravity gives Gemini
the same report through `antigravity_hooks.py`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # `python -I` leaves the script's folder out
lazy import guard  # lazy: the other checks must run even if one of these is broken
lazy import sync_agents

ROOT = Path(__file__).resolve().parents[2]
CLAUDE_MD_LIMIT = 400
SLOW = 60  # seconds for a check that needs the network; the hook has 90, and what comes later is lost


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


def deps_status() -> str:
    code, out = run("uv", "tree", "--outdated", "--depth", "1", "--all-groups", timeout=SLOW)
    if code != 0:
        return ""
    behind = [
        f"{m.group(1)} {m.group(2)} → {m.group(3)}"
        for m in re.finditer(r"── (\S+) v(\S+).*?\(latest: v?([^)]+)\)", out)
    ]
    if behind:
        return "ACTION (rule 2): outdated dependencies: " + ", ".join(behind) + ". Run update-deps."
    return "Dependencies: all direct dependencies are current"


def audit_status() -> str:
    code, out = run("uv", "audit", "--preview-features", "audit-command", timeout=SLOW)
    if code == 0 and "no known vulnerabilities" in out:
        return "Audit: no known vulnerabilities"
    if code > 0:
        return "ACTION (rule 9): `uv audit` reports problems:\n" + "\n".join(out.splitlines()[-8:])
    return ""


def uv_status() -> str:
    _, out = run("uv", "--version")
    installed = (re.findall(r"\d+\.\d+\.\d+", out) or ["?"])[0]
    try:
        with urllib.request.urlopen("https://pypi.org/pypi/uv/json", timeout=5) as resp:  # noqa: S310 - fixed URL
            latest = json.load(resp)["info"]["version"]
    except (OSError, ValueError, KeyError):
        return f"uv: {installed}"
    if version_tuple(latest) > version_tuple(installed):
        return f"ACTION (rule 2): uv {latest} is out (installed {installed}). Run update-deps: winget or pip has to update it."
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
    # Only pushes: the title of a pull request can come from anybody, and this text goes to the agent.
    code, out = run("gh", "run", "list", "--workflow", "ci.yml", "--event", "push", "--limit", "1",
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


def shared_setup_status() -> str:
    """Edits made without the hooks (an editor, a shell) reach the other program only through a sync."""
    found = sync_agents.sync(ROOT, dry=True)
    what = [*found.problems, *([f"out of step: {', '.join(found.changed)}"] if found.changed else [])]
    if not what:
        return ""
    return (f"ACTION (one setup for Claude and Gemini): {'; '.join(what)}. Run `{sync_agents.COMMAND}` and read what "
            "it changed (`git diff`).")


def private_details_status() -> str:
    """Without its list the guard looks for none of the owner's private details, and says nothing about it."""
    if guard.private_patterns():
        return ""
    return ("ACTION (rule 9): the guard has no list of the owner's private details (~/.claude/private-patterns.txt), so it looks for "
            "none. The owner copies it back (step 3 of the file that rule 20 names); until then look through every commit for them.")


def tasks_status() -> list[str]:
    try:
        text = (ROOT / "TASKS.md").read_text(encoding="utf-8")
    except OSError:
        return ["ACTION (rule 5): TASKS.md is missing: create the board."]

    def epics(section: str) -> list[str]:
        match = re.search(rf"^## {section}\b(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
        return re.findall(r"^### (GB-\d+ · .+)$", match.group(1), re.MULTILINE) if match else []

    lines = [f"In progress (complete it first): {epic}" for epic in epics("In Progress")]
    lines += [f"Next epic: {epic}" for epic in epics("To Do")[:3]]
    return lines or ["TASKS.md: no epics in To Do"]


def attempt(check: Callable[[], str | list[str]]) -> list[str]:
    """The lines of one check. One that fails says so, and doesn't take the others with it."""
    try:
        found = check()
    except Exception as exc:  # noqa: BLE001 - whatever it is, the agent has to hear of it
        return [f"ACTION: {check.__name__}() in session_start.py failed ({type(exc).__name__}: {exc}). Repair it."]
    return [found] if isinstance(found, str) else found


def report() -> str:
    checks = (python_status, deps_status, audit_status, uv_status, claude_md_status, shared_setup_status,
              private_details_status, git_status, ci_status, tasks_status)
    with ThreadPoolExecutor(max_workers=len(checks)) as pool:
        lines = [line for found in pool.map(attempt, checks) for line in found if line]
    return "\n".join(["Grooveborn session check (.claude/hooks/session_start.py):", *(f"- {line}" for line in lines)])


def main() -> int:
    print(report())
    return 0


if __name__ == "__main__":
    sys.exit(main())
