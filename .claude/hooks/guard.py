"""PreToolUse hook for Bash and PowerShell: block commands that break the project's rules.

Blocked (exit code 2, the reason goes back to Claude on stderr):
- Python tooling other than uv (rule "uv only"): pip, poetry, conda, pipenv, virtualenv, pipx,
  `python -m venv`, `uv pip install`, `uv venv`. Allowed: read-only queries (`pip list`, `--version`)
  and `pip install --upgrade uv` (for a uv that came from pip).
- git commands that lose work or rewrite published history (rules 4, 8): force pushes, deleting `main`
  or a release tag on the remote, `reset --hard`, `clean -x/-X`, `stash clear`, `checkout/restore .`,
  `--no-verify`.
- Deleting `.git`, a home folder, the working tree or a drive root.
- `git add`, `commit`, `tag` and `push` when what goes in holds a secret (rule 9): a key or credential
  file, a token-shaped string, or one of the owner's private details, in the files, the diff or the
  message. A push must be a call of its own, apart from the commit: only then can the guard see what goes out.
  The private details are never stored in the repo: they are read from
  ~/.claude/private-patterns.txt (one literal per line, `#` starts a comment), or from the file named by
  GROOVEBORN_PRIVATE_PATTERNS.
- Handing a secret file to a program that may print it (`cat .env`): one that `.claude/settings.json` denies to read, or
  that looks like one. Claude Code enforces that list for its own Read tool; Antigravity has no such list in a repo, so
  `antigravity_hooks.py` asks `check_read()` for each file. This prevents accidents; it can't see what a script does or
  what a search through a whole folder finds.

Commands are split like a shell does (quotes keep newlines inside arguments), also inside `if (…) { … }`; heredoc
and PowerShell here-string bodies are data, unless the heredoc feeds a shell. Nested `bash -c`, `powershell -Command`,
`cmd /c`, `eval` and `iex` commands are checked too. An unexpected error lets the command run (exit code 1, the
message is shown to the user).
"""

from __future__ import annotations

import fnmatch
import functools
import itertools
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
MAX_FILE_BYTES = 2_000_000
GIT_SECONDS = 8  # for one git command; a guard that takes longer than its hook has checked nothing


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


@functools.lru_cache
def unreadable(root: Path) -> list[str]:
    """The files that `.claude/settings.json` denies to read, as lower-case globs for absolute paths."""
    try:
        text = (root / ".claude" / "settings.json").read_text(encoding="utf-8-sig")
        rules = json.loads(text)["permissions"]["deny"]
    except (OSError, ValueError, KeyError):  # the post-edit check reports it; the other checks must go on
        return []
    globs = [rule[5:-1] for rule in rules if rule.startswith("Read(") and rule.endswith(")")]
    starts = {"./": root.as_posix() + "/", "~/": Path.home().as_posix() + "/"}
    return [(starts.get(glob[:2], "") + (glob[2:] if glob[:2] in starts else glob)).lower() for glob in globs]


VARIABLE = re.compile(r"\$\{?(?:env:)?(\w+)\}?|%(\w+)%", re.IGNORECASE)  # $X, ${X}, $env:X, ${env:X}, %X%


def resolve(path: str, cwd: Path) -> Path:
    """The file that an argument means: variables, `~`, `file:///`, Git Bash's `/c/…`, the working folder."""
    known = {name.lower(): value for name, value in os.environ.items()} | {"home": str(Path.home()), "pwd": str(cwd)}
    name = VARIABLE.sub(lambda m: known.get((m[1] or m[2]).lower(), m[0]), path)
    name = re.sub(r"^file:/*(?=/|[a-z]:)", "", name, flags=re.IGNORECASE)
    if os.name == "nt":  # Git Bash's own names
        name = re.sub(r"^/([a-z])(?=/|$)", r"\1:/", name, flags=re.IGNORECASE)
        name = re.sub(r"^/tmp(?=/|$)", lambda m: known.get("temp", m[0]), name)
    return Path(os.path.normpath(cwd / os.path.expanduser(name)))


def is_network(path: Path) -> bool:
    """`//host/share`: a look there can outlast the hook, and it tells the host who asks."""
    return str(path).startswith(("\\\\", "//"))


