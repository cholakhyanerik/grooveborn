---
paths:
  - "packaging/**"
  - "store/**"
  - "pyproject.toml"
  - "uv.lock"
  - ".python-version"
  - "src/grooveborn/__init__.py"
trigger: model_decision
description: "Read before you open or change packaging/**, store/**, pyproject.toml, uv.lock, .python-version, src/grooveborn/__init__.py: Versions, builds and the Microsoft Store (rules 1, 2, 7, 18)"
---

# Versions, builds and the Microsoft Store (rules 1, 2, 7, 18)

## Version
- One version in two places: `pyproject.toml` (`uv version --bump patch|minor`) and `__version__` in
  `src/grooveborn/__init__.py`; `tests/test_packaging.py` checks they match.
- Semantic versioning, 0.x until 1.0. The MSIX version is `<version>.0` (the Store needs four parts,
  the last one 0); `build_msix.ps1` derives it.
- Every Store submission needs a higher version than the last one published.

## Python and uv
- `.python-version` = the newest stable CPython on the system (rule 1); `requires-python` is
  `>=X.Y,<X.Y+1`. `tests/test_packaging.py` checks they agree.
- `[build-system]` requires `uv_build>=<floor>,<next minor>` and must allow the installed uv.
- uv on this machine is installed with pip in the system Python, so `uv self update` doesn't work:
  update it with `py -m pip install --upgrade uv` (the only pip command the guard allows).

## Lazy imports
- Heavy optional modules use Python 3.15 `lazy import` (or a function-level import) for a fast start.
  Every such module must also be in `packaging/grooveborn.spec` `hiddenimports`.

## Builds
- PyInstaller one-folder build, no UPX (fast start; Qt stays as separate LGPL DLLs):
  `uv run pyinstaller packaging/grooveborn.spec --noconfirm --clean`. The same spec makes the macOS
  `.app` and the Linux folder.
- MSIX (Windows, needs the Windows SDK):
  `powershell -ExecutionPolicy Bypass -File packaging\windows\build_msix.ps1` → `dist\Grooveborn-<v>.0-x64.msix`;
  `-Register` installs it locally for a test.
- The package identity comes from `packaging/windows/store.env` (git-ignored; copy
  `store.env.example`, values from Partner Center → Product identity). Never commit it.
  The permission settings keep agents from reading or writing it: only the owner creates or changes it.
- Testing the package: `-Register` needs Developer Mode, which only the owner can turn on. After a full build,
  `Add-AppxPackage -Register build\msix\AppxManifest.xml` installs the same files without building again.
- The packaged app gets its own app data (`%LOCALAPPDATA%\Packages\<family>\LocalCache\Roaming`) only where
  `%APPDATA%\Grooveborn` doesn't exist. On a development PC it reads and writes the ordinary folder; only its settings
  (registry) are its own. `Invoke-CommandInDesktopPackage` runs a command inside the package to look.
- No build for users contains `*-asio.dll` (Steinberg's licence, GB-59): the spec removes it, `build_msix.ps1` checks.
  `audio/asio.py` tells the app whether ASIO is there; `SD_ENABLE_ASIO` without the library makes sounddevice fail.
- Capabilities: `runFullTrust` (desktop app) and `microphone` (recording only). Explain both in the
  submission notes.
- Every build has the network of "Separate into Tracks" in `_internal/models/` (455 MB). It isn't in git:
  `uv run python packaging/stem_model.py` makes it once per computer (downloads 1.8 GB into `build/stem-model/`, which
  `cleanup` removes). The spec and `build_msix.ps1` stop without it.

## Microsoft Store (rule 18)
- The app's page: `https://apps.microsoft.com/detail/9PN2BQL0TGLS`; `?hl=hy-am&gl=AM`, `?hl=ru-ru`
  or `?hl=en-us` picks the language. After "successfully processed" from Partner Center it takes up to two hours to
  show a new version.
- The owner already has a Partner Center developer account that publishes apps: never plan an account
  registration. The Store signs the uploaded MSIX; no code-signing certificate in the repo.
- Listing texts: `store/listing.md` (en-us, ru-ru, hy-am); screenshots: `store/screenshots/<lang>/`
  (1920×1080, one set per listing language, rendered by `snap.py --store`, `run-app` skill);
  privacy policy: the website in `web/` (URL in the listing; must stay true: `web.md`).
- **A version reaches the Store by its tag** (`ci.md`, `store.yml`): package, texts and pictures of `store/`. Before the
  tag, write "What's new in X.Y.Z" in all three languages; without it the version isn't sent. The files win: a text that is
  changed in Partner Center goes back with the next version. By hand stay *Properties*, *Pricing* and *Submission options*.
- Never edit a submission in Partner Center that the API made: it couldn't be committed any more.
- Which version the Store offers now, without a login: `PackageFullName` in the answer of
  `https://displaycatalog.mp.microsoft.com/v7.0/products/9PN2BQL0TGLS?market=US&languages=en-us`.
- By hand, Partner Center imports the listing: "Export listings" gives a table, `listing_folder.py` (`store-release`) fills it from
  `store/listing.md` and adds the pictures, "Import listings" → "Import folder" takes the folder. Every text and
  picture path is checked there, and nothing is saved while one of them is wrong.
- "What's new" for a submission comes from the CHANGELOG entry, in all three languages.
- The release procedure is the `store-release` skill.

## Third-party notices
- A new dependency or bundled file needs its licence in `THIRD_PARTY_NOTICES.md`.
