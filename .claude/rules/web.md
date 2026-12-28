---
paths:
  - "web/**"
  - "tests/test_web.py"
trigger: model_decision
description: "Read before you open or change web/**, tests/test_web.py: The website (`web/`, rule 16)"
---

# The website (`web/`, rule 16)

## Hosting
- One Cloudflare Worker, `grooveborn`, with static assets only: `web/wrangler.json` has no `main`, so
  Cloudflare serves `web/public/` as it is and `web/public/_headers` applies to every response. A page that
  ever needs code gets a Worker script; its responses then need the headers set in the script.
- URL: `https://grooveborn.cholakhyanerik.workers.dev` (no custom domain yet). The privacy policy is
  `/privacy/` (English: the URL in `store/listing.md` for Partner Center), `/hy/privacy/` and `/ru/privacy/`;
  `_redirects` sends `/`, `/hy` and `/ru` there (302). Version preview URLs are off (`preview_urls`).
- `send_metrics: false` (no Wrangler telemetry) and `observability` off (no request logs): the policy says
  the site keeps nothing. `test_web.py` asserts both. Keep Cloudflare's Bot Fight Mode, challenges and Web
  Analytics off for this site: they add cookies or a script, and the policy says the page has neither.
- Cloudflare adds `Report-To`/`NEL` (Network Error Logging) to every response on workers.dev; the policy's
  "This website" section says so. Change that sentence if a custom domain turns NEL off.
- Only the files in `PUBLIC_FILES` (`test_web.py`) may be in `web/public/`: everything there is published.

## Wrangler
- The only tool, pinned exactly in `web/package.json` + `package-lock.json` (`test_web.py` checks the pin and
  that every locked package comes from registry.npmjs.org with a sha512 hash). Dependabot (npm, `/web`)
  opens a monthly PR for releases at least 7 days old (`cooldown`): Wrangler runs with the owner's Cloudflare
  login. By hand, pick a version that old too: in `web/`, `npm install --save-dev --save-exact wrangler@<version>`,
  then `npm audit` and `npm audit signatures`.
- Install exactly the lock, never with install scripts (a static deploy needs none; `web/.npmrc` has
  `ignore-scripts=true`, `test_npm_never_runs_install_scripts`): `npm ci --ignore-scripts --prefix web`.
- Deploy after every change to `web/public/` or `wrangler.json` (finish-task), with the owner's saved
  Wrangler login: `node web/node_modules/wrangler/bin/wrangler.js deploy -c web/wrangler.json`, then check
  the live headers: `curl -sI https://grooveborn.cholakhyanerik.workers.dev/privacy/`. CI never deploys: no
  Cloudflare token lives in GitHub (rule 11).
  - Never `npx wrangler`: npx can fall back to a global or cached Wrangler. The path above runs only the
    locked file. Don't mix in `cf` (Cloudflare's newer CLI): it keeps its own login.
  - Wrangler prints the owner's login email: never copy deploy output into the repo, an issue or a commit.
    Its account cache (`.wrangler/cache/` in the folder you deploy from, the repo root) holds private details
    too; `.wrangler/`, `node_modules/` and `.dev.vars*` are git-ignored (never `git add -f`), and the
    `cleanup` skill leaves `node_modules` and `.wrangler` alone. `settings.json` denies Read on them and on
    Wrangler's global login config, and the guard hook refuses to commit them (`claude-tooling.md`).
  - Wrangler's warning about a missing `billing:write` OAuth scope is harmless for a deploy.

## Pages
- Plain HTML and `/style.css` in the app's colours (`ui/theme.py` tokens). No script, no inline `style`, no
  `<style>`, nothing loaded from another origin: the CSP is exactly `default-src 'none'` plus `'self'` styles
  and images. `test_web.py` checks the headers, that pages use only `ALLOWED_TAGS`, that outside links go only
  to `OUTSIDE_LINKS` and `STORE_LINKS` (never a look-alike repo, a `\` or a dot segment, even percent-encoded), that site links
  lead to files and that every page has the favicon and stylesheet. A new tag or outside site is a reviewed
  change to those lists.
- Favicons (`favicon.svg`, `favicon-32.png`) are written by `packaging/make_assets.py` from `draw_logo()`;
  never edit them by hand. It also rewrites the Store tiles: commit those only when the logo changed (a new
  Qt version re-encodes identical pixels).
- Three languages (rule 14): the English page is the source; `hy` and `ru` mirror it tag for tag
  (`test_translations_keep_the_english_structure`; the `translator` subagent). The language bar is
  English · Հայերեն · Русский on every page; menu names quote the app's own `tr()` strings.
- No owner's private details on any page (rule 9): contact goes through GitHub issues.
- Every policy page's footer links the app in the Microsoft Store first, in the page's own language (`STORE_LINKS` in
  `test_web.py`), then the project on GitHub. Armenian needs the country, too (`?hl=hy-am&gl=AM`): without
  `gl` the Store shows English. Check with single requests and pauses: it answers a burst with 403.

## The privacy policy must stay true
- It must match what the code does. Tests tie it to the code:
  - `test_the_app_code_has_no_networking`: no networking imports, computed imports, network DLLs or URLs
    built at run time in `src/` (a tripwire; file loading has its own checks, below);
  - `test_the_privacy_policy_names_every_page_the_app_opens`: every `http(s)://` string literal in `src/`
    (docstrings excluded) appears whole on every page;
  - `test_the_privacy_policy_covers_every_setting`: the QSettings keys equal `SETTINGS_IN_POLICY`.
- What a hostile file can make the app touch is part of the policy too ("it ignores network locations written
  in project files"): outside sample paths (`local_audio_path`, `core.md`), plug-ins only through the user's
  scan (`find_scanned`, `audio.md`), names shown as plain text and colours checked (`ui.md`), default save
  paths built from `safe_file_stem()`. A change that weakens any of these makes the policy untrue.
- Kept on the computer: projects and exports (with each plug-in's name, settings and install path), the
  app-data folder (recordings, `plugins.json`, unpacked audio removed on a normal close, the autosave,
  `logs/errors.log` rotated at 1 MB) and `QSettings`.
- A task that adds a link in the app, a network target, a new stored file or setting, an update check or any data sent
  updates the policy in all three languages, with a new date, in the same task and before the release.
