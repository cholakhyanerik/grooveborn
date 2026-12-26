"""Antigravity's hooks for Gemini (`.agents/hooks.json`): the checks that Claude Code runs, in Antigravity's words.

The checks are functions of `session_start.py`, `guard.py`, `post_edit_check.py` and `stop_check.py`; this file only
translates. Antigravity sends the event as JSON on stdin and wants JSON on stdout with exit code 0. Anything else
counts as "no answer", and the agent goes on. So a check that fails has to say so (`failure()`).

    uv run --no-project python .claude/hooks/antigravity_hooks.py session-start|before-tool|after-edit|stop < event
"""

from __future__ import annotations

import json
import os
import re
import sys
import traceback
from collections.abc import Callable
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # `python -I` leaves the script's folder out
lazy import guard  # lazy: it runs before every command, and each event needs only one or two of them
lazy import post_edit_check
lazy import session_start
lazy import stop_check
lazy import sync_agents

ROOT = Path(__file__).resolve().parents[2]
PATHS = ("Path", "AbsolutePath", "TargetFile", "SearchPath")  # the first is today's name, the others are older
NAMES = """\
The skills and subagents are shared with Claude Code and use its names. Read, Grep, Glob: your `read_file`, and
`git grep` or `git ls-files` with `run_command`. Edit, Write: `edit_file`, `write_file`. Bash, PowerShell:
`run_command`. Agent, a subagent: `invoke_subagent` with its name as `TypeName`. A skill: read its SKILL.md and follow
it."""
MEMORY_HELP = """\
To remember something for later sessions, write one file per fact there: frontmatter with `name`, `description` and
`metadata:` with `type: user | feedback | project | reference`, then the fact, **Why:** and **How to apply:**. Add one
line for it to MEMORY.md: `- [Title](file.md) - hook`. Look for a note to update first. Nothing that the repo already
says. The folder is outside the repo, because that is public; Antigravity may ask the user before you open files there."""


# ---------------------------------------------------------------- memory


def setting(name: str, files: tuple[Path, ...]) -> object:
    """A setting of Claude Code, from the first of `files` that has it."""
    for file in files:
        try:
            value = json.loads(sync_agents.read(file)).get(name)
        except (OSError, ValueError):
            continue
        if value is not None:
            return value
    return None


def memory_folder(root: Path) -> Path | None:
    """Where Claude Code keeps its notes about this project; None when the user has switched them off.

    Antigravity has no such memory, so Gemini uses the same folder.
    """
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    local, project = root / ".claude" / "settings.local.json", root / ".claude" / "settings.json"
    user = config / "settings.json"
    if setting("autoMemoryEnabled", (local, project, user)) is False:
        return None
    if chosen := setting("autoMemoryDirectory", (local, user)):  # not from the repo: it is public, the notes aren't
        return Path(str(chosen)).expanduser()
    git = sync_agents.git_folder(root)
    main = git.parents[2] if git.parent.name == "worktrees" else root  # one memory for all worktrees
    return config / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(main)) / "memory"


def memory() -> str:
    """The folder and the index of the notes, as much of it as Claude Code loads."""
    folder = memory_folder(ROOT)
    if folder is None:
        return "The user has switched off Claude Code's memory, which is the one you would share."
    try:
        text = (folder / "MEMORY.md").read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        text = ""
    index = "\n".join(text.splitlines()[:200])[:25_000].strip() or "(no notes yet)"
    return f"Memory, shared with Claude Code: the folder {folder}. Its index, MEMORY.md:\n{index}\n\n{MEMORY_HELP}"


# ---------------------------------------------------------------- the four events


def is_subagent(event: dict) -> bool:
    return event.get("rootConversationId", event.get("conversationId")) != event.get("conversationId")


def failed(exc: Exception) -> str:
    traceback.print_exc()
    return f"A check in .claude/hooks failed ({type(exc).__name__}: {exc}), so nothing was checked. Repair it first."


def part(text: Callable[[], str]) -> str:
    """One part of the first message. When it fails, the others are still worth sending."""
    try:
        return text()
    except Exception as exc:  # noqa: BLE001 - the agent gets to know it
        return failed(exc)


def session_start_answer(event: dict) -> dict:
    if is_subagent(event):
        return {}
    text = "\n\n".join([part(lambda: session_start.report()), part(memory), NAMES])
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}


def before_tool_answer(event: dict) -> dict:
    call = event["toolCall"]
    args = call.get("args") or {}
    cwd = Path(args.get("Cwd") or event.get("cwd") or ROOT)
    shell = "powershell" if os.name == "nt" else "bash"
    try:
        if call["name"] == "run_command":
            guard.check_command(args["CommandLine"], shell=shell, cwd=cwd)
        elif call["name"] in {"manage_task", "send_command_input"}:  # typing into a running shell
            guard.check_command(args.get("Input") or "", shell=shell, cwd=cwd)
        else:
            guard.check_read(next(args[name] for name in PATHS if args.get(name)), cwd)
    except guard.Blocked as exc:
        return {"decision": "deny", "reason": f"Blocked by .claude/hooks/guard.py: {exc}"}
    return {"decision": "allow"}  # not an approval: Antigravity's own permissions still apply


def after_edit_answer(event: dict) -> dict:
    args = event["toolCall"].get("args") or {}
    path = next((args[name] for name in PATHS if args.get(name)), "")
    found = "" if event.get("error") else post_edit_check.check(path)
    return {"overwriteResult": f"{event.get('result', '')}\n\nTo fix now: {found}"} if found else {}


def stop_answer(event: dict) -> dict:
    found = stop_check.check() if is_finished(event) else ""
    return {"decision": "continue", "reason": found} if found else {"decision": "allow"}


def is_finished(event: dict) -> bool:
    """Whether the main conversation has come to its own end, and no check has sent the agent back yet."""
    done = str(event.get("terminationReason", "")).endswith("NO_TOOL_CALL") and event.get("fullyIdle", True)
    return done and not event.get("continuationActive") and not is_subagent(event)


ANSWERS = {
    "session-start": session_start_answer,
    "before-tool": before_tool_answer,
    "after-edit": after_edit_answer,
    "stop": stop_answer,
}


def failure(kind: str, event: dict, text: str) -> dict:
    """The strictest answer an event allows. Silence would look like a passed check."""
    if kind == "before-tool":
        return {"decision": "force_ask", "reason": text}  # `ask` would accept an old "always allow"
    if kind == "after-edit" and "result" in event:
        return {"overwriteResult": f"{event['result']}\n\n{text}"}
    if kind == "stop" and is_finished(event):
        return {"decision": "continue", "reason": text}
    return {}


def answer(kind: str, raw: bytes) -> dict:
    event: dict = {}
    try:
        event = json.loads(raw.decode("utf-8"))
        return ANSWERS[kind](event)
    except Exception as exc:  # noqa: BLE001 - the boundary to Antigravity
        return failure(kind, event, failed(exc))


if __name__ == "__main__":
    print(json.dumps(answer(sys.argv[1], sys.stdin.buffer.read())))
