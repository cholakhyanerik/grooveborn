"""Claude Code and Gemini (Antigravity) share one setup: rules, skills, subagents, hooks and memory (CLAUDE.md)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / ".claude" / "hooks"))  # as the hooks do it themselves
import antigravity_hooks
import stop_check
import sync_agents

HOOKS_JSON = json.loads((ROOT / ".agents" / "hooks.json").read_text(encoding="utf-8"))["grooveborn"]
SKILLS = sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md"))
CUT_AFTER = 24_000  # bytes that Antigravity reads of a rules, instruction or skill file


# ---------------------------------------------------------------- this repo


def test_everything_is_in_step():
    run = sync_agents.sync(ROOT, dry=True)
    assert not run.changed and not run.problems, f"run `{sync_agents.COMMAND}`"


def test_the_instruction_files_hold_one_text():
    assert len({sync_agents.read(ROOT / name) for name in sync_agents.INSTRUCTIONS}) == 1


@pytest.mark.parametrize("kind", ["rules", "skills"])
def test_antigravity_loads_the_folders_of_claude_code(kind):
    manifest = json.loads((ROOT / ".agents" / f"{kind}.json").read_text(encoding="utf-8"))
    assert manifest == {"entries": [{"path": f".claude/{kind}"}]}
    assert any((ROOT / ".claude" / kind).iterdir())


@pytest.mark.parametrize(
    "path",
    [*(ROOT / name for name in sync_agents.INSTRUCTIONS), *sorted((ROOT / ".claude" / "rules").glob("*.md")), *SKILLS],
    ids=lambda p: p.relative_to(ROOT).as_posix(),
)
def test_antigravity_reads_the_whole_file(path):
    size = len(sync_agents.read(path).encode("utf-8"))
    assert size <= CUT_AFTER, f"{path.name} has {size} bytes: Antigravity drops everything after {CUT_AFTER}"


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.parent.name)
def test_a_skill_has_what_both_programs_need(skill):
    head, body = sync_agents.split(sync_agents.read(skill))
    assert sync_agents.yaml_value(head, "name") == skill.parent.name
    assert 20 <= len(sync_agents.yaml_value(head, "description")) <= 1024
    assert "$ARGUMENTS" not in body, "Antigravity doesn't fill it in; Claude Code adds the arguments at the end anyway"


# ---------------------------------------------------------------- the sync


RULE = '---\npaths:\n  - "src/**"\n  - "a.txt"\n---\n\n# Audio (rule 3)\nText.\n'
AGENT = "---\nname: helper\ndescription: Helps. Use for tests.\ntools: Read, Bash\nmodel: inherit\n---\nDo it well.\n"


@pytest.fixture
def repo(tmp_path):
    """A committed repo in step, with one rules file and one subagent."""
    root = tmp_path / "repo"
    for name, text in {
        "CLAUDE.md": "old\n", ".claude/rules/audio.md": RULE, ".claude/agents/helper.md": AGENT,
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    git(root, "init", "-q", "-b", "main")
    assert not sync_agents.sync(root).problems
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "x")
    return root


def git(root: Path, *args: str) -> None:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    subprocess.run(["git", *identity, *args], cwd=root, check=True, capture_output=True)


def write(root: Path, name: str, text: str) -> None:
    (root / name).write_text(text, encoding="utf-8", newline="\n")


def instructions(root: Path) -> list[str]:
    return [sync_agents.read(root / name) for name in sync_agents.INSTRUCTIONS]


def test_the_first_sync_makes_what_is_missing(repo):
    assert instructions(repo) == ["old\n"] * 3
    assert (repo / ".agents" / "agents" / "helper.md").is_file()
    run = sync_agents.sync(repo)
    assert not run.changed and not run.problems


@pytest.mark.parametrize("name", sync_agents.INSTRUCTIONS)
@pytest.mark.parametrize("told", [True, False], ids=["by the hook", "by hand"])
def test_an_edit_of_any_instruction_file_reaches_the_others(repo, name, told):
    for text in ("new\n", "newer\n"):  # the second edit starts from a text that no commit has
        write(repo, name, text)
        assert not sync_agents.sync(repo, edited=name if told else None).problems
        assert instructions(repo) == [text] * 3


def test_the_same_edit_in_two_files_counts_as_one(repo):
    """Gemini sees GEMINI.md and AGENTS.md and may change both: the older CLAUDE.md must not win."""
    write(repo, "GEMINI.md", "new\n")
    write(repo, "AGENTS.md", "new\n")
    assert not sync_agents.sync(repo).problems
    assert instructions(repo) == ["new\n"] * 3


@pytest.mark.parametrize("edited", [None, "CLAUDE.md"])
def test_two_different_edits_are_never_overwritten(repo, edited):
    write(repo, "CLAUDE.md", "by Claude\n")
    write(repo, "GEMINI.md", "by Gemini\n")
    run = sync_agents.sync(repo, edited=edited)
    assert len(run.problems) == 1 and "--from" in run.problems[0]
    assert instructions(repo) == ["by Claude\n", "by Gemini\n", "old\n"]
    write(repo, "GEMINI.md", "by both\n")
    assert not sync_agents.sync(repo, source="GEMINI.md").problems
    assert instructions(repo) == ["by both\n"] * 3


def test_a_commit_of_only_one_file_counts_as_an_edit(repo):
    """Someone without the hooks changed AGENTS.md; after the pull it must not pass for the old text."""
    write(repo, "AGENTS.md", "by a stranger\n")
    git(repo, "commit", "-qam", "x")
    write(repo, "CLAUDE.md", "by Claude\n")
    run = sync_agents.sync(repo, edited="CLAUDE.md")
    assert run.problems and instructions(repo) == ["by Claude\n", "old\n", "by a stranger\n"]
    write(repo, "CLAUDE.md", "old\n")
    assert not sync_agents.sync(repo).problems
    assert instructions(repo) == ["by a stranger\n"] * 3


def test_without_a_last_sync_the_commit_tells_what_is_old(repo):
    """A new clone has no hash of a last sync yet."""
    sync_agents.stamp(repo).unlink()
    write(repo, "GEMINI.md", "new\n")
    assert not sync_agents.sync(repo).problems
    assert instructions(repo) == ["new\n"] * 3


@pytest.mark.parametrize("data", [b"", b"\n \n", b"- a rule\n" + "- a new rule\r\n".encode("utf-16-le")])
def test_an_emptied_or_damaged_file_is_never_copied(repo, data):
    """`sed … X > X` empties a file, and Windows PowerShell's `>>` adds UTF-16 to it."""
    (repo / "GEMINI.md").write_bytes(data)
    run = sync_agents.sync(repo, edited="GEMINI.md")
    assert len(run.problems) == 1 and "GEMINI.md" in run.problems[0]
    assert [(repo / name).read_bytes() for name in sync_agents.INSTRUCTIONS] == [b"old\n", data, b"old\n"]


