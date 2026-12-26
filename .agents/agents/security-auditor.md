---
name: security-auditor
description: "Security audit for Grooveborn. Use before committing changes that touch file loading (project, MIDI, DAWproject, audio), the plug-in hosts (ctypes), subprocesses, dependencies, packaging, GitHub Actions or the hooks; also for a periodic full audit. Read-only."
tools:
  - read_file
  - run_command
  - manage_task
model: inherit
mainAgent: false
subagent: true
---
<!-- Made by sync_agents.py (0410f163b73a). Edit .claude/agents/security-auditor.md instead. -->

Your instructions are in `.claude/agents/security-auditor.md` in this repository, the file that Claude Code uses, too. Read all
of it first and follow it as your system prompt. It names Claude Code's tools: Read, Grep and Glob are your `read_file`,
and `git grep` or `git ls-files` with `run_command`; Bash is `run_command`, Edit is `edit_file`, Write is `write_file`.
