---
name: finish-task
description: Ship a finished task in the Grooveborn repo - verify, review, update TASKS.md, version, CHANGELOG, README, CLAUDE.md / .claude/rules and DECISIONS.md, then commit, push, check CI and clean up, without asking. Use every time a task (or a bug fix) is done.
argument-hint: "[GB-id]"
---

# Finish a task

Do every step, in order, without asking the user (rules 7, 8, 12). All docs in English.

1. **Verify.** `uv run pytest` passes. UI changed? Run the `run-app` skill and look at the screenshots
   in hy, ru and en. Audio changed? Compare the block time before and after
   (`uv run pytest tests/test_block_time.py`, `audio.md`).
2. **Review.** Beyond a trivial change, run the `code-reviewer` subagent; add `security-auditor` when
   file loading, plug-ins, subprocesses, dependencies, packaging, workflows, hooks or `web/` changed, and
   `perf-auditor` for audio or painting code. Fix every `blocker`/`should-fix` and `critical`/`high`/
   `medium` finding, then verify again.
3. **TASKS.md** (rule 5). Everything in the epic is done? Delete it. New work you found goes into the epic it belongs to, or
   becomes one of its own if it is a large part by itself (goal, to do, done when). Improve what the session showed to be
   wrong or vague in the others, re-order To Do, update the next free id. Bugs you found are already fixed.
4. **Version.** `uv version --bump minor` for a new feature, `uv version --bump patch` for anything
   else (fix, docs, tooling, dependencies). Set the same value in `src/grooveborn/__init__.py`
   (`__version__`); `tests/test_packaging.py` checks it.
5. **CHANGELOG.md.** New `## [x.y.z] - YYYY-MM-DD` section on top (`.claude/rules/docs.md`), lines
   written for users, ending with the epic's id. Update the compare links at the bottom.
6. **README.md** for user-visible changes: features, shortcuts, commands, layout. Short lists only. The project needs a new
   program, version or step on a computer? Its section "Clean computer" says so now (rule 20).
7. **CLAUDE.md and `.claude/rules/`** (rule 17). Record what the task taught; remove what became false.
   Details, features and pitfalls go into the matching rules file (new file: add `paths:` and a row in
   CLAUDE.md's table). CLAUDE.md itself changes only for a rule, the architecture or a pointer. Its text is in
   GEMINI.md and AGENTS.md, too (a hook copies it): commit all three, and what changed in `.agents/`.
8. **DECISIONS.md.** Every decision taken without asking: date, decision, why.
9. **Commit.** Stage explicit paths (`git add <files>`; never secrets, the guard hook scans them).
   Message: `GB-<id>: <imperative summary>` (or `fix:` / `chore:` / `docs:` without an epic), a short
   body with the why, and the attribution trailer, if the harness specifies one. Write the message with a
   heredoc (`git commit -F - <<'EOF'`); in PowerShell put it into a file outside the repo and use `git commit -F <file>`.
   "LF will be replaced by CRLF" warnings are harmless.
10. **Push, check CI, tag.** `git push`, in a call of its own (the guard blocks it together with a commit). Rejected?
    `git pull --rebase`, then push again. Never force-push.
    If CI runs, wait for it once: `gh run watch <id> --exit-status`. Red: fix it now (rule 6) and push the fix;
    it still belongs to this version. When it is green, `git tag vX.Y.Z` (the new version) and
    `git push origin vX.Y.Z`: a tag never moves once pushed, so it comes last.
    **Website:** if `web/public/` or `web/wrangler.json` changed, deploy it now and check the live headers
    (`.claude/rules/web.md`): the policy must change online before the release it describes.
11. **Store.** If the app itself changed and the change is worth a Store update, follow `store-release`: its texts belong into
    the version's commit, because the tag of step 10 sends the version to the Store (when two tasks ship in one session,
    one release covers both).
12. **Clean up.** Run the `cleanup` skill (rule 10). Ignored files or the memory changed in this session? `save` the
    private copy (CLAUDE.md).
13. **Report** to the user in their language: what was done, the version, the commit, the result of `save`,
    what's next.
