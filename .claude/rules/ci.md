---
paths:
  - ".github/**"
trigger: model_decision
description: "Read before you open or change .github/**: GitHub Actions and Dependabot (rules 9, 11)"
---

# GitHub Actions and Dependabot (rules 9, 11)

## What runs
- `.github/workflows/ci.yml`: `uv sync --locked` + `uv run pytest`.
  - Push to `main`: Ubuntu + Windows. Pull requests and manual runs: + macOS.
  - Only when code-relevant paths change (`src`, `tests`, `.claude`, `.agents`, `CLAUDE.md`, `GEMINI.md`, `AGENTS.md`,
    `pyproject.toml`, `uv.lock`, `.python-version`, `packaging`, `store`, `web`, workflows). Docs-only commits run nothing.
- `.github/dependabot.yml`: weekly; GitHub Actions in one grouped PR; uv minor+patch in one grouped
  PR, each major in its own PR; npm in `/web` (Wrangler, `web.md`) in one PR. Their PRs run CI on all three OSes before merge.
- `.github/workflows/store.yml`: tag `vX.Y.Z` → Microsoft Store.
  - `gate` (seconds): goes on only if "What's new in X.Y.Z" in `store/listing.md` names the tag's version, and `ci.yml` has
    passed for the commit. `build` (Windows, about 10 minutes): makes the model, runs `build_msix.ps1`, starts the built app
    (`smoke_test.py`). `submit`: `store/submit.py` sends it to Partner Center and waits until it is taken in.
  - Try a change of it before the tag: `gh workflow run store.yml --ref <branch>` builds with a test identity and sends
    nothing. A tag never moves, so a fault in its own files (this workflow, the spec, `smoke_test.py`) can't be repaired: it
    needs the next version, with "What's new" for that one.
  - Environments: `store` (the package's identity) and `store-submit` (Entra's ids) are open to tags `v*` only;
    `store-test` is empty. Tags `v*` are protected by the ruleset `release-tags`.
  - The package is an artifact that anyone signed in to GitHub can download for 3 days: nothing private may be in it.
  - "still on its way": the version before is in certification (hours to days). When the Store offers it, start the failed job
    again (`gh run rerun <id> --failed`) within 3 days, while the package is kept; later the whole run.
- After a push, check the run once: `gh run list --limit 1`, then `gh run watch <id> --exit-status`.

## Budget (rule 11: the owner runs Actions in many repositories)
- This repo is public, so standard GitHub-hosted runners don't use the account's free minutes. Keep
  it lean anyway, so the same workflow stays cheap if copied to a private repo:
  - narrow `paths`, `concurrency` with `cancel-in-progress`, `timeout-minutes`, `fail-fast: true`;
  - macOS (10× minutes in private repos) only on PRs and manual runs;
  - no uv cache (a cold `uv sync` is a few seconds; saving the cache costs more);
  - no cron jobs, no artifacts unless a release needs them.
- Run `uv run pytest` locally before pushing; never push just to see whether CI passes.

## Security
- `permissions: contents: read` at the top of every workflow; grant more per job only when needed.
- Third-party actions are pinned to a full commit SHA with a `# vX.Y.Z` comment; Dependabot bumps both.
  Look up a SHA with `gh api repos/<owner>/<action>/commits/<tag> --jq .sha`.
- `actions/checkout` with `persist-credentials: false`.
- No password for the Store exists: Entra ID trusts the OIDC token of environment `store-submit` of this repository, and
  nothing else. `id-token: write` belongs to the job `submit` alone, which runs only our own standard-library script. Its log
  is public: never print a token, the upload address, an id or a mail address (`submit.shown()`).
- Never use `pull_request_target` or `workflow_run` with code from a PR; never echo secrets.
- Repo settings (on): secret scanning + push protection, Dependabot alerts and security updates,
  private vulnerability reporting (`SECURITY.md`).

## Pitfalls
- A manual run on `main` cancels the push run that is going on there (`concurrency`), and the session report then says
  "cancelled". Start it on a temporary branch: `git push -u origin ci-<task>`, `gh workflow run ci.yml --ref ci-<task>`,
  and delete the branch afterwards. Worth it when new tests depend on the system (fonts, focus, menus, speed): pushes
  don't run macOS.
- A macOS job can end as "not acquired by Runner": GitHub had no machine free, which says nothing about the code.
- `astral-sh/setup-uv` no longer publishes moving major tags (`v10`): always pin an exact release.
- Linux runners need `libportaudio2 libegl1 libxkbcommon0 libgl1` for sounddevice and headless Qt.
- A pushed tag runs the workflow file *of the tagged commit*: `v0.1.0` still has the old "every push"
  workflow, so re-pushing it starts a full run; cancel such a run (`gh run cancel <id>`).
- Docs-only commits don't run CI, so renaming a file a rules glob names (README, CHANGELOG,
  `store/listing.md`) is caught only locally: the Stop hook runs the tests on every rename or delete.