def test_an_edit_during_the_sync_is_not_lost(repo, monkeypatch):
    """Hooks of parallel edits overlap: while one copies the first text, the file already holds the second."""
    real = sync_agents.Sync.put
    edits = ["second\n"]

    def put(run, name, text):
        if edits:
            write(repo, "CLAUDE.md", edits.pop())
        real(run, name, text)

    monkeypatch.setattr(sync_agents.Sync, "put", put)
    write(repo, "CLAUDE.md", "first\n")
    assert not sync_agents.sync(repo, edited="CLAUDE.md").problems
    assert instructions(repo) == ["second\n"] * 3


def test_an_edit_right_after_the_copy_is_still_the_newest(repo, monkeypatch):
    real = sync_agents.Sync.copy

    def copy(run, source, text):
        copied = real(run, source, text)
        write(repo, "CLAUDE.md", "second\n")  # its own hook hasn't started yet
        return copied

    monkeypatch.setattr(sync_agents.Sync, "copy", copy)
    write(repo, "CLAUDE.md", "first\n")
    sync_agents.sync(repo, edited="CLAUDE.md")
    monkeypatch.undo()
    assert not sync_agents.sync(repo).problems
    assert instructions(repo) == ["second\n"] * 3


def test_an_undone_edit_is_an_edit_too(repo):
    write(repo, "CLAUDE.md", "new\n")
    sync_agents.sync(repo, edited="CLAUDE.md")
    write(repo, "CLAUDE.md", "old\n")
    assert not sync_agents.sync(repo, edited="CLAUDE.md").problems
    assert instructions(repo) == ["old\n"] * 3


