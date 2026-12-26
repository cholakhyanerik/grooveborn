---
name: start-task
description: Start work on the next task from TASKS.md (or the GB-id given as argument) - pick it, split it if it is too big, move it to In Progress and plan it. Use at the start of any piece of work in the Grooveborn repo.
argument-hint: "[GB-id]"
---

# Start a task

1. Read the SessionStart report. Any `ACTION` line comes first: a red CI run, a newer Python or
   outdated dependencies (`update-deps`), unshipped work from an earlier session.
2. Read `TASKS.md`. Take the card or the work named with the command, if any; otherwise the first card in **To Do** whose
   `depends on` cards are all done (gone from the board). If To Do is empty, pull the top Backlog card.
3. If the card is bigger than `S` (about two hours), split it into `XS`/`S` cards with new ids first
   (the next free id is in the board's header) and take the first of them.
4. Move the card to **In Progress** (one card at a time).
5. Make sure the base is sound: `uv run pytest` passes. If something was already broken, fix it first
   (rule 6: bugs are fixed, never filed).
6. Read the code the card touches and the `.claude/rules/` files for those paths. Write a 3–6 bullet
   plan in your reply. Don't ask the user: where something is unclear, pick the most reasonable option
   and log it in `DECISIONS.md` (rule 12).
7. Implement. Use the subagents where they help: `test-engineer` for tests, `translator` for any
   user-facing text, `perf-auditor` for audio/painting code; follow `add-device` for a new effect or
   instrument and `run-app` to see a UI change.
8. When the acceptance criteria are met, run `finish-task`.
