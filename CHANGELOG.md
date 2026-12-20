# Changelog

All notable changes to Grooveborn are listed here, newest first.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) (0.x until the 1.0 release).

## [0.1.4] - 2026-12-20

### Added
- Microsoft Store screenshots in Armenian and Russian, next to new English ones: the arrangement, step sequencer,
  mixer and instrument panel of the demo song, each set in its listing's language. (GB-5)

### Fixed
- Right after Grooveborn starts, Space plays the song and the computer-keyboard piano plays notes. Before, the
  tempo box had the keyboard focus, so Space and the piano keys went into it until you clicked somewhere else.
  (GB-5)
- A long track name no longer runs into the track type in the arrangement, and a plug-in track no longer prints
  the plug-in's long name over the track name: both are shortened with "…" to share the row. (GB-5)
- The piano roll's velocity lane heading is no longer cut off in Armenian ("Ուժգն․"). (GB-5)
- In the step sequencer, "Length" no longer touches its box. (GB-5)
- Armenian abbreviations in the app end with the Armenian period (․) instead of a Latin full stop, as Armenian
  typography requires ("Անջ․", "Ռեզոն․", "Արագ․" and 17 more). (GB-5)
- After a change that rebuilds the instrument panel (adding an effect, switching tracks) while one of its
  buttons had the keyboard focus, the focus no longer jumps into the tempo box, where Space and the piano
  keys would type. The mixer keeps the focus out of the tempo box too, and it no longer keeps replaced
  channel strips drawn behind the new ones until the next screen update. (GB-5)

### Developer
- `snap.py --store` renders the Store pictures at 1920×1080 into `store/screenshots/<lang>/`. `snap.py` no
  longer opens the sound card (it used to show the device's name in the status bar) or writes to `%APPDATA%`,
  and it draws symbols next to Armenian text the way Windows does. (GB-5)
- The UI tests no longer open the sound card or write to `%APPDATA%`. New tests cover the start-up focus, the
  header labels, the velocity heading, step sequencer spacing, panel rebuilds and Armenian punctuation.
  (GB-5)

## [0.1.3] - 2026-12-20

### Security
- The contributor tooling can no longer read Wrangler's login or local secret files, and refuses to commit them
  or a Cloudflare API token or OAuth token.

## [0.1.2] - 2026-12-20

### Security
- Opening a project file can no longer load a plug-in from a path written inside it. Plug-ins load only
  from your own plug-in scan, matched by format and ID. A plug-in the scan hasn't found is bypassed, and the
  device panel says why. Before, a crafted project could make Grooveborn run a library from anywhere,
  including a network share. (GB-3)
- Project and DAWproject files can no longer make Grooveborn contact another computer. Network paths
  (`\\server\share\…`), device paths, relative paths and `..` paths in them are treated as missing files and never
  opened, not even checked. (GB-3)
- Names in a project, DAWproject or MIDI file (tracks, patterns, samples, plug-ins, parameters) are always shown
  as plain text. Before, a name written as HTML could make a label or tooltip load a picture from another
  computer as soon as the file was opened. Track colours must be real colours, which closes the same hole in the
  mixer. (GB-3)
- A project's name can no longer point Save As or Export at a network share. Saving embeds only audio files,
  so a crafted project can't make you send back a document from your computer. (GB-3)
- Damaged plug-in data in a project (state, parameter list) or in the plug-in list can no longer stop a
  project from opening or leave a plug-in loaded in the background. (GB-3)

### Added
- Grooveborn's privacy policy is online in English, Armenian and Russian:
  https://grooveborn.cholakhyanerik.workers.dev/privacy/. The static page has no cookies, scripts or analytics. (GB-3)

### Fixed
- The privacy policy now describes exactly what Grooveborn keeps on your computer. That includes the
  recordings and unpacked audio in its own folder, the plug-in list, the error log (never sent), every setting
  with your recent projects and last-used folders, and the plug-in details inside a project file. The old text
  left these out. (GB-3)
- Audio unpacked when you open a project or import a DAWproject is deleted when you close the app. Before, it
  stayed in the app's folder forever. Each opened project now has its own folder, so two open Grooveborn
  windows no longer overwrite each other's files. Folders left by a crash or an older version are removed
  after two days. (GB-3)
- `errors.log` no longer grows without limit: above 1 MB it becomes `errors.old.log`. (GB-3)
- The Armenian Microsoft Store listing now addresses the reader formally, like the app, and the Russian and
  Armenian listings have their "What's new" line. (GB-3)

### Developer
- `web/`: a Cloudflare Worker with static assets only. Wrangler is pinned with its lock and runs without
  install scripts. Dependabot proposes updates monthly, at least 7 days after a release.
  `.claude/rules/web.md` describes the setup. (GB-3)
- `tests/test_web.py` checks the site's security headers, published files, links, translations and the
  Wrangler pin. It also ties the policy to the code: no networking code, every link the app opens and every
  setting it keeps must be named. (GB-3)
- `packaging/make_assets.py` also writes the website's favicons from the app logo; the `cleanup` skill leaves
  `node_modules` and `.wrangler` alone; `finish-task` deploys the site when it changes. (GB-3)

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

[0.1.4]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/cholakhyanerik/grooveborn/releases/tag/v0.1.0