def test_line_ends_and_byte_order_marks_are_no_edit(repo):
    (repo / "CLAUDE.md").write_bytes(b"old\r\n")
    assert not sync_agents.sync(repo, dry=True).changed
    (repo / "GEMINI.md").write_bytes(b"\xef\xbb\xbfold\n")
    assert sync_agents.sync(repo).changed == ["GEMINI.md"]
    assert (repo / "GEMINI.md").read_bytes() == b"old\n"


@pytest.mark.parametrize("name", ["GEMINI.md", ".claude/rules/audio.md", ".agents/agents/helper.md"])
def test_a_file_in_another_encoding_is_reported_and_kept(repo, name):
    data = "новое\n".encode("utf-16")  # Windows PowerShell's `>`
    (repo / name).write_bytes(data)
    assert any(name in p for p in sync_agents.sync(repo).problems)
    assert (repo / name).read_bytes() == data
    assert sync_agents.read(repo / "CLAUDE.md") == "old\n"


def test_a_dry_run_changes_nothing(repo):
    mark = sync_agents.stamp(repo).read_text(encoding="utf-8")
    write(repo, "CLAUDE.md", "new\n")
    (repo / ".claude" / "agents" / "helper.md").unlink()
    assert sync_agents.sync(repo, dry=True).changed == ["GEMINI.md", "AGENTS.md", ".agents/agents/helper.md"]
    assert instructions(repo) == ["new\n", "old\n", "old\n"]
    assert (repo / ".agents" / "agents" / "helper.md").is_file()
    assert sync_agents.stamp(repo).read_text(encoding="utf-8") == mark


def test_the_command_line(repo, monkeypatch, capsys):
    monkeypatch.setattr(sync_agents, "ROOT", repo)

    def run(*args: str) -> tuple[int, str]:
        monkeypatch.setattr(sys, "argv", ["sync_agents.py", *args])
        return sync_agents.main(), capsys.readouterr().out

    assert run("--check") == (0, "everything is in step\n")
    write(repo, "CLAUDE.md", "by Claude\n")
    assert run("--check") == (1, "out of step: GEMINI.md\nout of step: AGENTS.md\n")
    write(repo, "GEMINI.md", "by Gemini\n")
    code, out = run()
    assert code == 1 and out.startswith("to decide:")
    assert run("--from", "GEMINI.md") == (0, "updated: CLAUDE.md\nupdated: AGENTS.md\n")
    assert instructions(repo) == ["by Gemini\n"] * 3


def test_a_rules_file_gets_the_trigger_that_gemini_needs(repo):
    text = sync_agents.read(repo / ".claude" / "rules" / "audio.md")
    head, body = sync_agents.split(text)
    assert sync_agents.yaml_list(head, "paths") == ["src/**", "a.txt"]
    assert sync_agents.yaml_value(head, "trigger") == "model_decision"
    assert json.loads(re.search(r"^description: (.+)$", head, re.MULTILINE)[1]) == (
        "Read before you open or change src/**, a.txt: Audio (rule 3)"
    )
    assert body == "\n# Audio (rule 3)\nText.\n"
    assert sync_agents.with_trigger(text) == text


def test_keys_that_gemini_wrote_are_replaced():
    folded = '---\ntrigger: glob\nglobs: "*.py"\ndescription: >-\n  Two\n  lines.\npaths:\n  - "x/**"\n---\n# T\n'
    description = '"Read before you open or change x/**: T"'
    made = f'---\npaths:\n  - "x/**"\ntrigger: model_decision\ndescription: {description}\n---\n# T\n'
    assert sync_agents.with_trigger(folded) == made
    listed = '---\nglobs:\n- "*.py"\n- "*.md"\ndescription: |\n  One\n\n  three.\npaths:\n  - "x/**"\n---\n# T\n'
    assert sync_agents.with_trigger(listed) == made


def test_a_rules_file_without_paths_is_reported(repo):
    write(repo, ".claude/rules/new.md", "---\ntrigger: always_on\n---\n# New\n")
    assert any("new.md needs a `paths:`" in p for p in sync_agents.sync(repo).problems)


