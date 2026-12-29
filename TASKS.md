# TASKS

The task board for **Grooveborn**, kept like a Jira/Trello board. It is updated in every session
([CLAUDE.md](CLAUDE.md) rule 5): a finished card is deleted (its history goes to [CHANGELOG.md](CHANGELOG.md)),
new work is added as small cards, and the order of **To Do** is the priority order.

**Card format:** `### GB-<id> · <title>`, then `type · priority · size · epic · depends on`, one line of why,
and acceptance criteria. Types: `feature` `ux` `chore` `test` `ci` `docs` `security` `perf`.
Priority: `P1` needed for 1.0, `P2` should be in 1.0, `P3` later. Size: `XS` ≤ 30 min, `S` ≤ 2 h; bigger
cards are split before work starts. Bugs are never filed here: they are fixed in the session that finds them.

**Next free id:** GB-51

## Milestone 1.0: Grooveborn 1.0 on the Microsoft Store

Definition of done:
- published on the **Microsoft Store** with the listing, screenshots and a privacy-policy page in
  **Armenian, Russian and English**;
- the recording workflow is complete: **count-in** and **punch-in/out**;
- MIDI controllers work: **pitch bend, mod wheel, sustain, MIDI learn**;
- plug-ins are time-aligned (**delay compensation**);
- a hostile project file can't crash the app or fill the disk;
- speed is **measured** in the tests; lint is clean and enforced; CI is green;
- macOS and Linux builds can be downloaded from GitHub Releases.

Epics: `STORE` · `WEB` · `SEC` · `PERF` · `QUALITY` · `REC` · `MIDI` · `MIX` · `UX` · `XPLAT`

---

## In Progress

### GB-23 · Store: a version goes there by its tag
`ci` · `P1` · `S` · STORE · depends on: —
Removes the manual Partner Center step, and brings 0.2.0's tracks to the Store's users.
Done on 2026-12-29: `store.yml`, `store/submit.py`, GitHub's environments and tag ruleset; a trial build on `main` was green.
Waits for the owner's sign-in to Microsoft Entra (only they can do it).
- [ ] Entra admin center → the app that wholagged's releases use → Certificates & secrets → Federated credentials: a second
      one for this repository. Issuer `https://token.actions.githubusercontent.com`, audience `api://AzureADTokenExchange`,
      subject `<sub_claim_prefix>:environment:store-submit` with the prefix from
      `gh api repos/cholakhyanerik/grooveborn/actions/oidc/customization/sub` (it has numbers in it)
- [ ] then `git tag v0.2.1 d32df66` (CI has passed for that commit, which the gate asks for) and push the tag: `store.yml`
      submits it; the CHANGELOG says "Store: submitted"

---

## To Do

### GB-37 · The tests of 0.1.9 on macOS
`test` · `P2` · `XS` · XPLAT · depends on: —
GitHub had no free macOS machine on 2026-12-24: the job was given up after 15 minutes in the queue, twice. The last run that
passed there was GB-8's, and `test_a_drag_ends_when_its_release_goes_elsewhere` has a line for macOS that never ran.
- [ ] a manual run on a temporary branch (`ci.md`), or a Dependabot PR's, is green on macOS; what fails there is fixed

### GB-34 · A limit on Python loops in the audio code, without a clock
`perf` · `P2` · `S` · PERF · depends on: —
`test_block_time.py` plays the demo: a loop over the samples in the EQ, filter, compressor, distortion, utility,
sampler, audio clips or automation goes unnoticed, and so does a cheap one anywhere.
- [ ] a test counts the Python lines that `audio/` runs for a block (`sys.monitoring`), in a project with every built-in
      device, an audio clip with fades and an automation lane
- [ ] its limit leaves room for notes and voices, but not for 512 lines more: tried with such a loop in each device
- [ ] `audio.md` and `add-device` point to it

