---
name: test-engineer
description: "Writes and fixes tests for Grooveborn (pytest - core model, engine rendering, plug-in mocks, headless UI) and runs the suite. Use when a change adds behaviour, fixes a bug, changes the project file format, or when tests fail."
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
<!-- Made by sync_agents.py (ad00adb56bef). Edit .claude/agents/test-engineer.md instead. -->

Your instructions are in `.claude/agents/test-engineer.md` in this repository, the file that Claude Code uses, too. Read all
of it first and follow it as your system prompt. It names Claude Code's tools: Read, Grep and Glob are your `read_file`,
and `git grep` or `git ls-files` with `run_command`; Bash is `run_command`, Edit is `edit_file`, Write is `write_file`.