def test_a_subagent_gets_antigravitys_tools_and_the_sessions_model(repo):
    head, body = sync_agents.split(sync_agents.read(repo / ".agents" / "agents" / "helper.md"))
    assert sync_agents.yaml_list(head, "tools") == ["read_file", "run_command", "manage_task"]
    assert sync_agents.yaml_value(head, "description") == "Helps. Use for tests."
    assert sync_agents.yaml_value(head, "model") == "inherit"
    assert "effort" not in head
    assert ".claude/agents/helper.md" in body and "Do it well." not in body


@pytest.mark.parametrize(
    "old, new",
    [
        ("Read, Bash", "Read, Telepathy"),
        ("description: Helps. Use for tests.", "description: >-\n  On two lines."),
        ("name: helper", "name: aide"),
        ("tools: Read, Bash", "disallowedTools: Write"),
    ],
)
def test_a_subagent_that_antigravity_couldnt_run_is_reported(repo, old, new):
    write(repo, ".claude/agents/helper.md", AGENT.replace(old, new))
    assert any(".claude/agents/helper.md" in p for p in sync_agents.sync(repo).problems)


def test_made_subagents_follow_a_rename(repo):
    (repo / ".claude" / "agents" / "helper.md").unlink()
    write(repo, ".claude/agents/aide.md", AGENT.replace("name: helper", "name: aide"))
    assert not sync_agents.sync(repo).problems
    assert [p.name for p in (repo / ".agents" / "agents").iterdir()] == ["aide.md"]


def test_text_written_into_a_made_file_is_kept_and_reported(repo):
    made = repo / ".agents" / "agents" / "helper.md"
    made.write_text(sync_agents.read(made) + "\nAlso check the docs.\n", encoding="utf-8")
    for _ in ("as it is", "and committed"):
        run = sync_agents.sync(repo)
        assert any("helper.md is a made file" in p for p in run.problems)
        assert "Also check the docs." in sync_agents.read(made)
        git(repo, "commit", "-qam", "x", "--allow-empty")


def test_made_files_follow_a_new_text_of_the_script(repo, monkeypatch):
    real = sync_agents.agent_body
    monkeypatch.setattr(sync_agents, "digest", lambda text, real=sync_agents.digest: real(text))
    monkeypatch.setattr(sync_agents, "agent_body", lambda name: body(real(name) + "Be brief.\n"))

    def body(text: str) -> str:
        rest = text.split("\n", 1)[1]
        return f"<!-- Made by sync_agents.py ({sync_agents.digest(rest)[:12]}). Edit x instead. -->\n{rest}"

    assert not sync_agents.sync(repo).problems
    assert "Be brief." in sync_agents.read(repo / ".agents" / "agents" / "helper.md")


def test_an_edited_header_of_a_made_file_is_taken_back_aloud(repo):
    made = repo / ".agents" / "agents" / "helper.md"
    made.write_text(sync_agents.read(made).replace("  - manage_task\n", ""), encoding="utf-8")
    run = sync_agents.sync(repo, edited=".agents/agents/helper.md")
    assert any("taken back" in p for p in run.problems)
    assert "manage_task" in sync_agents.read(made)


@pytest.mark.parametrize(
    "name, program",
    [
        (".agents/rules/x.md", "Claude Code"),
        (".agents/skills/x/SKILL.md", "Claude Code"),
        (".agents/agents/x/agent.md", "Claude Code"),
        (".agents/workflows/x.md", "Claude Code"),
        (".agents/AGENTS.md", "Claude Code"),
        (".agent/rules", "Claude Code"),
        ("_agents/skills", "Claude Code"),
        (".claude/CLAUDE.md", "Gemini"),
        (".claude/rules/sub/x.md", "Gemini"),
        (".claude/agents/sub/x.md", "Gemini"),
        (".claude/commands/x.md", "Gemini"),
    ],
)
def test_what_only_one_of_them_would_see_is_reported_and_kept(repo, name, program):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\nname: x\n---\nImportant.\n", encoding="utf-8")
    assert any(p.startswith(f"{program} can't see {name}") for p in sync_agents.sync(repo).problems)
    assert path.is_file()


