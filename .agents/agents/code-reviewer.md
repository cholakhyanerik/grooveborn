---
name: code-reviewer
description: "Reviews the pending changes in the Grooveborn repo for correctness, backward compatibility, real-time safety, i18n and project conventions. Use proactively before every commit of a non-trivial change (finish-task step 2). Read-only."
tools:
  - read_file
  - run_command
  - manage_task
model: inherit
mainAgent: false
subagent: true
---
<!-- Made by sync_agents.py (c8e3fe58c6db). Edit .claude/agents/code-reviewer.md instead. -->

Your instructions are in `.claude/agents/code-reviewer.md` in this repository, the file that Claude Code uses, too. Read all
of it first and follow it as your system prompt. It names Claude Code's tools: Read, Grep and Glob are your `read_file`,
and `git grep` or `git ls-files` with `run_command`; Bash is `run_command`, Edit is `edit_file`, Write is `write_file`.
