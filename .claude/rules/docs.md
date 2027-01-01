---
paths:
  - "README.md"
  - "CHANGELOG.md"
  - "TASKS.md"
  - "DECISIONS.md"
  - "SECURITY.md"
  - "THIRD_PARTY_NOTICES.md"
trigger: model_decision
description: "Read before you open or change README.md, CHANGELOG.md, TASKS.md, DECISIONS.md, SECURITY.md, THIRD_PARTY_NOTICES.md: Project documents (rules 5, 7, 12, 17, 20)"
---

# Project documents (rules 5, 7, 12, 17, 20)

All of them are written in **English** (rule 7). The app's own texts and the Store listing are in three
languages (`i18n.md`).

## README.md
- Short lists and tables, no long paragraphs. Sections: what it is, features, quick start, clean computer, using it,
  project layout, Store, support, licence.
- "Clean computer" (rule 20) takes a new computer from nothing to the running app, without guesses: the programs with their
  versions, the commands in their order, and how to check the result. It changes in the session that changes one of them.
  - Try a new step on a computer that doesn't have it yet: a fresh clone with an empty `UV_CACHE_DIR`, a bare `ubuntu` container.
  - Everybody can read it: no secrets, and steps that need the owner's accounts are marked "owner only".
  - `test_packaging.py` compares its versions with `.python-version` and Wrangler's, and the order of its steps.
- History ("since 0.3") belongs in the CHANGELOG; the roadmap is TASKS.md.

## CHANGELOG.md
- [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), newest first: `## [x.y.z] - YYYY-MM-DD`
  with `Added` / `Changed` / `Fixed` / `Security` / `Dependencies` / `Developer` sections.
- Written for users; each line ends with the epic's id (`(GB-51)`) when there is one.
- Compare links at the bottom: `[x.y.z]: https://github.com/cholakhyanerik/grooveborn/compare/vA...vB`.

## TASKS.md (rule 5)
- A board of epics: `In Progress` (one at most) → `To Do` (priority order) → `Waiting` (something outside has to happen
  first) → `Backlog` (after 1.0).
- Epic: `### GB-<n> · <title>`, a line `priority · area · depends on · from <older ids>`, then **Goal**, **To do** and
  **Done when**, the last two as `- [ ]` lists. `tests/test_tasks.py` checks the form.
- Size: one large part of the project that one session completes. Small work joins the epic it belongs to; it gets no epic
  of its own. What is too much for a session becomes two epics, each whole by itself.
- Priority: `P1` needed for 1.0, `P2` should be in 1.0, `P3` later.
- Ids only grow (the next id is in the header). A finished epic is deleted, never marked done; ids of what an epic took over
  stay in its `from`, because the CHANGELOG and DECISIONS.md name them.
- Bugs are never filed: they are fixed in the session that finds them (rule 6).

## DECISIONS.md (rule 12)
- Decisions taken without asking, newest first, under a `## YYYY-MM-DD` heading: **the decision**,
  then why. Revisit by adding a new entry; don't rewrite old ones.

## SECURITY.md
- How to report a vulnerability privately (GitHub's private reporting), supported versions, scope.
