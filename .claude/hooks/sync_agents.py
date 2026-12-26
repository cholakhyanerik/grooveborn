"""One setup for Claude Code and Gemini: copy or make what the two can't read from the same file.

- `CLAUDE.md`, `GEMINI.md` and `AGENTS.md` hold one text: the file that was edited is copied to the other two.
- `.claude/rules/*.md`: the `trigger` and `description` that Antigravity needs are made from `paths:` and the title.
- `.agents/agents/*.md` are made from `.claude/agents/*.md`: the two programs name their tools differently. The
  instructions themselves stay in `.claude/agents/`.

Skills and rules need no copies: `.agents/skills.json` and `.agents/rules.json` point to the folders in `.claude/`.
The hooks run this after every edit and before the tests. By hand, from the repo's root:

    uv run --no-project python .claude/hooks/sync_agents.py [--check] [--from CLAUDE.md]

Exit code 1: something needs a decision, or (`--check`) is out of step.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMAND = "uv run --no-project python .claude/hooks/sync_agents.py"
INSTRUCTIONS = ("CLAUDE.md", "GEMINI.md", "AGENTS.md")
# Claude Code's tools and what does the same in Antigravity. A wrong name there makes a subagent hang.
TOOLS = {
    "Read": ("read_file",), "Grep": ("read_file",), "Glob": ("read_file",),
    "Edit": ("edit_file",), "Write": ("write_file",),
    "Bash": ("run_command", "manage_task"), "PowerShell": ("run_command", "manage_task"),
    "WebSearch": ("search_web",), "WebFetch": ("search_web",),
}
# Files that only one of the two programs would load, and where they belong.
STRAYS = {
    ".agents/rules/*.md": ("Claude Code", "move its text to .claude/rules/ and give it a `paths:` list"),
    ".agents/skills/*/SKILL.md": ("Claude Code", "move the skill's folder to .claude/skills/"),
    ".agents/agents/*/agent.md": ("Claude Code", "move it to .claude/agents/<name>.md, with Claude Code's header"),
    ".agents/workflows/*.md": ("Claude Code", "make it a skill in .claude/skills/"),
    ".agents/AGENTS.md": ("Claude Code", "put its text into GEMINI.md"),
    ".agents/GEMINI.md": ("Claude Code", "put its text into GEMINI.md"),
    ".agent/*": ("Claude Code", "use .claude/ instead"),
    "_agent*/*": ("Claude Code", "use .claude/ instead"),
    ".claude/CLAUDE.md": ("Gemini", "put its text into CLAUDE.md"),
    ".claude/rules/*/*.md": ("Gemini", "move it up into .claude/rules/"),
    ".claude/agents/*/*.md": ("Gemini", "move it up into .claude/agents/"),
    ".claude/commands/*.md": ("Gemini", "make it a skill in .claude/skills/"),
}
# The keys that `with_trigger()` writes, with whatever YAML allows as their value: a list, or text on the next lines.
MADE_KEYS = re.compile(r"^(?:trigger|description|globs?):.*\n(?:(?:[ \t]+|- ).*\n|\n(?=[ \t]))*", re.MULTILINE)


# ---------------------------------------------------------------- text


def read(path: Path) -> str:
    """The text with `\\n` line ends and no byte order mark, whatever git or an editor made of them."""
    return path.read_text(encoding="utf-8-sig")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split(text: str) -> tuple[str, str]:
    """The frontmatter's lines and the text after it."""
    match = re.match(r"---\n(.*?\n)---\n", text, re.DOTALL)
    return (match[1], text[match.end():]) if match else ("", text)


def yaml_value(head: str, key: str) -> str:
    match = re.search(rf"^{key}:[ \t]*(\S.*)$", head, re.MULTILINE)
    value = match[1].strip() if match else ""
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


def yaml_list(head: str, key: str) -> list[str]:
    match = re.search(rf"^{key}:[ \t]*\n((?:[ \t]+- .+\n)+)", head, re.MULTILINE)
    return [line.split("- ", 1)[1].strip().strip("\"'") for line in match[1].splitlines()] if match else []


def quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)  # a JSON string is a valid YAML one, too


# ---------------------------------------------------------------- what Antigravity needs


def with_trigger(text: str) -> str:
    """A rules file that both load on demand: Claude by `paths:`, Gemini by the description that it always sees.

    Not `trigger: glob`: Antigravity's CLI 1.6.4 never loads such a rule and doesn't mention it either.
    """
    head, body = split(text)
    paths, title = yaml_list(head, "paths"), re.search(r"^# (.+)$", body, re.MULTILINE)
    if not paths or not title:
        raise ValueError("needs a `paths:` list in its frontmatter and a `# Title`")
    description = quoted(f"Read before you open or change {', '.join(paths)}: {title[1]}")
    return f"---\n{MADE_KEYS.sub('', head)}trigger: model_decision\ndescription: {description}\n---\n{body}"