def test_a_subagent_that_gemini_wrote_is_reported_and_kept(repo):
    path = repo / ".agents" / "agents" / "expert.md"
    path.write_text("---\nname: expert\ndescription: Knows it.\n---\nImportant.\n", encoding="utf-8")
    for _ in ("as it is", "and committed"):
        assert any(".agents/agents/expert.md" in p for p in sync_agents.sync(repo).problems)
        assert path.is_file()
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "--allow-empty", "-m", "x")


# ---------------------------------------------------------------- Antigravity's hooks


MAIN = {"conversationId": "a", "rootConversationId": "a"}
SUBAGENT = {"conversationId": "b", "rootConversationId": "a"}
FINISHED = {"terminationReason": "NO_TOOL_CALL", "fullyIdle": True, "continuationActive": False}


def ask(kind: str, event: dict) -> dict:
    return antigravity_hooks.answer(kind, json.dumps(event).encode())


def tool(name: str, **args: str) -> dict:
    return MAIN | {"toolCall": {"name": name, "args": args}, "result": "Made 1 replacement.", "error": ""}


def handlers(event: str) -> list[dict]:
    """The commands of an event. Those of tools sit one level deeper, beside their `matcher`."""
    return [handler for entry in HOOKS_JSON[event] for handler in entry.get("hooks", [entry])]


def test_hooks_json_runs_every_check():
    kinds = {event: [h["command"].rsplit(" ", 1)[1] for h in handlers(event)] for event in HOOKS_JSON}
    assert kinds == {
        "SessionStart": ["session-start"],
        "PreToolUse": ["before-tool"],
        "PostToolUse": ["after-edit"],
        "Stop": ["stop"],
    }
    assert {kind for group in kinds.values() for kind in group} == set(antigravity_hooks.ANSWERS)
    assert handlers("Stop")[0]["timeout"] > stop_check.TEST_TIMEOUT


def test_the_guard_sees_every_tool_that_runs_commands_or_touches_files():
    before, after = (set(HOOKS_JSON[event][0]["matcher"].split("|")) for event in ("PreToolUse", "PostToolUse"))
    assert {"run_command", "manage_task", "read_file", "edit_file", "write_file"} <= before
    assert {"edit_file", "write_file"} <= after <= before


def test_hooks_json_works_in_this_systems_shell(monkeypatch):
    """Antigravity runs the line with `cmd` or `sh` in `.agents/`; a failure there would switch the guard off unseen."""
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    proc = subprocess.run(
        handlers("PreToolUse")[0]["command"], shell=True, cwd=ROOT / ".agents", check=False, capture_output=True,
        timeout=60, input=json.dumps(tool("run_command", CommandLine="pip install x")).encode(),
    )
    assert proc.returncode == 0, proc.stderr.decode(errors="replace")
    assert json.loads(proc.stdout)["decision"] == "deny"


@pytest.mark.parametrize("file", [".claude/settings.json", ".agents/hooks.json"])
def test_hooks_ask_for_the_projects_python(file):
    """`--no-config` hides `.python-version` from uv: before the first `uv sync` it would take any Python it finds."""
    minor = ".".join((ROOT / ".python-version").read_text(encoding="utf-8").split(".")[:2])
    commands = re.findall(r'"command": "(.+)"', (ROOT / file).read_text(encoding="utf-8"))
    assert commands and all(f"uv run --no-project --no-config --python {minor} " in command for command in commands)


def test_the_guard_of_claude_code_waits_for_no_download():
    """Without the project's Python uv then ends with 2 at once, which blocks the command. A late guard lets it through."""
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    (start,) = [hook["command"] for entry in settings["hooks"]["PreToolUse"] for hook in entry["hooks"]]
    assert "guard.py" in start and " --no-python-downloads " in start