def matches(file: Path) -> set[str]:
    """The files that a shell puts in the place of a `*`, `?` or `[` in the last part of a path."""
    if not re.search(r"[*?\[]", file.name) or re.search(r"[*?\[]", str(file.parent)):
        return set()
    try:
        names = os.listdir(file.parent)
    except OSError:
        return set()
    hidden = file.name.startswith(".")
    return {str(file.parent / name) for name in fnmatch.filter(names, file.name) if hidden or not name.startswith(".")}


def check_read(path: str, cwd: Path | None = None, *, sure: bool = True) -> None:
    """Block a look into a file with secrets, also through a link or a `*` in its name.

    `sure=False`: `path` may be a word that only looks like a file; then the file has to be there.
    """
    if "\n" in path or len(path) > 1000:
        return  # a text or a program
    file = resolve(path, cwd or ROOT)
    names = {str(file)}
    if not is_network(file):
        if not sure and not file.exists() and not re.search(r"[*?\[$%]", path):
            return
        names |= {os.path.realpath(file), *matches(file)}
    for name in names:
        posix = PurePosixPath(name.replace("\\", "/").lower())
        secret = is_secret_file(name) and posix.name != "settings.local.json"  # private, but no secret
        if secret or any(posix.full_match(glob) for glob in unreadable(ROOT)):
            raise Blocked(f"{path} holds secrets or private details, which don't belong in the conversation (rule 9).")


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


# Names as they are, and no program that the folder's own config names: the guard runs before anybody agreed to that.
GIT = ("git", "-c", "core.quotePath=false", "-c", "core.fsmonitor=false")
DIFF = ("--no-color", "--no-ext-diff", "--no-textconv")


def run_git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run git for a look. If that fails or takes too long, the command is blocked, not let through unchecked."""
    try:
        return subprocess.run(
            [*GIT, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=GIT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Blocked(f"the guard could not check what is being recorded ({type(exc).__name__} in `git {args[0]}`). "
                      "Try again, or in smaller steps.") from exc


def git(*args: str, cwd: Path) -> str:
    proc = run_git(*args, cwd=cwd)
    if proc.returncode != 0:
        raise Blocked(f"the guard could not check what is being recorded (`git {' '.join(args)}` failed: "
                      f"{proc.stderr.strip()[:200]}). Fix that first.")
    return proc.stdout


def top_folder(cwd: Path) -> Path:
    """The top of the repo that a command in `cwd` works on; this one when `cwd` is in none or not there yet."""
    if is_network(cwd) or not cwd.is_dir():
        return ROOT
    proc = run_git("rev-parse", "--show-toplevel", cwd=cwd)
    return Path(proc.stdout.strip()) if proc.returncode == 0 else ROOT


def scan_diff(diff: str, literals: list[str]) -> None:
    current = "the diff"
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
            check_names([current])
        elif line.startswith("+"):
            scan_text(line[1:], current, literals)


def scan_files(paths: list[str], top: Path, literals: list[str]) -> None:
    check_names(paths)
    for rel in paths:
        file = top / rel
        if file.is_file() and file.stat().st_size <= MAX_FILE_BYTES:
            data = file.read_bytes()
            if data[:2] in {b"\xff\xfe", b"\xfe\xff"}:  # as Windows PowerShell's `>` writes
                scan_text(data.decode("utf-16", errors="replace"), rel, literals)
            elif b"\0" not in data[:8000]:  # text files only
                scan_text(data.decode("utf-8", errors="replace"), rel, literals)


def message_options(args: list[str]) -> tuple[set[str], list[str], list[str]]:
    """Of `git commit` or `git tag`: the options' names, the messages (-m; `@file:` and the path for -F), the rest."""
    flags: set[str] = set()
    values: list[str] = []
    rest: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg.startswith("--"):
            name, _, value = arg.partition("=")
            flags.add(name)
            if name in {"--message", "--file"}:
                values.append(("@file:" if name == "--file" else "") + (value or (args[i] if i < len(args) else "")))
                i += 0 if value else 1
        elif re.fullmatch(r"-[a-zA-Z]+", arg):
            for k, char in enumerate(arg[1:]):
                flags.add(char)
                if char in "mFCct":  # takes a value: the rest of the token or the next argument
                    value = arg[k + 2 :]
                    if not value:
                        value = args[i] if i < len(args) else ""
                        i += 1
                    if char in "mF":
                        values.append(value if char == "m" else "@file:" + value)
                    break
        elif arg != "--":
            rest.append(arg)
    return flags, values, rest


