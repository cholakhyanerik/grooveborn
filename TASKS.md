# TASKS

The board of **Grooveborn**, kept like the epics of a Jira/Trello board ([CLAUDE.md](CLAUDE.md) rule 5). An epic is one large,
finished part of the project, never a small task. One session takes one epic and completes all of it. Every session updates and
improves the epics; a finished one is deleted (its history goes to [CHANGELOG.md](CHANGELOG.md)).

**Format:** `### GB-<id> · <title>`, then `priority · area · depends on · from <older cards it took over>`, and three parts:
**Goal** (what is better for whom, and why), **To do** (everything that belongs to it), **Done when** (what can be checked).
Priority: `P1` needed for 1.0, `P2` should be in 1.0, `P3` later. The order of **To Do** is the priority order.
Too big for one session? Then it is two epics, each complete by itself. Bugs are never filed here: they are fixed in the session
that finds them.

**Next free id:** GB-66

## Milestone 1.0: Grooveborn 1.0 on the Microsoft Store

- published on the **Microsoft Store** with the listing, pictures and a privacy policy in **Armenian, Russian and English**;
- recording is complete: **count-in** and **punch-in/out** (done in 0.3.0);
- MIDI controllers work: **pitch bend, mod wheel, sustain, MIDI learn** (GB-52);
- plug-ins are time-aligned: **delay compensation** (GB-53);
- lint is clean and enforced, speed is measured in the tests, CI is green (GB-54);
- everybody can use the window: names for screen readers, sharp on every screen (GB-55); big projects stay quick (GB-56);
- macOS and Linux builds can be downloaded from GitHub Releases (GB-57).

---

## In Progress

_Nothing in progress._

---

## To Do

### GB-52 · MIDI controllers: bend, wheel, pedal and MIDI learn
P1 · MIDI · depends on: — · from GB-11, GB-12, GB-13

**Goal.** A MIDI keyboard plays like an instrument, not like a row of buttons, and its knobs move Grooveborn's.

**To do**
- [ ] `midi_in` passes pitch bend and controllers on; the synth and the sampler bend by a range of their own (a device parameter,
      ±2 semitones at first)
- [ ] Mod wheel (CC1): depth of a vibrato on the synth. Sustain (CC64): notes sound until the pedal is up
- [ ] Plug-in instruments get all three the way their format has for it (CLAP: MIDI events, VST3: `IMidiMapping`)
- [ ] A recorded take sounds as it was played: a note held by the pedal is as long as it sounded, and a note is placed at the time
      it was played, not at the start of the next audio block
- [ ] MIDI learn: right-click a knob → *MIDI Learn* → the next controller that moves drives it; *Forget MIDI Mapping*
- [ ] Mappings are saved in the project (a new key in `validate.py` and `full_project()`); old files open as before
- [ ] Strings in hy/ru/en, README, the Store's texts

**Done when**
- [ ] engine tests with made-up controller messages: pitch, vibrato and held notes are what they should be; plug-in mocks get them
- [ ] a mapping survives save and open, Undo, and a device that is gone
- [ ] the time of an audio block hasn't grown

### GB-53 · Plug-in delay compensation
P1 · mixing · depends on: — · from GB-14, GB-15

**Goal.** A limiter or a linear-phase EQ that needs time to look ahead no longer shifts its track against the others.

**To do**
- [ ] The VST3 and CLAP hosts report the latency of each instance, also when the plug-in changes it while it runs
- [ ] The engine delays the shorter ways, so that every track, send and bus reaches the master at the same time
- [ ] Playhead, metronome and recorded takes count the delay in; an export starts with the music, without the silence of the delay
- [ ] The device shows its latency; a bypassed one keeps the time

**Done when**
- [ ] engine tests with mock latencies: a click on every track, through a bus and a send, comes out on one sample, live and exported
- [ ] block time before and after in the CHANGELOG (`block_times()`); a project without such plug-ins costs nothing more

### GB-54 · Quality gates: lint, loops in the audio code, a quick test suite
P2 · quality · depends on: — · from GB-16, GB-17, GB-18, GB-33, GB-34

**Goal.** What a person or an AI would have to look for in a review is found by a machine, in seconds.

**To do**
- [ ] ruff 0.17 (103 findings with its default rules): `uv add --dev ruff`, the safe fixes, the rest by hand. Every blind
      `except Exception` is narrowed or says why (it must tell the user or log, `python.md`)
- [ ] `uv run ruff check` in CI (Linux only) and in `post_edit_check.py` for edited files
- [ ] A test counts the Python lines that `audio/` runs for a block (`sys.monitoring`), in a project with every built-in device, an
      audio clip with fades and an automation lane. `test_block_time.py` misses a cheap loop over the samples, and any loop in
      what the demo doesn't play
- [ ] `uv run pytest`, or the Stop hook, runs the suite in several processes, each with its own temp folder and without the shared
      cache; `test_block_time.py` runs alone afterwards. By hand, eight processes with two BLAS threads each took 48 s for all
      1,059 tests on a busy laptop. The longest are `test_claude_hooks.py` (it starts git hundreds of times;
      `test_guard_scans_what_a_command_would_record_or_publish` is worth a process of its own) and `test_ui.py`: split that one
      (`test_keys_go_to_the_arrangement_at_start` stays the first test of its window)