### GB-9 · Count-in before recording
`feature` · `P1` · `S` · REC · depends on: —
- [ ] a transport setting: off / 1 bar / 2 bars of metronome before recording starts at the play position
- [ ] saved in settings; strings in hy/ru/en; an engine test that the take starts on the right sample

### GB-10 · Punch-in/out: record only inside the loop region
`feature` · `P1` · `S` · REC · depends on: GB-9
- [ ] a punch toggle; audio and MIDI are kept only between loop start and end; playback continues outside
- [ ] strings in hy/ru/en; tests for audio and MIDI takes

### GB-11 · MIDI input: pitch bend for the built-in synth and sampler
`feature` · `P1` · `S` · MIDI · depends on: —
- [ ] `midi_in` passes pitch-bend messages; the synth and sampler bend by ±2 semitones (a device parameter)
- [ ] engine test with a synthetic bend

### GB-12 · MIDI input: mod wheel (CC1) and sustain (CC64)
`feature` · `P1` · `S` · MIDI · depends on: GB-11
- [ ] sustain holds notes until released; the mod wheel drives vibrato depth on the synth
- [ ] engine tests

### GB-13 · MIDI learn for knobs
`feature` · `P1` · `S` · MIDI · depends on: GB-12
- [ ] right-click a knob → MIDI learn → the next CC moves it; mappings saved in the project (format migration)
- [ ] "Forget MIDI mapping"; strings in hy/ru/en; tests

### GB-14 · Plug-in delay compensation: read latency
`feature` · `P1` · `S` · MIX · depends on: —
- [ ] VST3 and CLAP hosts report each instance's latency (samples), updated when the plug-in changes it
- [ ] tests with the ctypes mocks

### GB-15 · Plug-in delay compensation: align tracks
`feature` · `P1` · `S` · MIX · depends on: GB-14
- [ ] the engine delays shorter chains so every track reaches the master aligned; sends too
- [ ] block-time impact measured (`test_block_time.py`); engine test with a mock latency

### GB-16 · Adopt ruff: safe automatic fixes
`chore` · `P2` · `S` · QUALITY · depends on: —
ruff 0.17 reports 103 findings with its default rules; lint isn't enforced yet.
- [ ] `uv add --dev ruff`; `uv run ruff check --fix` (safe fixes only); review the diff; tests green

### GB-17 · Adopt ruff: the remaining findings by hand
`chore` · `P2` · `S` · QUALITY · depends on: GB-16
- [ ] every blind `except Exception` narrowed or justified (it must tell the user or log, `python.md`)
- [ ] unused unpacked variables and redundant casts removed; `uv run ruff check` is clean

### GB-18 · Enforce ruff in CI and the post-edit hook
`ci` · `P2` · `XS` · QUALITY · depends on: GB-17
- [ ] `uv run ruff check` in CI (Linux only); `post_edit_check.py` runs ruff on edited files; `python.md`

### GB-19 · Accessible names for icon-only buttons
`ux` · `P2` · `S` · UX · depends on: —
- [ ] transport, tool and mixer buttons get `setAccessibleName(tr(...))` and tooltips in hy/ru/en
- [ ] a UI test that no visible button is left without a name

### GB-41 · An empty audio track says how to record on it
`ux` · `P2` · `XS` · UX · depends on: —
In the Store package's test the owner added an audio track and didn't know what to do next: nothing on it tells.
- [ ] an audio track without clips shows a hint in its lane: arm with ●, then press R; it goes with the first clip
- [ ] strings in hy/ru/en; a UI test; the Store pictures rendered again if the hint is visible in them

### GB-20 · HiDPI check of custom painting
`ux` · `P2` · `XS` · UX · depends on: —
- [ ] at 150 % and 200 % scaling, cached pixmaps (waveforms, knobs) use `devicePixelRatio` and look sharp
- [ ] fixed where blurry; screenshots checked with `run-app`

### GB-21 · macOS and Linux builds on GitHub Releases
`ci` · `P2` · `S` · XPLAT · depends on: —
- [ ] a workflow on `release: published` (and manual) builds the PyInstaller app for macOS (zip of `.app`) and
      Linux (tar.gz) and attaches them; nothing on ordinary pushes (rule 11)
