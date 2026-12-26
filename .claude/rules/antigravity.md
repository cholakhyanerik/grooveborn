---
paths:
  - ".agents/**"
  - "GEMINI.md"
  - "AGENTS.md"
  - ".claude/hooks/antigravity_hooks.py"
  - ".claude/hooks/sync_agents.py"
  - "tests/test_shared_setup.py"
trigger: model_decision
description: "Read before you open or change .agents/**, GEMINI.md, AGENTS.md, .claude/hooks/antigravity_hooks.py, .claude/hooks/sync_agents.py, tests/test_shared_setup.py: Gemini in Antigravity: one setup with Claude Code (rules 13, 17)"
---

# Gemini in Antigravity: one setup with Claude Code (rules 13, 17)

Tried out with Antigravity's CLI 1.6.4. Its docs: <https://antigravity.google/docs/customization-discovery.md>, and the
skill `agy-customizations` that comes with it.

## What Antigravity loads
- `GEMINI.md` and `AGENTS.md`, both in full: Gemini has the rules twice in its context (4,650 tokens more). `exclude` in
  `rules.json` doesn't hide them. One more reason to keep the text short.
- `.agents/rules.json` and `.agents/skills.json` name folders to load from: `.claude/rules` and `.claude/skills`. So there
  is one file for both programs, and nothing to copy.
- A rules file needs a `trigger`. `model_decision` keeps its path and `description` in the context, and Gemini reads the
  file when they fit. **Never use `trigger: glob`:** the CLI neither loads such a rule with a matching file nor mentions it.
  `sync_agents.py` writes both keys from `paths:` and the title; Claude Code ignores them.
- It cuts instruction, rules and skill files after 24,000 bytes without a word (`tests/test_shared_setup.py`).
- Subagents: `.agents/agents/<name>.md`. Its `tools:` have other names than Claude Code's, and a wrong name makes the
  subagent hang, so one file can't serve both. `sync_agents.py` makes them (`TOOLS`); the body points to the real one.
- The hooks and subagents of a folder work only after the user trusts it. Rules and skills load without that.

## Hooks (`.agents/hooks.json` → `.claude/hooks/antigravity_hooks.py`)
- The checks themselves are functions of the Claude Code hooks: `session_start.report()`, `guard.check_command()` and
  `check_read()`, `post_edit_check.check()`, `stop_check.check()`. A change there works for both; test both.
- The command runs in `.agents/`, through `cmd` on Windows and `sh` elsewhere: only what both understand, no `VAR=x` first.
- The answer is JSON on stdout with exit code 0. Any other code or text counts as "no answer", and the agent goes on. So a
  check that fails says so itself (`failure()`). When uv can't even start Python, nobody says anything: then the session
  report is missing, too, and CLAUDE.md says what to do.
- `allow` is no approval; Antigravity's own permissions still apply. `ask` accepts an old "always allow", `force_ask`
  doesn't. `overwriteResult` replaces a tool's result: add to `result`, or Gemini doesn't see what the tool said.
- The `matcher` names tools, also older names. A new tool that runs commands or opens files has to be added.
- `Stop` comes after every turn, in subagents too (`rootConversationId` differs from `conversationId`), and while
  background tasks run (`fullyIdle`): only a finished main conversation is checked, once (`continuationActive`).
- A repo can't forbid reading files there (permissions are the user's own settings), so the guard reads the `Read(...)`
  list of `.claude/settings.json`.
- Memory and report go out in one message. A hook that takes too long is ignored, so `session_start.py` runs its checks
  side by side, each with less time than the hook has.
- The guard runs before every command and file: heavy modules are `lazy import` (0.2 s instead of 0.4 s).

## The sync (`sync_agents.py`)
- Which of the three instruction files is new? The one whose text neither the last commit nor the last sync had (a hash in
  `.git/agents-sync`). A commit in which the three differ says nothing: someone without the hooks changed one of them.
  Two different new texts: it changes nothing and asks (`--from <file>`).
- It never copies an empty or damaged file, never writes into the file it copies from (hooks of parallel edits overlap),
  and never deletes hand-written text: the first line of a made file holds the hash of the rest, so an edit shows.
- `STRAYS` lists places that only one of the two programs reads. A file there is reported, not moved.
- `--check` only reports; the session report and the tests use it.

## Memory
- One folder for both: Claude Code's own, `~/.claude/projects/<project>/memory/` (or the user's `autoMemoryDirectory`). It
  is private and the repo is public, so it stays outside.
- Antigravity's docs say that agents don't remember conversations. The session hook tells Gemini the folder, its index and
  the format of a note (`memory_folder()`). Antigravity may ask the user before Gemini opens files there: that is its own
  rule for files outside the project, and no hook should answer for the user.

## Trying a change
- The tests first: every question to the real program costs the user's quota. Ask only what no test can show, and put
  several questions into one.
- `~/.gemini/bin/agy -p "<question>" --effort low` answers from what it loaded. Work in a clone outside the repo: new ideas
  in a tiny one with code words in the files, and ask which ones it sees. Never let it try what the guard forbids.
- `agy agents` doesn't list ours: it shows only agents that can be the main one. Ask it to use `invoke_subagent`.
