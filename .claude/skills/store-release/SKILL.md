---
name: store-release
description: Bring a version of Grooveborn to the Microsoft Store - write What's new in three languages, tag it, and watch store.yml build and submit it; the way by hand when that fails (rule 18). Use when a shipped change should reach Store users.
---

# Microsoft Store release

The owner's Partner Center account already exists and publishes apps (rule 18): never plan an account
registration. Read `.claude/rules/packaging.md` first.

## The usual way: the tag sends it

1. **Texts,** before the version's commit: "What's new in X.Y.Z" in `store/listing.md` in en-us, ru-ru and hy-am (`translator`
   subagent), for users, from what changed since the version the Store offers now. New features → the feature list, too.
   Visible changes → the pictures again: `uv run python .claude/skills/run-app/snap.py --store --out store/screenshots`
   (`run-app`), look at all twelve. `tests/test_store_submit.py` checks what the Store would refuse.
2. **Tag** (finish-task step 10): `store.yml` starts. `gh run watch <id> --exit-status`, in the background.
3. **Red?** The log says why.
   - "still on its way": the version before is in certification; see `ci.md`.
   - No network, or the Store or GitHub had a bad moment: `gh run rerun <id> --failed`.
   - A fault in the tagged commit itself: fix it, try it with `gh workflow run store.yml --ref main`, then the next version,
     with "What's new" for its number. The tag stays.
4. **Record** "Store: submitted" in the CHANGELOG entry. Certification takes hours; then the Store updates its users.

## By hand, when that can't work

1. **Ready?** `main` is pushed, CI is green, the CHANGELOG has the version's entry.
2. **Identity.** `packaging/windows/store.env` must exist (git-ignored; values from Partner Center →
   Grooveborn → Product identity). Missing: see the STORE cards in TASKS.md; don't invent values.
3. **Build** (Windows, Windows SDK on PATH), outside the repo's tracked files:
   `powershell -ExecutionPolicy Bypass -File packaging\windows\build_msix.ps1` →
   `dist\Grooveborn-<version>.0-x64.msix`.
4. **Test the package:** `build_msix.ps1 -Register` installs it; start Grooveborn from the Start menu,
   open the demo, play, record a few seconds, export a WAV, close. Uninstall the test package afterwards
   (`Get-AppxPackage *Grooveborn* | Remove-AppxPackage`).
5. **Texts.** "What's new" from the CHANGELOG entry in en-us, ru-ru and hy-am (update the
   `What's new` lines in `store/listing.md`, `translator` subagent). New features → update the
   listing's feature list. For UI changes, render the screenshots again in all three languages:
   `uv run python .claude/skills/run-app/snap.py --store --out store/screenshots` (`run-app`), look at
   all twelve. Step 6 uploads them with the texts.
6. **Submit.** First make sure that `store.yml` isn't sending the same version. Upload the `.msix` as a new submission of
   the existing Grooveborn product. Texts and pictures: "Export listings" in Partner Center, then `uv run --no-project python .claude/skills/store-release/listing_folder.py
   <exported.csv> dist/store-listing` (`--first-release` leaves "What's new" empty), then "Import listings" with that
   folder. Keep the capability notes (`runFullTrust`: desktop app; `microphone`: recording only) and the privacy policy
   URL. Working with the owner? One small step per message, with the names of the buttons as they are on the page.
   Do it yourself in Partner Center with the browser tools (Claude in Chrome, where
   the owner is signed in). Without a browser tool in the session, leave the MSIX and the texts ready
   and say so in the report.
7. **Record** the submitted version in the CHANGELOG entry ("Store: submitted") and clean up `dist/`.
