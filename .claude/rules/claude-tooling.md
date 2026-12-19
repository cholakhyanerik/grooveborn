---
paths:
  - ".claude/**"
  - "CLAUDE.md"
  - "tests/test_claude_md.py"
  - "tests/test_claude_hooks.py"
---

# Claude Code tooling (`.claude/`) and keeping CLAUDE.md short (rules 13, 17)

## Hooks (`.claude/settings.json` → `.claude/hooks/`)
- Every hook runs as `VIRTUAL_ENV= uv run --no-project --no-config --directory "${CLAUDE_PROJECT_DIR}"
  --quiet python -I <script>`: the system Python 3.15 through uv, isolated from the project's `.venv`,
  so a broken `.venv` never breaks the hooks. On Windows the command runs in Git Bash.
- Standard library only. Read the event JSON from stdin; exit 0 = fine, exit 2 = block/feedback with
  the reason on stderr, any other code = non-blocking error.
- `session_start.py` (SessionStart): Python vs system, outdated deps, `uv audit`, uv version,
  CLAUDE.md size, unshipped work, the last CI run, next cards. Its stdout goes into Claude's context;
  keep it short and fast (about 2 s, network checks in parallel, quiet when offline).
- `guard.py` (PreToolUse, Bash|PowerShell): non-uv Python tooling, force pushes, deleting `main` or a
  release tag remotely, other lost-work git commands, deleting `.git`/roots/the working tree, and secrets or
  the owner's private details in what `git add/commit/push` records: file names (binary files too), added
  lines, the commit message (`-m`, `-F`, heredoc) and, for a push, every unpushed commit (`git log -p
  @{u}..HEAD`). If git can't tell what is going out, the command is blocked. Secret files include Wrangler's
  (`.dev.vars*`, `wrangler-account.json`, anything in `.wrangler/` or `node_modules/.cache/`); secret text
  includes Cloudflare API tokens and OAuth tokens as Wrangler's config stores them.
  - Parsing: the whole command is tokenized once like a shell (quoted newlines stay inside an argument),
    line continuations are joined, PowerShell backslashes are path separators. Heredoc and here-string
    bodies are data unless the heredoc feeds a shell; `bash -lc`, `powershell -Command`, `cmd /c` and
    wrappers (`env -i`, `timeout 60`, `sudo`, `xargs`) are looked through.
  - Change it together with `tests/test_claude_hooks.py` (command lists for Bash and PowerShell, and
    throwaway repos with an upstream for the commit/push scans).
- `post_edit_check.py` (PostToolUse, Edit|Write): Python syntax, i18n test after `i18n_strings.py`,
  CLAUDE.md size and `@` imports, `paths:` in rules files, `model: inherit` in agents, JSON validity.
- `stop_check.py` (Stop): runs the tests when code changed, at most once per state of the tree (a hash of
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
- CLAUDE.md: the owner's rules 1–18 with the same numbers (what and why), architecture, commands and
  pointers. About 200 lines; `tests/test_claude_md.py` fails above 400.
- Details go to `.claude/rules/<topic>.md` with a `paths:` YAML list of globs (no braces); a file
  without `paths:` would load in every session. Each rules file has a row in CLAUDE.md's table, and
  each glob must match at least one file (`tests/test_claude_md.py`).
- No `@path` imports in CLAUDE.md: imported files load at startup and save nothing.
- History ("since 0.2, GB-12") goes to the CHANGELOG and git, not here.
- Rules files and CLAUDE.md are UTF-8 without BOM.
