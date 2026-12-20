# Decisions

Decisions taken without asking ([CLAUDE.md](CLAUDE.md) rule 12), newest first.
Each entry: the decision, then why. Revisit an entry by adding a new one; don't rewrite history.

## 2026-12-20 (GB-5)

- **GB-1 skipped again; GB-5 taken.** This session has no browser tool either, and GB-2 and GB-4 wait on GB-1.
  *Why:* rule 12; GB-5 was the first To Do card with nothing to wait for.
- **All three screenshot sets were rendered again, English too, and moved to `store/screenshots/<lang>/`**
  (README points at `en/`). *Why:* the English pictures came from an older build (no Plug-ins browser tab,
  a text cursor in the tempo box, an outline behind the mixer's first strip). Every listing should show the
  same, current window, and one folder per language matches how Partner Center takes them.
- **The Store scene is fixed in `snap.py --store`:** bar 6 of the demo, the Lead melody open (Drums for the step
  sequencer), a Pad filter sweep, meters and CPU from rendering two beats of the demo, the browser on its
  Instruments tab. *Why:* it repeats exactly, shows real features (automation, effects, presets) and real
  numbers, and never shows the owner's folders or sound card.
- **The Pad sweep exists only in the screenshot scene, not in the demo.** *Why:* changing the demo changes what
  every new user hears; that would be a product decision, not part of a screenshot card.
- **`snap.py` substitutes `Segoe UI Symbol` for missing glyphs instead of adding it to the app's font list.**
  *Why:* the real Windows window already draws "↳" next to Armenian text (checked on the native platform);
  only the offscreen platform lacks the fallback.
- **The Armenian velocity heading is "Ուժգն․"** (translator), not a smaller font. *Why:* the full word is
  64 px in a 52 px column, the abbreviation keeps the term the undo entry uses, and 6 pt text would be hard to
  read. The heading is also elided now, so a future translation can't overflow it.
- **A plug-in track's type label (the plug-in's name) gets at most 45 % of the header row.** *Why:* the track
  name is what the user chose and needs most; the type is a hint.
- **When a panel rebuilds around the focused widget, the panel itself takes the focus** (`clear_layout`), not
  the arrangement. *Why:* the user was working in that panel; keeping the focus there means Space and the
  piano keys still work, without moving them to another part of the window.
- **Version 0.1.4 (patch).** *Why:* fixes and Store pictures, no new feature.

## 2026-12-20

- **Wrangler's login and local secrets are out of Claude's reach**, by the owner's decision after the GB-3 audit:
  `settings.json` denies Read on `.wrangler/`, `node_modules/.cache/`, `.dev.vars*` and Wrangler's global config
  (Windows, Linux and macOS locations), and the guard treats those files and Cloudflare/OAuth tokens as secrets.
  *Why:* Wrangler needs them to deploy, Claude never does; checked with dummy files that the reads are refused.
- **Version 0.1.3 (patch).** *Why:* tooling only; the app is unchanged.

## 2026-12-19 (GB-3)

- **GB-1 and GB-2 skipped this session; GB-3 taken instead.** GB-1 needs the product identity from Partner
  Center, and this session has no browser tool (no Claude in Chrome, no built-in browser), and `store.env` doesn't
  exist on this machine. GB-2 depends on GB-1. GB-1 now says it needs a browser tool. *Why:* rule 12. The identity
  values can't be guessed, and a made-up identity would produce a package the Store rejects.