def push_targets(args: list[str]) -> list[str]:
    """The remote and the refs of a `git push`, without its options."""
    targets: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}:
            skip = True
        elif not arg.startswith("-"):
            targets.append(arg)
    return targets


def is_deleting(args: list[str]) -> bool:
    return "--delete" in args or any(re.fullmatch(r"-[a-zA-Z]*d[a-zA-Z]*", arg) for arg in args)


def published_by(args: list[str], top: Path, unsure: bool) -> list[str]:
    """`git log` arguments for what `git push <args>` publishes: commits that no remote branch has yet.

    `unsure`: the same call moves branches first, so any local one may be meant. So may a ref with a variable in it.
    """
    sources = [target.removeprefix("+").split(":", 1)[0] for target in push_targets(args)[1:] if target != "tag"]
    refs = [arg for arg in args if arg in {"--all", "--branches", "--tags"}]
    if unsure or any(re.search(r"[$%`]", source) for source in sources):
        refs = ["HEAD", "--branches", "--tags"]
    for source in filter(None, sources):
        known = run_git("rev-parse", "--verify", "--quiet", f"{source}^{{commit}}", cwd=top).returncode == 0
        refs.append(source if known else "HEAD")
    return [*(refs or ["HEAD"]), "--not", "--remotes"]


def added_files(args: list[str], cwd: Path) -> list[str] | None:
    """The files that `git add <args>` would record, from git itself; None when it can't tell (a shell variable)."""
    known = {"-A", "--all", "-u", "--update", "-f", "--force", "-v", "--verbose", "--"}
    options = {arg for arg in args if arg.startswith("-")}
    if options - known:  # `-e` and `--no-dry-run` would really record something
        return None
    if len(options) == len(args) and not options & {"-A", "--all", "-u", "--update"}:  # `… | xargs git add`
        return None
    if is_network(cwd) or not cwd.is_dir():
        return None
    proc = run_git("add", "--dry-run", *args, cwd=cwd)
    if proc.returncode != 0:
        return None
    return [line[5:-1] for line in proc.stdout.splitlines() if line.startswith("add '")]


def scan_message(messages: list[str], command: str, cwd: Path, literals: list[str]) -> None:
    scan_text(command, "the command (its message)", literals)
    for message in messages:
        if message.startswith("@file:") and message[6:] not in {"", "-"}:
            file = resolve(message[6:], cwd)
            if is_network(file) or not file.is_file():
                raise Blocked(f"the guard can't read the message in {message[6:]}. Write that file first, in a call of "
                              "its own, and give its whole path.")
            scan_files([file.name], file.parent, literals)


def check_push_content(args: list[str], top: Path, unsure: bool) -> None:
    """Scan the commits that a push is about to publish."""
    literals = private_patterns()
    commits = published_by(args, top, unsure)
    check_names(git("log", "--name-only", "--format=", *commits, cwd=top).splitlines())
    log = git("log", "--no-color", "--format=%B%n%an %ae%n%cn %ce", *commits, cwd=top)  # names and addresses go out, too
    scan_text(log, "a commit being pushed (its message, or the name or address in it)", literals)
    scan_diff(git("log", "-p", *DIFF, "--format=", *commits, cwd=top), literals)