def agent_for_antigravity(name: str, text: str) -> str:
    """The subagent `name` for Antigravity: its own header, and a pointer to the instructions."""
    head, _ = split(text)
    description = yaml_value(head, "description")
    if len(description) < 3:  # missing, or YAML's `>-` with the text on the next lines
        raise ValueError("needs its `description:` in the frontmatter, on one line")
    if yaml_value(head, "name") != name:
        raise ValueError("needs the file's name as its `name:`; Claude Code goes by the one, Antigravity by the other")
    if "disallowedTools:" in head:
        raise ValueError("has `disallowedTools:`, which Antigravity doesn't know: list the `tools:` it may use")
    granted = [t.strip() for t in yaml_value(head, "tools").split(",") if t.strip()] or yaml_list(head, "tools")
    if unknown := [t for t in granted if t not in TOOLS]:
        raise ValueError(f"has tools without a counterpart in TOOLS (sync_agents.py): {', '.join(unknown)}")
    tools = dict.fromkeys(theirs for ours in granted or TOOLS for theirs in TOOLS[ours])
    return "\n".join([
        "---", f"name: {name}", f"description: {quoted(description)}",
        "tools:", *(f"  - {tool}" for tool in tools),
        "model: inherit", "mainAgent: false", "subagent: true", "---",
    ]) + "\n" + agent_body(name)


def agent_body(name: str) -> str:
    text = f"""
Your instructions are in `.claude/agents/{name}.md` in this repository, the file that Claude Code uses, too. Read all
of it first and follow it as your system prompt. It names Claude Code's tools: Read, Grep and Glob are your `read_file`,
and `git grep` or `git ls-files` with `run_command`; Bash is `run_command`, Edit is `edit_file`, Write is `write_file`.
"""
    return f"<!-- Made by sync_agents.py ({digest(text)[:12]}). Edit .claude/agents/{name}.md instead. -->\n{text}"


def is_made(text: str) -> bool:
    """Whether nobody has written into a made file: its first line holds the hash of the rest."""
    body = split(text)[1]
    match = re.match(r"<!-- Made by sync_agents\.py \((\w+)\)\..* -->\n", body)
    return match is not None and digest(body[match.end():])[:12] == match[1]


# ---------------------------------------------------------------- git


