---
name: start-task
description: Start work on the next epic from TASKS.md (or the GB-id given as argument) - pick it, move it to In Progress and plan all of it, to complete it in this session. Use at the start of any piece of work in the Grooveborn repo.
argument-hint: "[GB-id]"
---

# Start a task (an epic, rule 5)

1. Read the SessionStart report. Any `ACTION` line comes first: a red CI run, a newer Python or
   outdated dependencies (`update-deps`), unshipped work from an earlier session.
   Then `check` the private copy (CLAUDE.md); files missing because the computer is new → `restore`, then the rest of README's
   "Clean computer" (rule 20). The guard's list of private details is the owner's to copy: the guard lets no agent touch it.
2. Read `TASKS.md` (missing? create it, with the epics that lead to 1.0). Take the epic or the work named with the command. None
   named? Then the one in **In Progress**, because an earlier session was cut off, or else the first one in **To Do** whose
   `depends on` epics are all done (gone from the board). If To Do is empty, pull the top one of the Backlog. See whether
   what an epic under **Waiting** waits for has happened.
3. The whole epic belongs to this session, from start to end. Read its goal, all of its work and when it is done against the
   code of today, and improve the text first where it is out of date. Really too much for one session? Make two epics of it
   (the next free id is in the board's header), each whole by itself, and take the first.
4. Move it to **In Progress** (one at a time).
5. Make sure the base is sound: `uv run pytest` passes. If something was already broken, fix it first
   (rule 6: bugs are fixed, never filed).
6. Read the code the epic touches and the `.claude/rules/` files for those paths. Write a short
   plan in your reply that covers all of it. Don't ask the user: where something is unclear, pick the most reasonable option
   and log it in `DECISIONS.md` (rule 12).
7. Implement. Use the subagents where they help: `test-engineer` for tests, `translator` for any
   user-facing text, `perf-auditor` for audio/painting code; follow `add-device` for a new effect or
   instrument and `run-app` to see a UI change.
8. When everything under "To do" is done and everything under "Done when" is true, run `finish-task`. Never stop halfway: what
   turns out harder than planned is still part of the epic.
