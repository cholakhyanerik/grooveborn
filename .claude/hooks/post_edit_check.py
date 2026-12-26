"""PostToolUse hook for Edit and Write: catch rule breaks right after a file changes, and keep one setup for all agents.

- `*.py`: the file must compile (Python 3.15 syntax, `lazy import` included).
- `src/grooveborn/i18n_strings.py`: every key in en, ru and hy with the same placeholders (rule 14).
- `CLAUDE.md`, `GEMINI.md`, `AGENTS.md`: at most 400 lines and no `@` imports (rule 17).
- `.claude/rules/*.md`: a `paths:` list in the frontmatter (rule 17).
- `.claude/agents/*.md`: `model: inherit` and no `effort:` field (rule 13).
- `*.json` under `.claude/`, `.agents/` or `.github/`: valid JSON.
- What Claude and Gemini share is brought in step (`sync_agents.py`).

Problems go back to Claude on stderr with exit code 2, so they are fixed in the same step. Gemini gets the same ones
through `antigravity_hooks.py`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # `python -I` leaves the script's folder out
lazy import sync_agents  # lazy: a mistake in it must not switch off the check that finds the mistake

ROOT = Path(__file__).resolve().parents[2]
CLAUDE_MD_LIMIT = 400
SHARED = re.compile(r"(?:CLAUDE|GEMINI|AGENTS)\.md|\.claude/(?:rules|agents)/[^/]+\.md|\.agents/.+")


def front_matter(text: str) -> str:
    match = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
    return match.group(1) if match else ""


def check_python(path: Path, text: str) -> str:
    try:
        compile(text, str(path), "exec", dont_inherit=True)
    except SyntaxError as exc:
        return f"{path.name}:{exc.lineno}: {exc.msg}"
    return ""


def check_i18n() -> str:
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv
            ["uv", "run", "--frozen", "--quiet", "pytest", "-q", "tests/test_i18n.py"],  # noqa: S607
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode == 0:
        return ""
    return "tests/test_i18n.py fails (every key needs en, ru and hy with the same {placeholders}):\n" + "\n".join(
        proc.stdout.strip().splitlines()[-15:]
    )


def check_claude_md(text: str, name: str = "CLAUDE.md") -> str:
    lines = len(text.splitlines())
    if lines > CLAUDE_MD_LIMIT:
        return f"{name} has {lines} lines (limit {CLAUDE_MD_LIMIT}): move details into .claude/rules/*.md."
    prose = re.sub(r"`[^`\n]*`", "", re.sub(r"```.*?```", "", text, flags=re.DOTALL))
    if re.search(r"(?<!\S)@(?:\[|[\w~./\\-]+)", prose):
        return f"{name} uses an @import: imported files load at startup. Use a .claude/rules/ file instead."
    return ""


def check_rule_file(text: str) -> str:
    if not re.search(r"^paths:\s*$\n(\s+- .+\n?)+", front_matter(text) + "\n", re.MULTILINE):
        return "This rules file needs a `paths:` YAML list in its frontmatter, or it loads in every session."
    return ""


def check_agent(text: str) -> str:
    head = front_matter(text)
    if not re.search(r"^model:\s*inherit\s*$", head, re.MULTILINE) or re.search(r"^effort:", head, re.MULTILINE):
        return "Subagents use the session's model and effort (rule 13): `model: inherit` and no `effort:` field."
    return ""


def problems(path: Path) -> str:
    rel = path.relative_to(ROOT).as_posix()
    text = path.read_text(encoding="utf-8", errors="replace")
    if rel.endswith(".py"):
        found = check_python(path, text)
        if found or rel != "src/grooveborn/i18n_strings.py":
            return found
        return check_i18n()
    if rel in sync_agents.INSTRUCTIONS:
        return check_claude_md(text, rel)
    if re.fullmatch(r"\.claude/rules/[^/]+\.md", rel):
        return check_rule_file(text)
    if re.fullmatch(r"\.claude/agents/[^/]+\.md", rel):
        return check_agent(text)
    if rel.endswith(".json") and rel.startswith((".claude/", ".agents/", ".github/")):
        try:
            json.loads(text)
        except ValueError as exc:
            return f"{rel} is not valid JSON: {exc}"
    return ""


def check(file: str) -> str:
    """What the edit of `file` left to fix, or an empty text."""
    try:
        path = Path(file).resolve()
        rel = path.relative_to(ROOT).as_posix()
    except (ValueError, OSError):
        return ""  # outside the repo
    if not path.is_file():
        return ""
    found = problems(path)
    if not found and SHARED.fullmatch(rel):
        found = "\n".join(sync_agents.sync(ROOT, edited=rel).problems)
    return found


def main() -> int:
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        return 0
    try:
        found = check((event.get("tool_input") or {}).get("file_path") or "")
    except Exception as exc:  # noqa: BLE001 - silence would look like a passed check
        found = f"post_edit_check.py failed ({type(exc).__name__}: {exc}), so the edit wasn't checked. Repair the hook."
    if found:
        print(found, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
