---
name: cleanup
description: Remove temporary and generated junk (caches, build output, temp/backup files, scratch screenshots) from the Grooveborn repo and the session scratchpad after a task is pushed (rule 10). Use as the last step of finish-task, or whenever the tree has leftovers.
---

# Cleanup

1. Preview: `uv run --no-project python .claude/skills/cleanup/cleanup.py --dry-run`
2. Clean: `uv run --no-project python .claude/skills/cleanup/cleanup.py`
3. Read the list of untracked files it kept. Each one is either real work (commit it in the current
   task) or scratch (delete it by its exact path). Never leave scratch files in the repo.
4. Delete what you created outside the repo for this task and no longer need: screenshots, logs and
   scripts in the session scratchpad, `git worktree`s (`git worktree remove <path>`), stopped app runs.
   Keep files the user asked for.

Never delete `.venv`, `.git`, `web/node_modules`, `uv.lock` or tracked files, and never `git clean -x` (it deletes `.venv`;
the guard hook blocks it).
