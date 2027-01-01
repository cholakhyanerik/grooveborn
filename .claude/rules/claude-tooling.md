---
paths:
  - ".claude/**"
  - "CLAUDE.md"
  - "tests/test_claude_md.py"
  - "tests/test_claude_hooks.py"
trigger: model_decision
description: "Read before you open or change .claude/**, CLAUDE.md, tests/test_claude_md.py, tests/test_claude_hooks.py: Hooks, subagents, skills (`.claude/`) and the short instruction file (rules 13, 17)"
---

# Hooks, subagents, skills (`.claude/`) and the short instruction file (rules 13, 17)

Gemini uses the same ones; what is different there is in `antigravity.md`.

## Hooks (`.claude/settings.json` → `.claude/hooks/`)
- Every hook runs as `VIRTUAL_ENV= uv run --no-project --no-config --python 3.15 --directory "${CLAUDE_PROJECT_DIR}"
  --quiet python -I <script>`: the Python of the project's `.venv` or, when that is missing or broken, another 3.15.
  Without `--python` uv takes any Python then, because `--no-config` hides `.python-version`; an older one fails at
  `lazy import`, and nobody sees it. No 3.15 at all? `session_start.py` has the time to let uv download it; the guard has
  `--no-python-downloads`: uv's exit code 2 blocks the command, and a guard that is late would let it through. On Windows
  the command runs in Git Bash. `-I` leaves the script's folder out of
  `sys.path`; hooks that import each other add it.
- Standard library only. Read the event JSON from stdin; exit 0 = fine, exit 2 = block/feedback with
  the reason on stderr, any other code = non-blocking error. For `Stop`, exit 2 doesn't count when stderr has
  "No such file" in it, as that of a failed test may: it answers `{"decision": "block", "reason": …}` with exit 0.
- A check that fails itself must say so, and must not take the others with it: a hook that only crashes looks like a
  passed check. What the hooks share is a `lazy import`, so a mistake in it can't switch off the hook that finds it.
- `session_start.py` (SessionStart): Python vs system, outdated deps, `uv audit`, uv version, CLAUDE.md size,
  whether Claude and Gemini share one setup, whether the guard has its list of private details, unshipped work, the last CI
  run, next epics. Its stdout
  goes into Claude's context; keep it short and fast (about 2 s, network checks in parallel, quiet when offline).
- `guard.py` (PreToolUse, Bash|PowerShell): non-uv Python tooling, force pushes, deleting `main` or a
  release tag remotely, other lost-work git commands, deleting `.git`/roots/the working tree, and secrets or
  the owner's private details in what `git add/commit/push` records: file names (binary files too), added
  lines, the message (`-m`, `-F`, heredoc) and, for a push, every commit of its refs that no remote branch has
  (`git log -p <refs> --not --remotes`), with its author's name and address. If git can't tell what is going out, the command is blocked. Secret files
  include Wrangler's (`.dev.vars*`, `wrangler-account.json`, anything in `.wrangler/` or `node_modules/.cache/`);
  secret text includes Cloudflare API tokens and OAuth tokens as Wrangler's config stores them.
  - It looks at a call before the first command in it runs, so it can't see a file or commit that the call itself makes.
    That is why a push must be a call of its own: the scan of the finished commits is the one that counts.
  - What `git add` takes comes from `git add --dry-run`; an option or argument that it doesn't know (`-e`, a variable)
    means: everything is scanned. A look must have no effect: no program from the folder's git config, no other computer.
  - A secret file as an argument is blocked for every program that isn't in `HARMLESS`. This prevents accidents, no more:
    a script, or a search through a whole folder, can still print it (GB-58).
  - Parsing: the whole command is tokenized once like a shell (quoted newlines stay inside an argument),
    line continuations are joined, PowerShell backslashes are path separators. Heredoc and here-string
    bodies are data unless the heredoc feeds a shell; `bash -lc`, `powershell -Command`, `cmd /c`, `eval`, `iex`,
    wrappers (`env -i`, `timeout 60`, `sudo`, `xargs`), keywords (`if`, `do`) and `{ … }` blocks are looked through.
  - Change it together with `tests/test_claude_hooks.py` (command lists for Bash and PowerShell, and
    throwaway repos with an upstream for the commit/push scans).
- `post_edit_check.py` (PostToolUse, Edit|Write): Python syntax, i18n test after `i18n_strings.py`,
  size and `@` imports of the instruction files, `paths:` in rules files, `model: inherit` in agents, JSON validity.
  Then the sync (`antigravity.md`), so an edit of CLAUDE.md is in GEMINI.md and AGENTS.md at once.
- `stop_check.py` (Stop): the sync, then the tests when code changed, at most once per state of the tree (a hash of
  the changes is kept in `.git/claude-stop-check`); reminds once about unshipped work (`stop_hook_active`
  prevents loops). Its own timeout (240 s) stays below the hook's (300 s) so a slow run still reports.
- `settings.json` denies Read on secrets: signing keys, `.env`, `store.env`, the private-patterns file, and
  Wrangler's local state and login (`.wrangler/`, `node_modules/.cache/`, `.dev.vars*`, and its global config
  in `~/.wrangler`, `%APPDATA%/xdg.config/.wrangler`, `~/.config/.wrangler`, `~/Library/Preferences/.wrangler`).
  Wrangler reads them itself when it deploys; Claude never needs to.
- Private details: `~/.claude/private-patterns.txt` (outside the repo, one literal per line, `#`
  comments; `GROOVEBORN_PRIVATE_PATTERNS` overrides the path). Never read it into the conversation,
  never copy it into the repo; `settings.json` denies Read on it.

## Agents (`.claude/agents/`) and skills (`.claude/skills/`)
- Agents: `model: inherit` and **no** `effort:` field, so they run on the session's model and effort
  (rule 13); `post_edit_check.py` enforces it. Read-only agents list `tools: Read, Grep, Glob, Bash`.
- Each agent starts by reading CLAUDE.md and the rules files for its paths; it reports, the main
  session decides.
- Skills are checklists in `SKILL.md` with `name` and `description` frontmatter; helper scripts sit
  next to them and use the standard library (or the project via `uv run`).

## CLAUDE.md and `.claude/rules/` (rule 17)
- CLAUDE.md, GEMINI.md and AGENTS.md hold one text: the owner's rules 1–20 with the same numbers (what and why),
  architecture, commands and pointers. About 200 lines; `tests/test_claude_md.py` fails above 400.
- Details go to `.claude/rules/<topic>.md` with a `paths:` YAML list of globs (no braces); a file
  without `paths:` would load in every session. Each rules file has a row in CLAUDE.md's table, and
  each glob must match at least one file (`tests/test_claude_md.py`). `trigger` and `description` are for Gemini;
  `sync_agents.py` writes them.
- No `@path` imports in CLAUDE.md: imported files load at startup and save nothing.
- History ("since 0.2, GB-12") goes to the CHANGELOG and git, not here.
- Rules files and CLAUDE.md are UTF-8 without BOM.