@pytest.mark.parametrize(
    "event, decision",
    [
        (tool("run_command", CommandLine="git push --force"), "deny"),
        (tool("run_command", CommandLine="cat .env"), "deny"),
        (tool("run_command", CommandLine="uv run pytest"), "allow"),
        (tool("run_command", CommandLine="cat store.env", Cwd=str(ROOT / "packaging" / "windows")), "deny"),
        (tool("run_command", CommandLine="cat store.env") | {"cwd": str(ROOT / "packaging" / "windows")}, "deny"),
        (tool("manage_task", Action="send_input", Input="git push --force\n"), "deny"),
        (tool("manage_task", Action="list"), "allow"),
        (tool("read_file", Path=str(ROOT / "packaging" / "windows" / "store.env")), "deny"),
        (tool("read_file", Path=(ROOT / ".env").as_uri()), "deny"),
        (tool("view_file", AbsolutePath=str(ROOT / ".env")), "deny"),
        (tool("write_file", Path=str(ROOT / "packaging" / "windows" / "store.env"), Content="X=1"), "deny"),
        (tool("read_file", Path=str(ROOT / "README.md")), "allow"),
        (tool("write_file", Path=str(ROOT / "new.md"), Content="x"), "allow"),
        (MAIN | {"toolCall": {"name": "run_command"}}, "force_ask"),  # nothing to check: not an approval
        (tool("read_file"), "force_ask"),
    ],
)
def test_gemini_gets_the_same_guard(event, decision, monkeypatch):
    monkeypatch.setattr(antigravity_hooks.guard, "ROOT", ROOT)
    answer = ask("before-tool", event)
    assert answer["decision"] == decision
    assert ("reason" in answer) == (decision != "allow")


def test_gemini_writes_powershell_on_windows(monkeypatch):
    shells = []
    monkeypatch.setattr(antigravity_hooks.guard, "check_command", lambda command, shell, cwd: shells.append(shell))
    ask("before-tool", tool("run_command", CommandLine="x"))
    assert shells == ["powershell" if sys.platform == "win32" else "bash"]


def test_a_failed_check_never_looks_like_a_good_one(monkeypatch, capsys):
    def broken(*args):
        raise SyntaxError("a hook that somebody just broke")

    # not `ask`: that accepts an old "always allow"
    assert antigravity_hooks.answer("before-tool", b"no json")["decision"] == "force_ask"
    monkeypatch.setattr(antigravity_hooks.post_edit_check, "check", broken)
    monkeypatch.setattr(antigravity_hooks.stop_check, "check", broken)
    text = ask("after-edit", tool("edit_file", Path="x"))["overwriteResult"]
    assert text.startswith("Made 1 replacement.") and "SyntaxError" in text
    stopped = ask("stop", MAIN | FINISHED)
    assert stopped["decision"] == "continue" and "SyntaxError" in stopped["reason"]
    assert ask("stop", MAIN | FINISHED | {"continuationActive": True}) == {"decision": "allow"}  # no endless loop
    assert "SyntaxError" in capsys.readouterr().err


def test_problems_of_an_edit_are_added_to_the_tools_result(tmp_path, monkeypatch):
    monkeypatch.setattr(antigravity_hooks.post_edit_check, "ROOT", tmp_path)
    write(tmp_path, "bad.py", "def f(:\n")
    write(tmp_path, "good.py", "x = 1\n")
    text = ask("after-edit", tool("edit_file", Path=str(tmp_path / "bad.py")))["overwriteResult"]
    assert text.startswith("Made 1 replacement.") and "bad.py:1" in text
    assert ask("after-edit", tool("edit_file", Path=str(tmp_path / "good.py"))) == {}
    assert ask("after-edit", tool("edit_file", Path=str(tmp_path / "bad.py")) | {"error": "no such text"}) == {}


@pytest.mark.parametrize(
    "event, checked",
    [
        (MAIN | FINISHED, True),
        (SUBAGENT | FINISHED, False),
        (MAIN | FINISHED | {"continuationActive": True}, False),
        (MAIN | FINISHED | {"fullyIdle": False}, False),
        (MAIN | FINISHED | {"terminationReason": "USER_CANCELED"}, False),
    ],
)
def test_gemini_is_sent_back_only_from_a_finished_turn(event, checked, monkeypatch):
    monkeypatch.setattr(antigravity_hooks.stop_check, "check", lambda: "Tests fail.")
    expected = {"decision": "continue", "reason": "Tests fail."} if checked else {"decision": "allow"}
    assert ask("stop", event) == expected


@pytest.fixture
def claude_config(tmp_path, monkeypatch):
    """An empty Claude Code folder instead of the user's."""
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    return folder