- [ ] README download section

### GB-30 · Warped clips play straight from their audio while editing
`perf` · `P2` · `S` · PERF · depends on: —
A tempo change renders every warped clip again on the UI thread before anything else happens: with 10 minutes of them
the window stops for about 2 s at each step of a drag, and opening such a project waits as long.
- [ ] `repitch` clips and the placeholder of a `stretch` clip are read from the source in `Engine.process()` (interpolated
      per block, nothing allocated); only finished stretches are kept in memory
- [ ] a test compares the sound with `warp.render_repitch()`; block time measured
      (`block_times()` in `test_block_time.py`); `audio.md` updated

### GB-22 · GitHub Actions: allow only pinned actions
`security` · `P3` · `XS` · SEC · depends on: —
- [ ] repo setting: allow only the actions the workflows use (by SHA) and GitHub's own; checked against
      Dependabot's runs; `ci.md` updated

### GB-39 · Git itself refuses to push secrets
`security` · `P2` · `S` · SEC · depends on: —
The guard hook reads commands; a script or an unusual way to write one gets past it, and so does an agent without hooks.
- [ ] a `pre-push` hook runs the guard's scan over the refs that git names on stdin, and refuses the push when the scan
      finds something or fails
- [ ] the session report has an `ACTION` until the clone uses it (`core.hooksPath`); pushes from VS Code still work
- [ ] tests with a local remote: another branch, a tag, a new branch, a clean push

### GB-40 · Nothing secret in what commands print
`security` · `P3` · `S` · SEC · depends on: —
A search through a folder also finds git-ignored files with secrets. The guard sees only the command, not its output.
- [ ] tokens and private details are hidden in the output of commands and file reads, before the agent sees it
      (`updatedToolOutput` in Claude Code, `overwriteResult` in Antigravity)
- [ ] `git log` with the owner's commit address still works; the time that each command takes longer is measured

### GB-42 · ASIO in the Store version
`feature` · `P2` · `S` · STORE · depends on: —
Musicians with an audio interface want ASIO's low latency. Builds leave it out, because the ASIO SDK's licence for
closed-source products has to be signed by the owner. Its current terms are in the SDK's own PDF (not read yet).
- [ ] the terms read and explained to the owner; signed by the owner, or the card dropped
- [ ] the spec and `build_msix.ps1` let the 64-bit ASIO library in; the notices, README and the listing name ASIO again,
      with Steinberg's trademark line; tried with a real ASIO driver in the package

### GB-31 · MIDI import: tempo changes become the tempo lane
`feature` · `P3` · `XS` · MIDI · depends on: —
Only the first tempo of a MIDI file is read; a song that slows down or speeds up plays wrong. Export already writes them.
- [ ] tempo events of an import into an empty project become tempo points (steps stay steps), at most as many as
      `validate.MAX_POINTS`; a round trip keeps a ramp
- [ ] test with a file that changes tempo twice

### GB-29 · Unpacked audio in the local cache folder, not AppData\Roaming
`chore` · `P2` · `XS` · SEC · depends on: —
`_temp_dir` unpacks under `AppDataLocation`, which is the roaming profile outside MSIX: gigabytes could roam.
- [ ] unpack under `QStandardPaths.CacheLocation`; `sweep_cache` sweeps it and, once, the old location
- [ ] the test fixture's and `snap.py`'s app-data stubs cover it; the privacy page still true (`test_web.py`)

### GB-28 · Open big projects without freezing the window
`ux` · `P3` · `S` · UX · depends on: —
`load_project` unpacks all audio on the UI thread: a project with gigabytes of recordings freezes the window.
- [ ] unpacking runs in a worker (like `RenderWorker`) with a progress bar and Cancel; the document is replaced
      only when it finished
- [ ] a cancelled or failed open leaves the current project and no unpacked files behind; tests

