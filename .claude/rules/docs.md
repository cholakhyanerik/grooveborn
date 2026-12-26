---
paths:
  - "README.md"
  - "CHANGELOG.md"
  - "TASKS.md"
  - "DECISIONS.md"
  - "SECURITY.md"
  - "THIRD_PARTY_NOTICES.md"
trigger: model_decision
description: "Read before you open or change README.md, CHANGELOG.md, TASKS.md, DECISIONS.md, SECURITY.md, THIRD_PARTY_NOTICES.md: Project documents (rules 5, 7, 12, 17)"
---

# Project documents (rules 5, 7, 12, 17)

All of them are written in **English** (rule 7). The app's own texts and the Store listing are in three
languages (`i18n.md`).

## README.md
- Short lists and tables, no long paragraphs. Sections: what it is, features, quick start, using it,
  project layout, Store, support, licence.
- History ("since 0.3") belongs in the CHANGELOG; the roadmap is TASKS.md.

## CHANGELOG.md
- [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), newest first: `## [x.y.z] - YYYY-MM-DD`
  with `Added` / `Changed` / `Fixed` / `Security` / `Dependencies` / `Developer` sections.
- Written for users; each line ends with the card id (`(GB-12)`) when there is one.
- Compare links at the bottom: `[x.y.z]: https://github.com/cholakhyanerik/grooveborn/compare/vA...vB`.

## TASKS.md (rule 5)
- A Jira/Trello-style board: `In Progress` → `To Do` (priority order) → `Backlog`.
- Card: `### GB-<n> · <title>`, then a line `type · priority · size · epic · depends on`, one line of
  why, and `- [ ]` acceptance criteria.
- Types: `feature` `ux` `chore` `test` `ci` `docs` `security` `perf`. Priority: `P1` needed for 1.0,
  `P2` should be in 1.0, `P3` later. Size: `XS` ≤ 30 min, `S` ≤ 2 h; split anything bigger first.
- Ids only grow (the next id is in the header); a finished card is deleted, never marked done.
- Bugs are never cards: they are fixed in the session that finds them (rule 6).

## DECISIONS.md (rule 12)
- Decisions taken without asking, newest first, under a `## YYYY-MM-DD` heading: **the decision**,
  then why. Revisit by adding a new entry; don't rewrite old ones.

## SECURITY.md
- How to report a vulnerability privately (GitHub's private reporting), supported versions, scope.
