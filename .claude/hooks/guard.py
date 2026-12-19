"""PreToolUse hook for Bash and PowerShell: block commands that break the project's rules.

Blocked (exit code 2, the reason goes back to Claude on stderr):
- Python tooling other than uv (rule "uv only"): pip, poetry, conda, pipenv, virtualenv, pipx,
  `python -m venv`, `uv pip install`, `uv venv`. Allowed: read-only queries (`pip list`, `--version`)
  and `pip install --upgrade uv` (uv itself is installed with pip on this machine).
- git commands that lose work or rewrite published history (rules 4, 8): force pushes, deleting `main`
  or a release tag on the remote, `reset --hard`, `clean -x/-X`, `stash clear`, `checkout/restore .`,
  `--no-verify`.
- Deleting `.git`, a home folder, the working tree or a drive root.
- `git add`, `git commit` and `git push` when what goes in holds a secret (rule 9): a key or credential
  file, a token-shaped string, or one of the owner's private details, in the files, the diff or the commit
  message. The private details are never stored in the repo: they are read from
  ~/.claude/private-patterns.txt (one literal per line, `#` starts a comment), or from the file named by
  GROOVEBORN_PRIVATE_PATTERNS.

Commands are split like a shell does (quotes keep newlines inside arguments); heredoc and PowerShell
here-string bodies are data, unless the heredoc feeds a shell. Nested `bash -c`, `powershell -Command`
and `cmd /c` commands are checked too. An unexpected error lets the command run (exit code 1, the message
is shown to the user).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
MAX_FILE_BYTES = 2_000_000


class Blocked(Exception):
    """The command must not run; the message says why and what to do instead."""


# ---------------------------------------------------------------- secrets

SECRET_FILE = re.compile(
    r"(?:^|/)(?:store\.env|\.env(?:\.[^/]+)?|[^/]+\.(?:pfx|p12|pem|key)|id_(?:rsa|dsa|ecdsa|ed25519)"
    r"|credentials[^/]*\.json|settings\.local\.json|private-patterns\.txt"
    # Wrangler (web/): local secrets, its account cache and state (the owner's login details), wherever they are
    r"|\.dev\.vars(?:\.[^/]+)?|wrangler-account\.json|\.wrangler/.+|node_modules/\.cache/.+)$",
    re.IGNORECASE,
)
SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"), "a private key"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}"), "a GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}"), "a GitHub token"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "an AWS access key"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"), "an Anthropic API key"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "a Google API key"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "a Slack token"),
    (re.compile(r"\b(?:CLOUDFLARE|CF)_API_(?:TOKEN|KEY)\s*[:=]\s*['\"]?[A-Za-z0-9_-]{37,}"), "a Cloudflare API token"),
    (re.compile(r"(?i)\b(?:oauth|refresh|access)_token\s*[:=]\s*['\"][^'\"\s]{20,}['\"]"), "an OAuth token"),
    (
        re.compile(r"(?i)\b(?:client_secret|api_?key|password|passwd|secret)\s*[:=]\s*['\"][^'\"\s]{12,}['\"]"),
        "a hard-coded secret",
    ),
]


def is_secret_file(path: str) -> bool:
    name = path.replace("\\", "/")
    return not name.endswith(".example") and bool(SECRET_FILE.search(name))


def private_patterns() -> list[str]:
    path = Path(os.environ.get("GROOVEBORN_PRIVATE_PATTERNS") or Path.home() / ".claude" / "private-patterns.txt")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [s for line in lines if (s := line.strip()) and not s.startswith("#")]


def _squash(text: str) -> str:
    """Case-fold and drop spaces and punctuation, so "+374 (41) 17-68" matches "3744117 68"."""
    return re.sub(r"[\W_]+", "", text.casefold())


def contains_private(text: str, literals: list[str]) -> bool:
    lowered = text.casefold()
    for literal in literals:
        if literal.casefold() in lowered:
            return True
        squashed = _squash(literal)
        if len(squashed) >= 6 and any(squashed in _squash(line) for line in text.splitlines()):
            return True
    return False


def scan_text(text: str, where: str, literals: list[str]) -> None:
    for pattern, what in SECRET_PATTERNS:
        if pattern.search(text):
            raise Blocked(f"{where} contains {what}. Remove it (keep secrets out of the repo, rule 9).")
    if literals and contains_private(text, literals):
        raise Blocked(
            f"{where} contains one of the owner's private details (from ~/.claude/private-patterns.txt). "
            "Remove it: private details never go into the repo (rule 9)."
        )


def check_names(names: list[str]) -> None:
    for name in names:
        if is_secret_file(name):
            raise Blocked(f"{name} looks like a secret file. Don't commit it; keep it git-ignored (rule 9).")


# ---------------------------------------------------------------- git helpers


def git(*args: str, strict: bool = True) -> str:
    """Run git in the repo. A failure blocks the command when `strict`: an unchecked push is not an option."""
    proc = subprocess.run(  # noqa: S603 - fixed argv
        ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",  # noqa: S607
        timeout=30, check=False,
    )
    if proc.returncode != 0 and strict:
        raise Blocked(f"the guard could not check what is being recorded (`git {' '.join(args)}` failed: "
                      f"{proc.stderr.strip()[:200]}). Fix that first.")
    return proc.stdout if proc.returncode == 0 else ""


def scan_diff(diff: str, literals: list[str]) -> None:
    current = "the diff"
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
            check_names([current])
        elif line.startswith("+"):
            scan_text(line[1:], current, literals)


def scan_files(paths: list[str], literals: list[str]) -> None:
    check_names(paths)
    for rel in paths:
        file = ROOT / rel
        if file.is_file() and file.stat().st_size <= MAX_FILE_BYTES:
            data = file.read_bytes()
            if b"\0" not in data[:8000]:  # text files only
                scan_text(data.decode("utf-8", errors="replace"), rel, literals)


def commit_options(args: list[str]) -> tuple[set[str], list[str]]:
    """Option names of `git commit` and the values of its message options (-m, -F)."""
    flags: set[str] = set()
    values: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg.startswith("--"):
            name, _, value = arg.partition("=")
            flags.add(name)
            if name in {"--message", "--file"}:
                values.append(value or (args[i] if i < len(args) else ""))
                i += 0 if value else 1
        elif re.fullmatch(r"-[a-zA-Z]+", arg):
            for k, char in enumerate(arg[1:]):
                flags.add(char)
                if char in "mFCct":  # takes a value: the rest of the token or the next argument
                    rest = arg[k + 2 :]
                    if rest:
                        value = rest
                    else:
                        value = args[i] if i < len(args) else ""
                        i += 1
                    if char in "mF":
                        values.append(value if char == "m" else "@file:" + value)
                    break
    return flags, values


def check_outgoing(sub: str, args: list[str], command: str) -> None:
    """Scan what `git add` / `git commit` / `git push` is about to record or publish."""
    literals = private_patterns()
    if sub == "push":
        upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", strict=False).strip()
        commits = f"{upstream}..HEAD" if upstream else "HEAD"
        check_names(git("log", "--name-only", "--format=", commits).split())
        scan_text(git("log", "--format=%B", commits), "a commit message being pushed", literals)
        scan_diff(git("log", "-p", "--format=", commits), literals)
        return
    if sub == "commit":
        flags, messages = commit_options(args)
        scan_text(command, "the commit command (its message)", literals)
        for message in messages:
            if message.startswith("@file:") and message[6:] not in {"", "-"}:
                scan_files([message[6:]], literals)
        everything = "a" in flags or "--all" in flags
    else:
        everything = any(a in {"-A", "--all", ".", "-u", "--update", ":/"} for a in args)
    check_names(git("diff", "--cached", "--name-only").split())
    scan_diff(git("diff", "--cached"), literals)
    if everything:
        check_names(git("diff", "--name-only").split())
        scan_diff(git("diff"), literals)
        scan_files(git("ls-files", "--others", "--exclude-standard").splitlines(), literals)
    elif sub == "add":
        scan_files([a for a in args if not a.startswith("-") and (ROOT / a).is_file()], literals)
        if "-f" in args or "--force" in args:
            check_names([a for a in args if not a.startswith("-")])


# ---------------------------------------------------------------- command parsing

HEREDOC = re.compile(
    r"^(?P<pre>[^\n]*?)<<-?[ \t]*(?P<q>['\"]?)(?P<tag>\w+)(?P=q)(?P<rest>[^\n]*)\n"
    r"(?:(?P<body>.*?)\n)?[ \t]*(?P=tag)[ \t]*$",
    re.MULTILINE | re.DOTALL,
)
HERESTRING = re.compile(r"@(['\"])\n.*?\n\1@", re.DOTALL)
WRAPPERS = {"sudo", "env", "time", "nohup", "command", "exec", "nice", "timeout", "stdbuf", "xargs", "&", "."}
WRAPPER_VALUE_OPTS = {"-n", "-u", "-g", "-C", "-S", "-s", "-k", "-o", "-e", "-i0"}
POSIX_SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
POWERSHELLS = {"pwsh", "powershell"}
PYTHON = re.compile(r"python[\d.]*|py")
PIP = re.compile(r"pip[\d.]*")
PY_TOOLS = {"poetry", "conda", "mamba", "pipenv", "virtualenv", "pipx"}
READ_ONLY = {"--version", "-V", "list", "show", "help", "--help", "check", "info"}
UV_VALUE_OPTS = {"--directory", "--project", "--python", "-p", "--cache-dir", "--config-file", "--color",
                 "--allow-insecure-host", "--index-url", "--with"}


def prog(token: str) -> str:
    name = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name.removesuffix(".exe")


def tokenize(text: str) -> list[str]:
    """Shell-like tokens; `;`, `&`, `|`, parentheses and unquoted newlines become separate tokens."""
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:  # an unclosed quote: fall back to words, line by line
        return [tok for line in text.splitlines() for tok in [*line.split(), "\n"]]


def last_command_name(text: str) -> str:
    words = re.split(r"[;&|()\n]", text)[-1].split()
    argv = strip_wrappers(words)
    return prog(argv[0]) if argv else ""


def segments(command: str, shell: str = "bash") -> tuple[list[list[str]], list[tuple[str, str]]]:
    """Split a command into simple commands (argv lists). Also returns heredoc bodies that feed a shell."""
    text = command.replace("\r\n", "\n")
    text = re.sub(r"`\n" if shell == "powershell" else r"\\\n", " ", text)  # line continuations
    nested: list[tuple[str, str]] = []

    def drop_body(match: re.Match[str]) -> str:
        name = last_command_name(match.group("pre"))
        if name in POSIX_SHELLS:
            nested.append((match.group("body") or "", "bash"))
        elif name in POWERSHELLS:
            nested.append((match.group("body") or "", "powershell"))
        return match.group("pre") + " " + match.group("rest")

    text = HEREDOC.sub(drop_body, text)
    text = HERESTRING.sub("''", text)
    if shell == "powershell":
        text = text.replace("\\", "/")  # backslashes are path separators there, not escapes
    result: list[list[str]] = []
    current: list[str] = []
    for token in tokenize(text):
        if token and set(token) <= set(";&|()\n"):
            if current:
                result.append(current)
            current = []
        else:
            current.append(token)
    if current:
        result.append(current)
    return result, nested


def strip_wrappers(argv: list[str]) -> list[str]:
    i = 0
    while i < len(argv):
        token = argv[i]
        if re.fullmatch(r"[A-Za-z_]\w*=.*", token):
            i += 1
            continue
        name = prog(token)
        if name not in WRAPPERS:
            break
        i += 1
        while i < len(argv) and argv[i].startswith("-") and argv[i] != "-":
            i += 2 if argv[i] in WRAPPER_VALUE_OPTS else 1
        if name == "timeout" and i < len(argv):
            i += 1  # the duration
    return argv[i:]


def check_python_tooling(argv: list[str]) -> None:
    name, args = prog(argv[0]), argv[1:]
    if PYTHON.fullmatch(name):
        module, rest = None, []
        for i, arg in enumerate(args):
            if arg == "-m":
                module, rest = (args[i + 1] if i + 1 < len(args) else ""), args[i + 2 :]
                break
            if arg.startswith("-m") and len(arg) > 2:
                module, rest = arg[2:], args[i + 1 :]
                break
            if not arg.startswith("-"):
                return  # a script
        if module is None:
            return
        if module in {"venv", *PY_TOOLS}:
            raise Blocked(f"`python -m {module}`: this project uses uv only (`uv sync`, `uv run`).")
        if not PIP.fullmatch(module):
            return
        name, args = "pip", rest
    if name == "uv":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in UV_VALUE_OPTS else 1
        sub, rest = (args[i], args[i + 1 :]) if i < len(args) else ("", [])
        if sub == "venv" or (sub == "pip" and not (rest[:1] and rest[0] in READ_ONLY | {"tree", "freeze"})):
            raise Blocked(f"`uv {sub}` bypasses uv.lock: use `uv add`, `uv remove`, `uv sync`.")
        if sub in {"run", "tool"}:  # `uv run pip install x` installs past the lock too
            j = 0
            while j < len(rest) and rest[j].startswith("-"):
                j += 2 if rest[j] in UV_VALUE_OPTS else 1
            if j < len(rest):
                check_python_tooling(rest[j:])
        return
    if PIP.fullmatch(name) or name in PY_TOOLS:
        if args[:1] and args[0] in READ_ONLY:
            return
        packages = [a for a in args[1:] if not a.startswith("-")]
        upgrade = "--upgrade" in args or "-U" in args
        if PIP.fullmatch(name) and args[:1] == ["install"] and upgrade and packages == ["uv"]:
            return  # updating the uv tool itself
        raise Blocked(f"`{name}`: this project uses uv only (`uv add`, `uv remove`, `uv sync`, `uv run`).")


def git_subcommand(argv: list[str]) -> tuple[str, list[str]]:
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        i += 2 if argv[i] in {"-C", "-c", "--git-dir", "--work-tree", "--namespace"} else 1
    return (argv[i], argv[i + 1 :]) if i < len(argv) else ("", [])


def check_push(args: list[str]) -> None:
    targets: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg in {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}:
            i += 1
        elif arg in {"--force", "--mirror"} or arg.startswith(("--force-with-lease", "--force-if-includes")) \
                or re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", arg) or (arg.startswith("+") and len(arg) > 1):
            raise Blocked("Force pushes rewrite published history: never force-push (rule 8). "
                          "If the push is rejected, `git pull --rebase` and push again.")
        elif not arg.startswith("-"):
            targets.append(arg)
    deleting = "--delete" in args or any(re.fullmatch(r"-[a-zA-Z]*d[a-zA-Z]*", a) for a in args)
    for target in targets[1:] if targets else []:
        ref = target.split(":", 1)[1] if target.startswith(":") else target if deleting else ""
        ref = ref.removeprefix("refs/heads/").removeprefix("refs/tags/")
        if ref in {"main", "master"} or re.fullmatch(r"v\d[\w.\-]*", ref):
            raise Blocked(f"Deleting `{ref}` on the remote removes published history (rule 8).")


def check_git(argv: list[str], scan: bool, command: str) -> None:
    sub, args = git_subcommand(argv)
    if sub == "commit":
        flags, _ = commit_options(args)
        if "--no-verify" in flags or "n" in flags:
            raise Blocked("`--no-verify` skips the checks. Fix what they report instead.")
    elif "--no-verify" in args:
        raise Blocked("`--no-verify` skips the checks. Fix what they report instead.")
    if sub == "push":
        check_push(args)
    elif sub == "reset" and "--hard" in args:
        raise Blocked("`git reset --hard` throws away uncommitted work. Commit or stash it, or revert a commit.")
    elif sub == "clean" and any(re.fullmatch(r"-[a-zA-Z]*[xX][a-zA-Z]*", a) for a in args):
        raise Blocked("`git clean -x` also deletes .venv and ignored files. Use the cleanup skill.")
    elif sub == "stash" and args[:1] == ["clear"]:
        raise Blocked("`git stash clear` deletes every stash. Drop a single stash by name if it is really unneeded.")
    elif sub in {"checkout", "restore"} and "--staged" not in args and any(a in {".", ":/", "*"} for a in args):
        raise Blocked(f"`git {sub} .` discards all uncommitted changes. Restore single files by path instead.")
    if scan and sub in {"add", "commit", "push"}:
        check_outgoing(sub, args, command)


def check_delete(argv: list[str]) -> None:
    if prog(argv[0]) not in {"rm", "rmdir", "remove-item", "ri", "del", "erase", "rd"}:
        return
    for arg in argv[1:]:
        if arg.startswith("-") or arg.startswith("/") and len(arg) == 2 and prog(argv[0]) in {"del", "rd"}:
            continue  # an option (cmd's /s /q too)
        path = arg.strip("'\"").replace("\\", "/")
        path = path.removesuffix("/*").rstrip("/")
        roots = {"", ".", "..", "~", "*", "$HOME", "${HOME}", "$env:USERPROFILE", "$env:HOMEPATH"}
        drive_root = re.fullmatch(r"[A-Za-z]:|/[A-Za-z]", path)
        if path.rsplit("/", 1)[-1] == ".git" or path in roots or drive_root:
            raise Blocked(f"Deleting `{arg}` would destroy the repository or a whole folder tree. Delete exact paths.")


def nested_commands(argv: list[str]) -> list[tuple[str, str]]:
    """Commands that a shell in `argv` would run: `bash -lc "..."`, `powershell -Command ...`, `cmd /c ...`."""
    name, args = prog(argv[0]), argv[1:]
    if name in POSIX_SHELLS:
        for i, arg in enumerate(args[:-1]):
            if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", arg):
                return [(args[i + 1], "bash")]
    elif name in POWERSHELLS:
        for i, arg in enumerate(args[:-1]):
            if len(arg) > 1 and "-command".startswith(arg.lower()) and arg.lower().startswith("-c"):
                return [(" ".join(args[i + 1 :]), "powershell")]
    elif name == "cmd":
        for i, arg in enumerate(args):
            if arg.lower() in {"/c", "/k"}:
                return [(" ".join(args[i + 1 :]), "powershell")]
    return []


def check_command(command: str, scan: bool = True, shell: str = "bash", depth: int = 0) -> None:
    simple, heredoc_scripts = segments(command, shell)
    inner = list(heredoc_scripts)
    for raw in simple:
        argv = strip_wrappers(raw)
        if not argv:
            continue
        inner += nested_commands(argv)
        check_python_tooling(argv)
        check_delete(argv)
        if prog(argv[0]) == "git":
            check_git(argv, scan, command)
    if depth < 3:
        for text, kind in inner:
            check_command(text, scan, kind, depth + 1)


def main() -> int:
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        tool = event.get("tool_name")
        if tool not in {"Bash", "PowerShell"}:
            return 0
        shell = "powershell" if tool == "PowerShell" else "bash"
        check_command(str((event.get("tool_input") or {}).get("command") or ""), shell=shell)
    except Blocked as exc:
        print(f"Blocked by .claude/hooks/guard.py: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - a broken guard must not stop all work
        print(f"guard.py failed ({type(exc).__name__}: {exc}); the command was not checked.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