### GB-35 · Devices: an edit of another track leaves the panel alone
`perf` · `P3` · `XS` · PERF · depends on: —
The panel is built anew at every edit, also of another track and while it isn't shown. That is the biggest part of an edit
now: 8 of 17 ms with a synth selected, 12 of 19 ms with drums.
- [ ] `DevicePanel` builds its boxes only when what they show changed (devices, sample names, plug-in errors); hidden, it
      waits for `showEvent()` like the mixer
- [ ] after Undo the knobs write to the new `Device` objects; random edits compare the panel with a new one
      (`test_mixer.py` has the pattern); times before and after in the CHANGELOG

### GB-36 · Mixer: the selected track's strip scrolls into view
`ux` · `P3` · `XS` · UX · depends on: —
Nine strips fit into the window. The strip of a track that is added or selected in the arrangement is often outside.
- [ ] selecting or adding a track scrolls the mixer to its strip, also when the mixer is shown later; a click in the mixer
      itself never scrolls
- [ ] a test with 30 tracks

### GB-27 · Demo: the Pad's filter sweep, as in the Store pictures
`ux` · `P3` · `XS` · UX · depends on: —
The Store screenshots show a cutoff automation lane on the Pad; the demo a new user opens has none.
- [ ] `build_demo` adds the sweep from `snap.py`'s `PAD_SWEEP` (lane visible); `snap.py` stops adding its own
- [ ] it sounds right in the demo (listen to a render); test that the demo has the lane; Store pictures rendered again

### GB-38 · Gemini reads the rules only once
`chore` · `P3` · `XS` · QUALITY · depends on: —
Antigravity loads GEMINI.md and AGENTS.md, which hold the same text: 4,650 tokens too many in every session.
- [ ] a newer Antigravity can leave one of them out (its changelog; in CLI 1.6.4 `exclude` in `rules.json` can't): done so,
      and tried with one question; `antigravity.md` updated

### GB-48 · Separating a song takes less time
`perf` · `P3` · `S` · MIX · depends on: —
A song of 4 minutes takes about 14 on a laptop with 8 cores. Whole numbers of one byte could be multiplied about twice as fast,
but numpy has no quick way to do it, and ONNX Runtime has no wheels for Python 3.15 yet (microsoft/onnxruntime issue 33271).
- [ ] once ONNX Runtime can be installed: the separator's matrix products tried with it, time and dB against today's in
      DECISIONS.md; taken only if it is at least 1.5 times as fast and stays below -35 dB
- [ ] or closed, with the numbers

### GB-33 · The test suite runs in parallel parts
`test` · `P3` · `S` · QUALITY · depends on: —
The Stop hook runs the whole suite whenever code changed, one test after the other: 27 to 30 s on CI's Windows. The
files don't depend on each other: started side by side in seven parts, with `test_block_time.py` alone after them, they
took 22 s here instead of 36. The longest, `test_ui.py`, takes 14 of them.
- [ ] `uv run pytest` or the Stop hook uses several processes (pytest-xdist, or parts that the hook starts itself), each
      with its own temp folder and without the shared cache
- [ ] `test_ui.py` split into files that build their own window; `test_keys_go_to_the_arrangement_at_start` stays the
      first test of one
- [ ] as many tests run as before; `test_block_time.py` keeps its limit beside the others; time before and after

---

## Backlog (after 1.0; split into cards before work)

### GB-24 · Sidechain inputs for the compressor and plug-ins
`feature` · `P3` · MIX

### GB-25 · Warp markers inside an audio clip
`feature` · `P3` · REC

### GB-49 · Separate guitar and piano, too
`feature` · `P3` · MIX. The network gives four parts. Needs one with a clear licence for its weights (DECISIONS.md, 2026-12-29).

### GB-26 · Take lanes and comping
`feature` · `P3` · REC

Other ideas, not yet cards: multi-output instruments · plug-in preset browser · time-signature automation ·
MPE · multi-channel audio interfaces · a paid edition or Store add-on.
