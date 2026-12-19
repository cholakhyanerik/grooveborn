# Decisions

Decisions taken without asking ([CLAUDE.md](CLAUDE.md) rule 12), newest first.
Each entry: the decision, then why. Revisit an entry by adding a new one; don't rewrite history.

## 2026-12-19

- **The Claude tooling follows the owner's other project (wholagged):** the same layout of agents, skills, hooks,
  rules files, TASKS.md and DECISIONS.md, adapted to a DAW. *Why:* one way of working across the owner's projects.
- **A fifth agent, `perf-auditor`.** *Why:* rule 3 is critical for a real-time audio app and needs its own checklist.
- **Hooks run on the system Python through `uv run --no-project`**, standard library only. *Why:* a broken `.venv`
  must never break the guard or the session report; uv stays the only tool.
- **The guard allows exactly one pip command: `pip install --upgrade uv`.** *Why:* uv is installed with pip in the
  system Python here, so `uv self update` doesn't work; everything else must go through uv.
- **ruff is not enforced yet** (GB-16..18). *Why:* ruff 0.17's default rules report 97 findings in existing code;
  fixing them is its own task, and a blocking lint hook now would stop every edit of those files.
- **README stays in English only**; the app, the Store listing and the privacy page are in three languages.
  *Why:* rule 7 asks for English docs; rule 14 covers what users see.
- **Rule 18 read as "the Partner Center account exists".** Whether the Grooveborn product is already reserved there
  isn't visible from the repo (no `store.env` on this machine), so GB-1 checks it first.
- **The roadmap moved from README to TASKS.md, without the remark about the author's business entity.**
  *Why:* one place for plans; business details stay out of public files (rule 9).
- **CI on pushes to `main`: Ubuntu + Windows; macOS on pull requests and manual runs; no uv cache.**
  *Why:* rule 11. The repo is public, so standard runners are free here, but the workflow stays cheap if copied.
- **`astral-sh/setup-uv` is pinned to an exact release by SHA.** *Why:* it no longer publishes moving major tags;
  Dependabot updates SHA pins together with their version comment.
- **"Require SHA pinning" and an actions allow-list are not switched on yet** (GB-22). *Why:* first check that
  Dependabot's own runs keep working with them.
- **Browser tabs: a wider first panel and elided titles instead of shorter translations.** *Why:* the full words are
  the ones users know; the fix works for any language.
- **The NumPy 2.5 deprecation warning from `sounddevice` is left visible.** *Why:* it comes from the library (0.5.6
  is the latest); silencing it could hide our own warnings, and Dependabot will bring the fixed release.
- **Review of this change: all guard findings fixed** (push scan, commit messages, binary secret names,
  Windows paths, nested shells, line continuations, wrappers, deletes of the tree, read-only pip queries).
  *Why:* rule 6; the guard protects rule 9.
- **The review's "browser tabs still elided in the real window" was a measuring artefact**: without fonts the
  offscreen platform inflates text widths. With the system fonts the real window shows every tab in full at
  1366, 1400 and 1456 px in all three languages, so `tests/test_ui.py` now loads the system fonts and tests
  the real window too.
- **A docs-only rename that breaks a rules glob is caught locally, not in CI.** *Why:* adding docs to CI's
  paths would run CI for every docs commit (rule 11); the Stop hook already tests on renames.
- **Version 0.1.1 (patch) with tags `v0.1.0` (first commit) and `v0.1.1`.** *Why:* two small user-facing fixes plus
  tooling; tags make the CHANGELOG's compare links work.
