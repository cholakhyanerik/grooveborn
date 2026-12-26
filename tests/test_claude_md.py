"""CLAUDE.md, GEMINI.md and AGENTS.md stay short; the details live in path-scoped .claude/rules/ files (rule 17)."""

from __future__ import annotations

import functools
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest

ROOT = Path(__file__).parents[1]
CLAUDE_MD = ROOT / "CLAUDE.md"
INSTRUCTIONS = [CLAUDE_MD, ROOT / "GEMINI.md", ROOT / "AGENTS.md"]
RULES = sorted((ROOT / ".claude" / "rules").glob("*.md"))
AGENTS = sorted((ROOT / ".claude" / "agents").glob("*.md"))
MAX_LINES = 400


@functools.cache
def repo_files() -> tuple[PurePosixPath, ...]:
    """Tracked and new, not ignored, files: what CI's checkout holds once the task is committed."""
    git = shutil.which("git")
    assert git, "git is needed to list the repo's files"
    out = subprocess.run(  # noqa: S603 - fixed argv
        [git, "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return tuple(PurePosixPath(name) for name in out.split("\0") if name)


def front_matter(text: str) -> str:
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    return match.group(1) if match else ""


def front_matter_paths(text: str) -> list[str]:
    """The `paths:` globs of a rules file's frontmatter, written as a YAML list."""
    paths: list[str] = []
    in_paths = False
    for line in front_matter(text).splitlines():
        item = line.strip()
        if line.startswith("paths:"):
            in_paths = True
        elif in_paths and item.startswith("- "):
            paths.append(item[2:].strip().strip("\"'"))
        elif item:
            in_paths = False
    return paths


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.mark.parametrize("file", INSTRUCTIONS, ids=lambda p: p.name)
def test_instruction_file_is_short(file):
    lines = len(read(file).splitlines())
    assert lines <= MAX_LINES, f"{file.name} has {lines} lines (limit {MAX_LINES}): move details to .claude/rules/"


@pytest.mark.parametrize("file", INSTRUCTIONS, ids=lambda p: p.name)
def test_instruction_file_has_no_imports(file):
    # Claude Code expands `@path`, Antigravity `@[label](path)`, everywhere except inside code blocks and code spans.
    text = re.sub(r"```.*?```", "", read(file), flags=re.DOTALL)
    text = re.sub(r"`[^`\n]*`", "", text)
    assert not re.findall(r"(?<!\S)@(?:\[|[\w~./\\-]+)", text), "an @import loads at startup: use .claude/rules/"


@pytest.mark.parametrize("file", INSTRUCTIONS, ids=lambda p: p.name)
def test_instruction_file_keeps_all_owner_rules(file):
    numbers = [int(n) for n in re.findall(r"^(\d+)\. \*\*", read(file), re.MULTILINE)]
    assert numbers == list(range(1, len(numbers) + 1)), f"{file.name}: the owner's rules must keep their numbers"
    assert len(numbers) >= 19, f"{file.name} must keep all of the owner's rules, 1-19"


def test_rules_files_exist():
    assert RULES


@pytest.mark.parametrize("rule", RULES, ids=lambda p: p.name)
def test_rules_file_is_path_scoped(rule):
    raw = rule.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"{rule.name} starts with a BOM: save it as UTF-8 without one"
    patterns = front_matter_paths(read(rule))
    assert patterns, f"{rule.name} needs a `paths:` list in its frontmatter, or it loads in every session"
    for pattern in patterns:
        assert "{" not in pattern, f"{rule.name}: write `{pattern}` out as separate globs"
        assert any(f.full_match(pattern) for f in repo_files()), f"{rule.name}: `{pattern}` matches no file"


@pytest.mark.parametrize("rule", RULES, ids=lambda p: p.name)
def test_rules_file_is_listed_in_claude_md(rule):
    assert f"| `{rule.name}` |" in read(CLAUDE_MD), f"add {rule.name} to CLAUDE.md's 'Where the details are' table"


@pytest.mark.parametrize("agent", AGENTS, ids=lambda p: p.name)
def test_agents_use_the_sessions_model_and_effort(agent):
    head = front_matter(read(agent))
    assert re.search(r"^model:\s*inherit\s*$", head, re.MULTILINE), f"{agent.name}: `model: inherit` (rule 13)"
    assert not re.search(r"^effort:", head, re.MULTILINE), f"{agent.name}: no `effort:` field (rule 13)"


def test_front_matter_parser():
    text = '---\npaths:\n  - "src/**/*.py"\n  - tests/**\nother: x\n---\n# Title\n'
    assert front_matter_paths(text) == ["src/**/*.py", "tests/**"]
    assert front_matter_paths("# No frontmatter\n- item\n") == []
    assert front_matter_paths("---\nname: x\n---\n") == []
