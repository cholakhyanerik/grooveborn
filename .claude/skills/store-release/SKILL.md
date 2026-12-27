---
name: store-release
description: Prepare a Microsoft Store update of Grooveborn - check the version, build and test the MSIX on Windows, and prepare the submission texts in three languages (rule 18). Use when a shipped change should reach Store users.
---

# Microsoft Store release

The owner's Partner Center account already exists and publishes apps (rule 18): never plan an account
registration. Read `.claude/rules/packaging.md` first.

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
6. **Submit.** Upload the `.msix` as a new submission of the existing Grooveborn product. Texts and pictures: "Export
   listings" in Partner Center, then `uv run --no-project python .claude/skills/store-release/listing_folder.py
   <exported.csv> dist/store-listing` (`--first-release` leaves "What's new" empty), then "Import listings" with that
   folder. Keep the capability notes (`runFullTrust`: desktop app; `microphone`: recording only) and the privacy policy
   URL. Working with the owner? One small step per message, with the names of the buttons as they are on the page.
   Do it yourself in Partner Center with the browser tools (Claude in Chrome, where
   the owner is signed in). Without a browser tool in the session, leave the MSIX and the texts ready
   and say so in the report; the automated-submission card in TASKS.md removes this step.
7. **Record** the submitted version in the CHANGELOG entry ("Store: submitted") and clean up `dist/`.