def said_at_start() -> str:
    return ask("session-start", MAIN)["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_gemini_starts_with_the_report_and_the_shared_memory(repo, claude_config, monkeypatch):
    monkeypatch.setattr(antigravity_hooks.session_start, "report", lambda: "THE REPORT")
    monkeypatch.setattr(antigravity_hooks, "ROOT", repo)
    folder = claude_config / "notes"  # the usual folder's name repeats the whole path: too long for Windows in here
    write(claude_config, "settings.json", json.dumps({"autoMemoryDirectory": str(folder)}))
    text = said_at_start()
    assert "THE REPORT" in text and str(folder) in text and "(no notes yet)" in text and "run_command" in text
    folder.mkdir()
    write(folder, "MEMORY.md", "- [Երեք լեզու](a.md) - note\n" * 300)
    assert said_at_start().count("Երեք լեզու") == 200
    # as Windows PowerShell's Add-Content writes it
    (folder / "MEMORY.md").write_bytes("- a note\n- d\u00e9j\u00e0 vu\n".encode("cp1252"))
    monkeypatch.setattr(antigravity_hooks.session_start, "report", lambda: 1 / 0)
    text = said_at_start()  # a broken part doesn't take the others with it
    assert "- a note" in text and "ZeroDivisionError" in text and "run_command" in text
    assert ask("session-start", SUBAGENT) == {}


def test_the_report_is_ready_before_the_hooks_time_is_up(monkeypatch):
    """One after the other, the two slow checks could outlast the hook, and the memory would be lost with the report."""
    both, seconds = threading.Barrier(2, timeout=20), []

    def run(*args: str, timeout: float = 0) -> tuple[int, str]:
        if args[:2] in {("uv", "tree"), ("uv", "audit")}:
            seconds.append(timeout)
            both.wait()  # raises unless the other one runs at the same time
        return -1, ""

    monkeypatch.setattr(antigravity_hooks.session_start, "run", run)
    monkeypatch.setattr(antigravity_hooks.session_start, "uv_status", lambda: "")
    assert "CLAUDE.md: " in antigravity_hooks.session_start.report()
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    claude = settings["hooks"]["SessionStart"][0]["hooks"][0]["timeout"]
    assert len(seconds) == 2 and max(seconds) + 15 <= min(claude, handlers("SessionStart")[0]["timeout"])


def test_the_memory_is_claude_codes_own_folder(repo, claude_config, tmp_path):
    slug = re.sub("[^A-Za-z0-9]", "-", str(repo))  # C:\\dev\\grooveborn -> C--dev-grooveborn
    assert antigravity_hooks.memory_folder(repo) == claude_config / "projects" / slug / "memory"
    git(repo, "worktree", "add", "-q", str(tmp_path / "second"))
    assert antigravity_hooks.memory_folder(tmp_path / "second") == antigravity_hooks.memory_folder(repo)
    relative = tmp_path / "third"  # git's `worktree.useRelativePaths`
    relative.mkdir()
    write(relative, ".git", "gitdir: ../repo/.git/worktrees/second\n")
    assert antigravity_hooks.memory_folder(relative) == antigravity_hooks.memory_folder(repo)


def test_the_memory_follows_the_users_settings(repo, claude_config, tmp_path, monkeypatch):
    write(repo, ".claude/settings.json", json.dumps({"autoMemoryDirectory": str(repo)}))
    usual = antigravity_hooks.memory_folder(repo)
    assert usual.parent.parent == claude_config / "projects"  # a repo doesn't choose the folder: it is public
    write(claude_config, "settings.json", json.dumps({"autoMemoryDirectory": "~/notes"}))
    assert antigravity_hooks.memory_folder(repo) == Path.home() / "notes"
    write(repo, ".claude/settings.local.json", json.dumps({"autoMemoryDirectory": str(tmp_path / "mine")}))
    assert antigravity_hooks.memory_folder(repo) == tmp_path / "mine"
    write(repo, ".claude/settings.json", json.dumps({"autoMemoryEnabled": False}))
    assert antigravity_hooks.memory_folder(repo) is None
    monkeypatch.setattr(antigravity_hooks, "ROOT", repo)
    assert "switched off" in antigravity_hooks.memory()
