"""The Claude Code hooks in .claude/hooks/ block what CLAUDE.md forbids and let normal work through."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).parents[1] / ".claude" / "hooks"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"hook_{name}", HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


guard = load("guard")
post_edit = load("post_edit_check")

BLOCKED = [
    "pip install numpy",
    "python -m pip install numpy",
    "py -m venv .venv",
    "poetry add numpy",
    "conda install numpy",
    "uv pip install numpy",
    "uv venv",
    "git push --force",
    "git push -f origin main",
    "git push --force-with-lease",
    "git push origin +main",
    "git -C repo push --force",
    "git reset --hard HEAD~1",
    "git clean -fdx",
    "git clean -X",
    "git stash clear",
    "git checkout -- .",
    "git restore .",
    "git commit --no-verify -m x",
    "git commit -n -m x",
    "rm -rf .git",
    "rm -rf /",
    "rm -rf ~",
    "Remove-Item -Recurse -Force C:\\",
    "cd src && git push --force",
    "echo ok; pip install x",
    "bash -c 'git push --force'",
    "powershell -NoProfile -Command \"git push -f\"",
    "FOO=1 pip install x",
    "sudo pip install x",
    # found in review: nested shells, prefixes, continuations, heredocs fed to a shell
    "bash -lc 'git push --force'",
    "cmd /c git push --force",
    "bash <<'EOF'\ngit push --force\nEOF",
    "git push origin main \\\n  --force",
    "env -i git push --force",
    "timeout 60 git push -f",
    "python3.15 -m pip install x",
    "pip3.15 install x",
    "python -mpip install x",
    "uv -q pip install x",
    "uv --quiet venv",
    "uv run pip install x",
    "uv run --no-project python -m pip install x",
    "git commit -nm x",
    "git push --delete origin main",
    "git push origin :main",
    "git push origin --delete v0.1.0",
    "rm -rf /*",
    "rm -rf ./*",
    "rm -rf ~/*",
    "rm -rf /c",
    "rm -rf C:/dev/grooveborn/.git",
]
BLOCKED_POWERSHELL = [
    "Remove-Item -Recurse -Force .\\.git",
    "Remove-Item -Recurse -Force C:\\dev\\grooveborn\\.git",
    "Remove-Item -Recurse -Force C:\\",
    "C:\\Python315\\Scripts\\pip.exe install x",
    "git push origin main `\n  --force",
    "rd /s /q .git",
]
ALLOWED = [
    "uv run pytest -q",
    "uv sync",
    "uv add 'numpy>=2.5'",
    "uv pip list",
    "py -m pip install --upgrade uv",
    "pip install -U uv",
    "git push",
    "git push -u origin main",
    "git push origin v0.2.0",
    "git reset --soft HEAD~1",
    "git clean -n",
    "git restore --staged .",
    "git checkout -b feature",
    "rm -rf build dist .pytest_cache",
    "rm .git/index.lock",
    "echo 'pip install x' > notes.txt",
    "git log --oneline -5",
    "git commit -q -F - <<'EOF'\nGuard: block pip install and git push --force\n\nbody\nEOF",
    "git commit -m @'\npip install is blocked\n'@",
    # found in review: multi-line messages and read-only queries must pass
    'git commit -m "Guard hook\n\npip install is now blocked\ngit reset --hard is blocked\nrm -rf / too"',
    "git commit -m -n",
    "pip --version",
    "pip list",
    "py -m pip show uv",
    "conda --version",
    "git push -d origin old-feature",
    "rm -rf build/*",
    "python -I -c 'print(1)'",
    "cat > notes.txt <<'EOF'\ngit push --force\nEOF",
]
ALLOWED_POWERSHELL = [
    "Remove-Item -Recurse -Force C:\\dev\\grooveborn\\build",
    "git commit -m @'\nrm -rf .git is blocked\n'@",
    "uv run pytest -q",
]


@pytest.mark.parametrize("command", BLOCKED)
def test_guard_blocks(command):
    with pytest.raises(guard.Blocked):
        guard.check_command(command, scan=False)


@pytest.mark.parametrize("command", ALLOWED)
def test_guard_allows(command):
    guard.check_command(command, scan=False)


@pytest.mark.parametrize("command", BLOCKED_POWERSHELL)
def test_guard_blocks_powershell(command):
    with pytest.raises(guard.Blocked):
        guard.check_command(command, scan=False, shell="powershell")


@pytest.mark.parametrize("command", ALLOWED_POWERSHELL)
def test_guard_allows_powershell(command):
    guard.check_command(command, scan=False, shell="powershell")


@pytest.mark.parametrize(
    "path, secret",
    [
        ("packaging/windows/store.env", True),
        (".env", True),
        (".env.local", True),
        ("certs/release.pfx", True),
        ("keys/id_ed25519", True),
        ("deploy/credentials.json", True),
        (".claude/settings.local.json", True),
        ("web/.dev.vars", True),
        (".dev.vars.production", True),
        (".wrangler/cache/wrangler-account.json", True),
        ("web/.wrangler/state/v3/cache.sqlite", True),
        ("web/node_modules/.cache/wrangler/wrangler-account.json", True),
        ("wrangler-account.json", True),
        ("web/wrangler.json", False),
        ("web/.npmrc", False),
        ("web/package-lock.json", False),
        ("packaging/windows/store.env.example", False),
        ("src/grooveborn/core/model.py", False),
        ("store/listing.md", False),
    ],
)
def test_secret_file_names(path, secret):
    assert guard.is_secret_file(path) is secret


# Built from parts, so this file never holds a token-shaped string itself.
FAKE_SECRETS = [
    "-----BEGIN " + "RSA PRIVATE KEY-----",
    "token = gh" + "p_" + "a1B2" * 9,
    "AKIA" + "ABCDEFGHIJKLMNOP",
    "key: sk-" + "ant-" + "x" * 30,
    'password = "' + "hunter2hunter2" + '"',
    "CLOUDFLARE_API_TOKEN=" + "a1B2_c3D4-" * 4,
    'oauth_token = "' + "x9Y8" * 10 + '"',  # how Wrangler's config file stores the login
    'refresh_token = "' + "z7W6" * 10 + '"',
]


@pytest.mark.parametrize("text", FAKE_SECRETS)
def test_scan_text_finds_secrets(text):
    with pytest.raises(guard.Blocked):
        guard.scan_text(text, "file.py", [])


def test_scan_text_ignores_normal_code():
    guard.scan_text("password = settings.value('pw')\nkey = spec.id\n", "file.py", [])
    guard.scan_text("No Cloudflare token lives in GitHub; CI never deploys (CLOUDFLARE_API_TOKEN unset).\n", "web.md", [])


def test_private_details_match_with_other_punctuation():
    literals = ["+374 (41) 17-68-00"]
    with pytest.raises(guard.Blocked):
        guard.scan_text("call 3744117 6800 today", "notes.md", literals)
    guard.scan_text("nothing private here", "notes.md", literals)


def test_private_patterns_file(tmp_path, monkeypatch):
    file = tmp_path / "patterns.txt"
    file.write_text("# comment\nSecret Street 5\n\n", encoding="utf-8")
    monkeypatch.setenv("GROOVEBORN_PRIVATE_PATTERNS", str(file))
    assert guard.private_patterns() == ["Secret Street 5"]


def test_scan_diff_checks_added_lines_and_names():
    with pytest.raises(guard.Blocked):
        guard.scan_diff("+++ b/packaging/windows/store.env\n+GROOVEBORN_PUBLISHER=CN=x\n", [])
    with pytest.raises(guard.Blocked):
        guard.scan_diff("+++ b/src/x.py\n+" + FAKE_SECRETS[2] + "\n", [])
    guard.scan_diff("+++ b/src/x.py\n-" + FAKE_SECRETS[2] + "\n+clean = 1\n", [])


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A throwaway repo with a pushed `main` and an upstream, as the guard sees the real one."""
    def git(*args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)  # noqa: S603, S607

    remote, work = tmp_path / "remote.git", tmp_path / "work"
    git("init", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    git("clone", str(remote), str(work), cwd=tmp_path)
    for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
        git("config", key, value, cwd=work)
    (work / "a.txt").write_text("hello\n", encoding="utf-8")
    git("add", "a.txt", cwd=work)
    git("commit", "-m", "first", cwd=work)
    git("push", "-u", "origin", "main", cwd=work)
    monkeypatch.setattr(guard, "ROOT", work)
    monkeypatch.setattr(guard, "private_patterns", lambda: ["Secret Street 5"])
    return work, lambda *args: git(*args, cwd=work)


def test_push_scan_finds_a_secret_in_unpushed_commits(repo):
    work, git = repo
    (work / "b.py").write_text("key = '" + FAKE_SECRETS[2] + "'\n", encoding="utf-8")
    git("add", "b.py")
    git("commit", "-m", "add b")
    with pytest.raises(guard.Blocked):
        guard.check_command("git push")


def test_push_scan_reads_commit_messages(repo):
    work, git = repo
    (work / "c.txt").write_text("fine\n", encoding="utf-8")
    git("add", "c.txt")
    git("commit", "-m", "moved to Secret Street 5")
    with pytest.raises(guard.Blocked):
        guard.check_command("git push")


def test_push_of_clean_commits_passes(repo):
    work, git = repo
    (work / "d.txt").write_text("fine\n", encoding="utf-8")
    git("add", "d.txt")
    git("commit", "-m", "clean")
    guard.check_command("git push")


def test_commit_scan_blocks_a_staged_binary_secret_file(repo):
    work, git = repo
    (work / "cert.pfx").write_bytes(b"\0\1\2binary")
    git("add", "-f", "cert.pfx")
    with pytest.raises(guard.Blocked):
        guard.check_command("git commit -m 'add cert'")


def test_commit_scan_reads_the_message(repo):
    with pytest.raises(guard.Blocked):
        guard.check_command("git commit -m 'note: Secret Street 5'")
    with pytest.raises(guard.Blocked):
        guard.check_command("git commit -F - <<'EOF'\n" + FAKE_SECRETS[2] + "\nEOF")


def test_post_edit_rules_file_needs_paths():
    assert post_edit.check_rule_file('---\npaths:\n  - "src/**"\n---\n# x\n') == ""
    assert post_edit.check_rule_file("---\nname: x\n---\n# x\n")
    assert post_edit.check_rule_file("# no front matter\n")


def test_post_edit_agents_inherit_model_and_effort():
    assert post_edit.check_agent("---\nname: a\nmodel: inherit\n---\n") == ""
    assert post_edit.check_agent("---\nname: a\nmodel: opus\n---\n")
    assert post_edit.check_agent("---\nname: a\nmodel: inherit\neffort: high\n---\n")


def test_post_edit_claude_md_limits():
    assert post_edit.check_claude_md("# ok\n" * 10) == ""
    assert post_edit.check_claude_md("line\n" * 401)
    assert post_edit.check_claude_md("see @docs/rules.md\n")
    assert post_edit.check_claude_md("mention `@import` in code\n") == ""


def test_post_edit_python_syntax(tmp_path):
    assert post_edit.check_python(tmp_path / "a.py", "x = 1\n") == ""
    assert post_edit.check_python(tmp_path / "a.py", "def f(:\n")


def test_cleanup_leaves_tool_folders_alone(tmp_path, monkeypatch):
    """`web/node_modules` has many `dist/` and `build/` folders that are code, not junk (rule 10)."""
    spec = importlib.util.spec_from_file_location("skill_cleanup", HOOKS.parent / "skills" / "cleanup" / "cleanup.py")
    cleanup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cleanup)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    for junk in ("build", "web/node_modules/pkg/dist", "web/node_modules/pkg/build", ".wrangler/tmp/x.log"):
        (tmp_path / junk).mkdir(parents=True)
    monkeypatch.setattr(cleanup, "ROOT", tmp_path)
    assert cleanup.find_junk() == [tmp_path / "build"]