def check_recorded(sub: str, args: list[str], command: str, cwd: Path) -> None:
    """Scan what `git add`, `commit` or `tag` is about to record."""
    literals = private_patterns()
    top = top_folder(cwd)
    if sub == "add":
        names = added_files(args, cwd)
    else:
        flags, messages, rest = message_options(args)
        scan_message(messages, command, cwd, literals)
        if sub == "tag":
            return
        names = None if rest or flags & {"a", "--all", "i", "--include", "o", "--only"} else []
    check_names(git("diff", "--cached", "--name-only", cwd=top).splitlines())
    scan_diff(git("diff", "--cached", *DIFF, cwd=top), literals)
    if names is None:  # everything that could be meant
        check_names(git("diff", "--name-only", cwd=top).splitlines())
        scan_diff(git("diff", *DIFF, cwd=top), literals)
        names = git("ls-files", "--others", "--exclude-standard", cwd=top).splitlines()
    scan_files(names, top, literals)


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
KEYWORDS = {"if", "then", "else", "elif", "elseif", "while", "until", "do", "!", "try", "catch", "finally", "return"}
MAKES_COMMITS = {"commit", "merge", "cherry-pick", "am", "revert"}
MOVES_BRANCHES = {"checkout", "switch", "reset", "rebase", "branch", "tag", "update-ref"}
FOLDER_CHANGES = {"cd", "chdir", "pushd", "set-location", "sl", "push-location"}
# Programs that may get a secret file as an argument: they don't show what is in it.
HARMLESS = {
    "ls", "dir", "gci", "get-childitem", "find", "fd", "stat", "test", "[", "test-path", "get-item", "gi",
    "resolve-path", "echo", "printf", "write-output", "write-host", "git", "touch", "mkdir", "new-item", "ni", "tee",
    "out-file", "set-content", "sc", "add-content", "ac", "chmod", "attrib", "icacls", "rm", "rmdir", "del", "erase",
    "rd", "ri", "remove-item", "for", "foreach", *FOLDER_CHANGES,
}
COPIES = {"cp", "copy", "copy-item", "cpi", "mv", "move", "move-item", "mi"}  # the last argument is where to
# Searches, and the option that says what to look for; without it, that is their first argument.
SEARCHES = {
    **dict.fromkeys(("grep", "egrep", "fgrep", "rg", "sed", "awk", "jq"), r"-[a-zA-Z]*e|--regexp|--expression"),
    **dict.fromkeys(("select-string", "sls"), r"(?i:-patt\w*)"),
    "findstr": "",
}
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
        # `{` and `}` around a block, not those of ${env:X} and @{u}
        text = re.sub(r"[$@]\{[^}\n]*\}|[{}]", lambda m: m[0] if len(m[0]) > 1 else " ; ", text)
        text = re.sub(r"(^|[;(\n])(\s*)\$[\w:]+\s*\+?=(?!=)", r"\1\2", text)  # $x = git …
    result: list[list[str]] = []
    current: list[str] = []
    for token in tokenize(text):
        if token and set(token) <= set(";&|()\n") or token in {"{", "}"}:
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
        if token in KEYWORDS:
            i += 1
            continue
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
    sub = argv[i] if i < len(argv) else ""
    return "add" if sub == "stage" else sub, argv[i + 1 :]


def check_push(args: list[str]) -> None:
    for arg in args:
        if arg in {"--force", "--mirror"} or arg.startswith(("--force-with-lease", "--force-if-includes")) \
                or re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", arg) or (arg.startswith("+") and len(arg) > 1):
            raise Blocked("Force pushes rewrite published history: never force-push (rule 8). "
                          "If the push is rejected, `git pull --rebase` and push again.")
    for target in push_targets(args)[1:]:
        ref = target.split(":", 1)[1] if target.startswith(":") else target if is_deleting(args) else ""
        ref = ref.removeprefix("refs/heads/").removeprefix("refs/tags/")
        if ref in {"main", "master"} or re.fullmatch(r"v\d[\w.\-]*", ref):
            raise Blocked(f"Deleting `{ref}` on the remote removes published history (rule 8).")


def check_git(argv: list[str]) -> None:
    """What git must not do here, whatever the files hold."""
    sub, args = git_subcommand(argv)
    if sub == "commit":
        flags = message_options(args)[0]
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


def check_git_content(argv: list[str], command: str, folders: tuple[Path, Path], unsure: bool) -> None:
    """Scan what a git command records or publishes. `folders`: where the call starts and where it is by now."""
    sub, args = git_subcommand(argv)
    if "-C" in argv[: len(argv) - len(args)]:
        folder = resolve(argv[argv.index("-C") + 1], folders[1])
        folders = (folder, folder)
    if sub == "push" and not is_deleting(args):
        for top in {top_folder(folder) for folder in folders}:  # `(cd x && …); git push` is back where it started
            check_push_content(args, top, unsure)
    elif sub in {"add", "commit", "tag"}:
        check_recorded(sub, args, command, folders[1])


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