**Done when**
- [ ] `uv run ruff check` is clean, and a new finding turns CI red
- [ ] a loop over 512 samples put into any device makes the new test fail (tried in each)
- [ ] as many tests run as before; the time before and after is in the CHANGELOG; `python.md`, `audio.md`, `tests.md` and
      `add-device` say how it works now

### GB-55 · A window that everybody can use
P2 · UX · depends on: — · from GB-19, GB-20, GB-27, GB-36

**Goal.** Grooveborn works with a screen reader, looks sharp on every screen, and shows what was just added.

**To do**
- [ ] Icon-only buttons (transport, tools, mixer, devices) have an accessible name and a tooltip in hy/ru/en
- [ ] At 150 % and 200 % scaling, cached pixmaps (waveforms, knobs, icons) use `devicePixelRatio`
- [ ] The mixer scrolls to the strip of a track that is added or selected elsewhere, also when it is shown later; a click in the
      mixer itself never scrolls
- [ ] The demo has the filter sweep on the Pad that the Store pictures show; `snap.py` stops adding its own (`PAD_SWEEP`)

**Done when**
- [ ] a UI test finds no visible button without a name, in any language
- [ ] pictures at 100, 150 and 200 % are sharp; a test with 30 tracks finds the strip in view
- [ ] the demo sounds right with the sweep; the Store pictures are rendered again

### GB-56 · Big projects stay quick
P2 · speed · depends on: — · from GB-28, GB-29, GB-30, GB-35

**Goal.** An hour of recordings opens, plays and changes its tempo without the window standing still.

**To do**
- [ ] `repitch` clips, and the placeholder of a `stretch` clip, are read from their audio in `Engine.process()` (interpolated per
      block, nothing allocated); only finished stretches stay in memory. Today a tempo change renders every warped clip again on
      the UI thread: 10 minutes of them stop the window for about 2 s at each step of a drag
- [ ] `load_project` unpacks in a worker, with progress and Cancel; the document changes only when it is finished. A cancelled or
      failed open leaves the current project and no files behind
- [ ] Audio is unpacked under `QStandardPaths.CacheLocation`, not `AppDataLocation` (the roaming profile outside MSIX);
      `sweep_cache` sweeps it and, once, the old place; the stubs of the tests and `snap.py` cover it; the privacy page stays true
- [ ] A long audio take is written and measured in a worker: the window stands still for about 0.4 s after 5 minutes of recording,
      0.8 s after 10 (`Recorder._add_audio()`: `sf.write`, `SampleStore.put()`). Its clip may appear a moment later
- [ ] `DevicePanel` builds its boxes only when what they show changed, and waits for `showEvent()` while hidden: it takes 8 of the
      17 ms of an edit with a synth selected, 12 of 19 ms with drums

**Done when**
- [ ] a test compares the sound with `warp.render_repitch()`; random edits compare the panel with a new one (`test_mixer.py`)
- [ ] times before and after in the CHANGELOG: a tempo drag, opening, an edit, an audio block

### GB-57 · Downloads for macOS and Linux
P2 · platforms · depends on: — · from GB-21, GB-37

**Goal.** Musicians on a Mac or on Linux get the app without a terminal.

**To do**
- [ ] A run on macOS is green first: GitHub had no free Mac on 2026-12-24, so 0.1.9 and later were never tested there, and
      `test_a_drag_ends_when_its_release_goes_elsewhere` has a line for macOS that never ran (a temporary branch, `ci.md`)
- [ ] README's "Clean computer" tried on a bare Ubuntu and on a Mac: the window with a screen, and `uv sync --extra midi`. Their
      packages are from the documentation of Qt and python-rtmidi so far
- [ ] A workflow for `release: published` (and by hand) builds the PyInstaller app with the separation network for macOS (zip of the
      `.app`) and Linux (tar.gz), starts it once (`smoke_test.py`), and attaches it. Nothing on ordinary pushes (rule 11)
- [ ] The website and the README have a download section, with what macOS says about an app without Apple's signature

**Done when**
- [ ] a GitHub release has both files, and the built apps started on GitHub's machines

### GB-58 · The agents' setup: nothing secret gets out, nothing is read twice
P2 · security · depends on: — · from GB-22, GB-38, GB-39, GB-40

**Goal.** No secret and no private detail reaches GitHub or an AI's context, even past the guard hook, which reads only commands.

**To do**
- [ ] A `pre-push` hook of git runs the guard's scan over the refs that git names on stdin, and refuses the push when the scan finds
      something or fails. The session report has an `ACTION` until the clone uses it (`core.hooksPath`)
- [ ] Tokens and private details are hidden in the output of commands and file reads before the agent sees it (`updatedToolOutput`
      in Claude Code, `overwriteResult` in Antigravity)