- **The website copies wholagged's proven setup:** one Worker named `grooveborn` with static assets only,
  served at `grooveborn.cholakhyanerik.workers.dev` (the account's existing workers.dev subdomain). It has the
  same strict CSP and headers, Wrangler pinned through `package.json` + lock, and no logs and no telemetry.
  *Why:* already reviewed and deployed in the owner's other project. A custom domain can come later without
  changing the pages.
- **The website is now the only copy of the privacy policy; `store/PRIVACY.md` is removed.** *Why:* two copies
  drift. The old file was already incomplete: it left out the error log, the settings (recent projects), the
  plug-in list cache and the recordings in app-data, and it said recordings go "where you choose". The new
  pages state what the code really does, and `test_web.py` ties the policy to the code (no networking imports;
  every URL in `src/` named on every page).
- **The privacy page links only GitHub for now, not the Store.** *Why:* the product has no Store ID until GB-1/GB-4;
  GB-4 adds the Store link first in every footer.
- **`web/**` is added to CI's paths, and Dependabot gets an npm entry for `/web`.** *Why:* `test_web.py` checks
  the site, so changes there must run it. A web commit is rare and cheap (rule 11). Dependabot keeps the one
  pinned tool current, like uv and the actions.
- **The favicons come from `make_assets.py` (Qt's `QSvgGenerator` + `draw_logo()`).** *Why:* one logo geometry
  for every icon. The script also re-encodes the Store tiles byte-for-byte differently with the current Qt
  (pixels identical, checked), so those weren't committed.
- **The hy/ru privacy pages differ from wholagged's in two ways.** They address the reader formally (вы / Դուք,
  not ты / դու), and the Armenian writes loanwords in Armenian script (հավելված, անալիտիկա, դիտարկիչ). `cookie`,
  `issue` and `IP` stay Latin. *Why:* `i18n.md` and Grooveborn's own UI strings do it this way. The same review
  made the Armenian Store listing formal too (rule 6).
- **Two security bugs found by the GB-3 reviews were fixed in the same version** (rule 6), not filed: a
  project file could load a native plug-in from any path, network shares included, and sample paths in project
  and DAWproject files could make Windows connect to another computer.
  - **Plug-ins match the scan by (format, uid), preferring the same file.** The project's own path is never
    loaded; the scanned file is. *Why:* a project moved to another computer still finds the same installed
    plug-in, and a hostile one can only pick among plug-ins the user already installed and scanned.
  - **Without a lookup the engine loads no plug-in at all.** *Why:* a secure default. Every real caller (main
    window, export, `render_offline`) passes the registry; tests pass their own.
  - **External sample paths: local absolute paths still load** (older saves), anything else becomes missing.
    *Why:* rule 4 for old projects, and the check is pure text, so no path is touched before it's accepted.
- **Unpacked audio goes into a new folder per load and is removed on a normal close; recordings are not
  removed.** *Why:* the project file holds its own copy of unpacked audio. Recordings of an unsaved project
  may still be wanted, and deleting a user's takes is not this task's decision. Folders left by a crash or older
  versions are swept at start when untouched for two days; a running window touches its own every 2 minutes,
  so another window's folders are never swept.
- **A focused re-audit of those fixes found three more ways a file could reach the network or the user's files**,
  also fixed now (rule 6): HTML-looking names in labels, tooltips and message boxes (`<img src="//host/…">`), track
  colours pasted into stylesheets (`url(//host/…)`), and project names as default save paths (`\\host\share`).
  - **Plain-text helpers at display time** (`plain_label`, `plain_tip`, `show_message`), not stripping `<` from
    names on load. *Why:* names stay exactly as the user wrote them; a test walks the whole window.
  - **`.grooveborn`: every outside sample path is "missing"; saves embed only audio files.** *Why:* every
    version has stored audio inside the file, so only a crafted file has outside paths (rule 4 holds). A
    DAWproject's outside file must be a local audio file.
  - **Accepted, not changed:** mapped network drive letters (the user set them up); a project choosing which
    *scanned* plug-in to instantiate and handing it a state blob (as in every DAW); the plug-in install path
    stored in projects (the policy says so).
- **`errors.log` rotates at 1 MB into one `errors.old.log`.** *Why:* bounded, and the newest errors stay readable.
- **App data stays in the roaming AppData folder.** *Why:* moving it to local AppData needs a migration of
  `plugins.json` and the autosave; it's a design choice, not a defect. A domain roaming profile is rare for
  this app's users.
- **Not changed on a subagent's suggestion: `.claude/settings.json` deny rules and `guard.py`'s secret list**
  (Wrangler's account cache, `.dev.vars`). *Why:* they govern what Claude may do, so the owner decides; the
  files are git-ignored meanwhile, and the commit-time scan still covers what gets staged.
- **Version 0.1.2 (patch).** *Why:* fixes, docs and infrastructure; no new app feature.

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