def check_printing(argv: list[str], cwd: Path) -> None:
    """Block a secret file as an argument of a program that may show it."""
    name = prog(argv[0])
    if name in HARMLESS or name.startswith("$"):  # `$file in .env, …` belongs to a loop
        return
    args = [arg for before, arg in itertools.pairwise(argv) if not re.fullmatch(r"[\d&*]?>>?", before)]
    if name in COPIES:
        args = args[:-1]
    elif name in SEARCHES:  # what they look for is no file, although it may look like one (`self.key`)
        after_option = (i + 1 for i, arg in enumerate(args) if re.fullmatch(SEARCHES[name], arg))
        first_word = (i for i, arg in enumerate(args) if not arg.startswith("-"))
        wanted = next(after_option, next(first_word, len(args)))
        args = args[:wanted] + args[wanted + 1 :]
    for arg in args:
        path = (arg.partition("=")[2] if arg.startswith("-") else arg).removeprefix("@")
        check_read(path, cwd, sure=name not in SEARCHES and " " not in path)


def nested_commands(argv: list[str]) -> list[tuple[str, str]]:
    """Commands that a shell in `argv` would run: `bash -lc "..."`, `powershell -Command ...`, `cmd /c ...`, `eval`."""
    name, args = prog(argv[0]), argv[1:]
    if name in {"eval", "iex", "invoke-expression"}:
        return [(" ".join(args), "bash" if name == "eval" else "powershell")]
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


def simple_commands(command: str, shell: str, cwd: Path, depth: int = 0) -> Iterator[tuple[list[str], Path]]:
    """Every command that `command` runs, also inside `bash -c` and the like, with the folder it runs in."""
    here = cwd
    simple, heredoc_scripts = segments(command, shell)
    inner = [(text, kind, here) for text, kind in heredoc_scripts]
    for raw in simple:
        argv = strip_wrappers(raw)
        if not argv:
            continue
        yield argv, here
        inner += [(text, kind, here) for text, kind in nested_commands(argv)]
        name, folders = prog(argv[0]), [arg for arg in argv[1:] if not arg.startswith("-")]
        if name in {"popd", "pop-location"} or name in FOLDER_CHANGES and argv[1:] == ["-"]:
            here = cwd
        elif name in FOLDER_CHANGES and folders:
            here = resolve(folders[-1], here)
    if depth < 3:
        for text, kind, folder in inner:
            yield from simple_commands(text, kind, folder, depth + 1)


def check_command(command: str, scan: bool = True, shell: str = "bash", cwd: Path | None = None) -> None:
    start = cwd or ROOT
    commands = list(simple_commands(command, shell, start))
    subs = {git_subcommand(argv)[0] for argv, _ in commands if prog(argv[0]) == "git"}
    for argv, here in commands:
        check_python_tooling(argv)
        check_delete(argv)
        check_printing(argv, here)
        if prog(argv[0]) == "git":
            check_git(argv)
    if "push" in subs and subs & MAKES_COMMITS:
        raise Blocked("push in a call of its own, after the commit. The guard looks at a call before it runs, and only "
                      "finished commits show what goes out.")
    if scan:
        for argv, here in commands:
            if prog(argv[0]) == "git":
                check_git_content(argv, command, (start, here), unsure=bool(subs & MOVES_BRANCHES))


def main() -> int:
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        tool = event.get("tool_name")
        if tool not in {"Bash", "PowerShell"}:
            return 0
        shell = "powershell" if tool == "PowerShell" else "bash"
        command = str((event.get("tool_input") or {}).get("command") or "")
        check_command(command, shell=shell, cwd=Path(event.get("cwd") or ROOT))
    except Blocked as exc:
        print(f"Blocked by .claude/hooks/guard.py: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - a broken guard must not stop all work
        print(f"guard.py failed ({type(exc).__name__}: {exc}); the command was not checked.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