- [ ] GitHub allows only the actions that the workflows use (by SHA) and its own; checked against Dependabot's runs
- [ ] Gemini reads the rules once: Antigravity loads GEMINI.md and AGENTS.md, the same text, 4,650 tokens too many. In CLI 1.6.4
      `exclude` in `rules.json` can't leave one out; see whether a newer one can

**Done when**
- [ ] tests with a local remote: another branch, a tag, a new branch, a clean push; pushes from VS Code still work
- [ ] `git log` with the owner's commit address still works; the time that each command takes longer is measured
- [ ] `ci.md`, `claude-tooling.md` and `antigravity.md` say how it works now

### GB-60 · Grooveborn 1.0
P1 · release · depends on: GB-52 to GB-58

**Goal.** The version that the milestone describes is in the Store, and everything around it says so.

**To do**
- [ ] `security-auditor`, `perf-auditor` and `code-reviewer` go over the whole project, not over a change; what they find is fixed
- [ ] A song from nothing to an export in the built package: beat, recording with count-in and punch, a plug-in, mixing, automation;
      in all three languages. What is awkward is improved
- [ ] The listing, its pictures, the README, the website and the privacy policy tell what 1.0 can do
- [ ] Version 1.0.0; "0.x" goes from CLAUDE.md, README and SECURITY.md (supported versions)

**Done when**
- [ ] every line of the milestone above is true; the Store has certified 1.0.0

---

## Waiting (something outside has to happen first)

### GB-59 · ASIO in the Store version
P2 · audio devices · waits for: the owner's signature under Steinberg's licence · from GB-42

**Goal.** Musicians with an audio interface get ASIO's low latency. Builds leave it out, because the ASIO SDK's licence for
closed-source products has to be signed by the owner.

**To do**
- [ ] The current terms (the PDF in the SDK, not read yet) read and explained to the owner; signed, or the epic is dropped
- [ ] The spec and `build_msix.ps1` let the 64-bit ASIO library in
- [ ] The notices, README and listing name ASIO again, with Steinberg's trademark line

**Done when**
- [ ] the package plays and records through a real ASIO driver

### GB-65 · Separating songs: quicker, and with guitar and piano
P3 · separation · waits for: ONNX Runtime for Python 3.15 (microsoft/onnxruntime issue 33271) or a free network · from GB-48, GB-49

**Goal.** A song of 4 minutes takes about 14 on a laptop with 8 cores and gives four parts. Less time, more parts.

**To do**
- [ ] The separator's matrix products with ONNX Runtime (whole numbers of one byte: about twice as fast, numpy has no quick way)
- [ ] A network with guitar and piano whose *weights* have a clear licence (DECISIONS.md, 2026-12-29, has those looked at)

**Done when**
- [ ] time and dB against today's are in DECISIONS.md; taken only if at least 1.5 times as fast and below -35 dB

---

## Backlog (after 1.0, in this order)

### GB-64 · Take lanes and comping
P3 · recording · depends on: — · from GB-26

**Goal.** Sing it five times over a loop, then put the best lines together.

**To do**
- [ ] Recording over a loop makes a take of each pass, on lanes under the track. Today the passes lie one after the other behind
      the loop, in one long clip
- [ ] Choose the best parts by dragging over the lanes; short crossfades between them; takes can be heard one by one
- [ ] Saved in the project (format migration); strings in hy/ru/en

**Done when**
- [ ] engine tests: a pass starts on the loop's first sample, the comp plays what was chosen; Undo; old files open

### GB-62 · Sidechain inputs
P3 · mixing · depends on: GB-53 · from GB-24

**Goal.** The kick ducks the bass, with the built-in compressor and with plug-ins.

**To do**
- [ ] The compressor listens to another track or bus; VST3 and CLAP effects get their sidechain bus
- [ ] The order of the tracks follows who listens to whom; circles are refused with a reason
- [ ] Choosing the source in the device; saved in the project (migration, validation); strings in hy/ru/en

**Done when**
- [ ] engine tests: the level falls with the other track's, on time, also exported; mocks get their input

### GB-63 · Warp markers inside an audio clip
P3 · audio · depends on: GB-56 · from GB-25

**Goal.** A take that isn't quite in time is pulled onto the beat, note by note.

**To do**
- [ ] Markers in a clip, found at its attacks or set by hand, dragged to the grid; *Quantize* does all of them
- [ ] `warp.py` stretches piece by piece between them; saved in the project and in DAWproject (migration, validation)

**Done when**
- [ ] tests: an attack comes out on its marker's sample; clips without markers sound as before

### GB-61 · MIDI files come in whole
P3 · MIDI · depends on: — · from GB-31

**Goal.** A song that slows down, speeds up or changes its bars plays as it was written.

**To do**
- [ ] Tempo events of an import into an empty project become tempo points (steps stay steps), at most `validate.MAX_POINTS`. Today
      only the first tempo is read; export already writes them all
- [ ] Time signatures can change within a song: the grid, metronome, positions, import and export (format migration)

**Done when**
- [ ] a round trip keeps a ramp and a change of bars; hostile files stay harmless (`test_validate.py`)

Other ideas, not yet epics: multi-output instruments · plug-in preset browser · MPE · multi-channel audio interfaces · a paid
edition or Store add-on.
