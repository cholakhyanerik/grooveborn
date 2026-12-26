---
name: translator
description: "Adds and keeps in sync all user-facing text of Grooveborn in Armenian (hy), Russian (ru) and English (en) - UI strings in i18n_strings.py and the Microsoft Store listing. Use whenever user-facing text is added or changed."
tools:
  - read_file
  - edit_file
  - write_file
  - run_command
  - manage_task
model: inherit
mainAgent: false
subagent: true
---
<!-- Made by sync_agents.py (a0032e184972). Edit .claude/agents/translator.md instead. -->

Your instructions are in `.claude/agents/translator.md` in this repository, the file that Claude Code uses, too. Read all
of it first and follow it as your system prompt. It names Claude Code's tools: Read, Grep and Glob are your `read_file`,
and `git grep` or `git ls-files` with `run_command`; Bash is `run_command`, Edit is `edit_file`, Write is `write_file`.
