# Changelog

All notable changes to Grooveborn are listed here, newest first.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) (0.x until the 1.0 release).

## [0.1.1] - 2026-12-19

### Fixed
- The website button in *Help → About* opened a page that doesn't exist; it now opens the project's GitHub page.
  CLAP plug-ins receive the correct host URL too.
- The browser's tabs (*Files*, *Instruments*, *Plug-ins*) were cut off in Armenian and Russian and the last one
  hid behind scroll arrows. The panel now opens wide enough for its titles; when you make it narrower, the titles
  shorten with "…" and show in full as a tooltip.

### Security
- Signing keys, `.env` and credential files are git-ignored, and the contributor tooling refuses to commit secrets.
- Dependabot alerts, Dependabot security updates and private vulnerability reporting are on ([SECURITY.md](SECURITY.md)).

### Developer
- `CLAUDE.md` rewritten around the owner's 18 project rules; the details moved to path-scoped `.claude/rules/` files.
- New project documents: [TASKS.md](TASKS.md) (the road to 1.0), [DECISIONS.md](DECISIONS.md), [SECURITY.md](SECURITY.md)
  and this changelog.
- Claude Code tooling: subagents (`code-reviewer`, `security-auditor`, `perf-auditor`, `translator`, `test-engineer`),
  skills (`start-task`, `finish-task`, `update-deps`, `add-device`, `run-app`, `store-release`, `cleanup`) and hooks
  (session report, command guard, post-edit checks, a stop check that runs the tests).
- CI uses less: it runs only when code changes, cancels outdated runs, tests macOS only on pull requests and manual
  runs, and stops after 15 minutes. Actions are pinned to commit SHAs with a read-only token.
- New tests: the browser tabs in all three languages, one version everywhere, the Claude hooks and the size of
  `CLAUDE.md`.

## [0.1.0] - 2026-12-19

### Added
- First public version: arrangement with MIDI and audio clips, piano roll, step sequencer, synth, drums and sampler,
  nine effects, mixer with sends and automation, tempo automation, audio warping, VST3 and CLAP plug-ins,
  audio and MIDI recording, export to WAV/FLAC/OGG/stems/MIDI/DAWproject, UI in Armenian, Russian and English.

[0.1.1]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/cholakhyanerik/grooveborn/releases/tag/v0.1.0