def committed(root: Path, name: str) -> str | None:
    """The file's text in the last commit, or None."""
    try:
        proc = subprocess.run(
            ["git", "show", f"HEAD:{name}"], cwd=root, capture_output=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.decode("utf-8-sig", "replace").replace("\r\n", "\n") if proc.returncode == 0 else None


def git_folder(root: Path) -> Path:
    """`.git`, or `<main worktree>/.git/worktrees/<name>` in a linked worktree."""
    git = root / ".git"
    if not git.is_file():
        return git
    return (root / git.read_text(encoding="utf-8").removeprefix("gitdir:").strip()).resolve()  # it may be relative


def stamp(root: Path) -> Path | None:
    """The file in git's folder that remembers the text of the last sync."""
    git = git_folder(root)
    return git / "agents-sync" if git.is_dir() else None


# ---------------------------------------------------------------- the sync


@dataclass(slots=True)
class Sync:
    """One run: the files it changed (with `dry`: would change) and what needs a decision."""

    root: Path
    dry: bool = False
    changed: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def text(self, name: str) -> str | None:
        """The file's text, or None when it is missing or, which is a problem, damaged."""
        try:
            text = read(self.root / name)
        except FileNotFoundError:
            return None
        except UnicodeDecodeError:
            text = "\0"
        if "\0" in text:
            self.problems.append(f"{name} is not UTF-8 throughout, so nothing was done with it. Repair it (in Windows "
                                 "PowerShell, use Add-Content, Set-Content or Out-File with `-Encoding utf8`)")
            return None
        return text

    def put(self, name: str, text: str) -> None:
        path = self.root / name
        data = text.encode("utf-8")
        if path.is_file() and path.read_bytes().replace(b"\r\n", b"\n") == data:
            return
        if name not in self.changed:
            self.changed.append(name)
        if not self.dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def instructions(self, edited: str | None, source: str | None) -> None:
        """Copy the newest of the three instruction files to the other two."""
        texts = {name: text for name in INSTRUCTIONS if (text := self.text(name)) is not None}
        if empty := [name for name, text in texts.items() if not text.strip()]:
            self.problems.append(f"{', '.join(empty)}: empty. Delete it to get the text of the others, or restore it")
        if self.problems:
            return
        if not texts:
            self.problems.append("CLAUDE.md, GEMINI.md and AGENTS.md are missing")
            return
        mark = stamp(self.root)
        last = mark.read_text(encoding="utf-8") if mark and mark.is_file() else ""
        if source is None and len(set(texts.values())) > 1:
            # Old is what all three held at the last sync or in the last commit; the rest is somebody's edit. A commit
            # in which they differ says nothing: someone without the hooks changed only one of them.
            heads = {digest(text) for name in INSTRUCTIONS if (text := committed(self.root, name))}
            known = {last} | (heads if len(heads) == 1 else set())
            new = [name for name, text in texts.items() if name == edited or digest(text) not in known]
            if len({texts[name] for name in new}) != 1:
                self.problems.append(
                    "CLAUDE.md, GEMINI.md and AGENTS.md must hold one text. They differ, and it isn't clear which is "
                    f"the newest. Bring everything together in one of them, then: {COMMAND} --from <that file>"
                )
                return
            source = new[0]
        source = source or next(iter(texts))
        if source not in texts:
            self.problems.append(f"{source} doesn't exist")
            return
        copied = digest(self.copy(source, texts[source]))
        if mark and not self.dry and last != copied:
            mark.write_text(copied, encoding="utf-8")

    def copy(self, source: str, text: str) -> str:
        """Write `text` into the other two, never into `source`: the next edit of it may have come in the meantime.

        Returns the text that all three hold in the end, as far as this run knows.
        """
        while True:
            for name in INSTRUCTIONS:
                if name != source:
                    self.put(name, text)
            latest = text if self.dry else read(self.root / source)
            if latest == text or not latest.strip():
                return text
            text = latest

    def rules(self) -> None:
        for path in sorted((self.root / ".claude" / "rules").glob("*.md")):
            name = f".claude/rules/{path.name}"
            if (text := self.text(name)) is None:
                continue
            try:
                self.put(name, with_trigger(text))
            except ValueError as exc:
                self.problems.append(f"{name} {exc}")

    def agents(self) -> None:
        wanted: dict[str, str] = {}
        for path in sorted((self.root / ".claude" / "agents").glob("*.md")):
            name = f".claude/agents/{path.name}"
            if (text := self.text(name)) is None:
                continue
            try:
                wanted[path.name] = agent_for_antigravity(path.stem, text)
            except ValueError as exc:
                self.problems.append(f"{name} {exc}")
        for path in sorted((self.root / ".agents" / "agents").glob("*.md")):
            name = f".agents/agents/{path.name}"
            if not is_made(self.text(name) or ""):
                wanted.pop(path.name, None)  # keep the text
                self.problems.append(f"{name} is a made file: put its instructions into .claude/agents/{path.name}, "
                                     "with Claude Code's header, and delete it")
            elif not (self.root / ".claude" / "agents" / path.name).is_file():
                self.changed.append(name)
                if not self.dry:
                    path.unlink()
        for file, text in wanted.items():
            self.put(f".agents/agents/{file}", text)

    def strays(self) -> None:
        for pattern, (program, advice) in STRAYS.items():
            for path in sorted(self.root.glob(pattern)):
                self.problems.append(f"{program} can't see {path.relative_to(self.root).as_posix()}: {advice}")


def sync(root: Path = ROOT, *, edited: str | None = None, source: str | None = None, dry: bool = False) -> Sync:
    """Bring everything in step. `edited`: the file an edit just changed; `source`: take this instruction file."""
    run = Sync(root, dry)
    run.instructions(edited if edited in INSTRUCTIONS else None, source)
    run.rules()
    run.agents()
    run.strays()
    if edited and edited.startswith(".agents/agents/") and edited in run.changed:
        run.problems.append(f"{edited} is a made file, so the edit was taken back: change "
                            f"{edited.replace('.agents', '.claude', 1)} instead (or TOOLS in sync_agents.py)")
    return run


def main() -> int:
    parser = argparse.ArgumentParser(description="One setup for Claude Code and Gemini.")
    parser.add_argument("--check", action="store_true", help="change nothing, only say what is out of step")
    parser.add_argument("--from", dest="source", choices=INSTRUCTIONS, help="the file whose text the other two get")
    args = parser.parse_args()
    run = sync(ROOT, source=args.source, dry=args.check)
    for name in run.changed:
        print(f"{'out of step' if args.check else 'updated'}: {name}")
    for problem in run.problems:
        print(f"to decide: {problem}")
    if not run.changed and not run.problems:
        print("everything is in step")
    return 1 if run.problems or (args.check and run.changed) else 0


if __name__ == "__main__":
    sys.exit(main())
