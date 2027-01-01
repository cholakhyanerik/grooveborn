# Changelog

All notable changes to Grooveborn are listed here, newest first.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) (0.x until the 1.0 release).

## [0.3.1] - 2027-01-01

Nothing changes in the app itself, so this version isn't sent to the Microsoft Store.

### Developer
- README has a section "Clean computer": the programs with their versions, every command in its order, and how to check the result.
  Tests compare it with what the project really needs (`CLAUDE.md` rule 20).
- What git ignores and the agents' memory have a private copy on the owner's Google Drive: `check` at the start of a session,
  `save` at its end, `restore` on a new computer (`CLAUDE.md`, the skills `start-task` and `finish-task`).
- Before the first `uv sync` the agents' hooks could start on another Python than the project's, and failed without a word: in
  Claude Code all but the guard, in Antigravity the guard, too. Now they ask for Python 3.15.
- The session report says when the guard's list of private details is missing, as on a clean computer. Until now the guard looked
  for none then, and nobody knew.
- The guard also looks for private details in the name and address of the commits that a push publishes.
- The session report no longer names a wrong command for updating a uv that winget installed.

## [0.3.0] - 2026-12-29

Store: submitted on 2026-12-29.

### Added
- **Count-in**: 1 or 2 bars of metronome before a recording starts (Transport → Count-In, or the arrow at the metronome button).
  The position display counts the beats down (GB-51).
- **Punch in/out** (`P`): only the loop region is recorded, and the take replaces what the track had there. The song plays on before
  and after it, and one Undo brings the old take back (GB-51).
- A take shows on its track while it grows, and an empty audio track says how to record on it (GB-51).
- The clip of an audio take can be pulled out by up to 2 seconds on each side: an attack that came a little early isn't lost
  (GB-51).

### Changed
- The metronome clicks every beat of the time signature: six in a bar of 6/8, seven in 7/8.
- With the loop on, playing from behind the loop region goes on from there.

### Fixed
- Takes lie where they were played. They were placed by the moment the recording was started, some milliseconds off (GB-51).
- After a click on the ruler or another tempo in the middle of a recording, the rest of the take landed in the wrong place. Now each
  part lies where it was played (GB-51).
- A recording that couldn't be written (a full disk) was lost; now you can choose another place for it. One whose track was deleted
  meanwhile gets a new track.
- The metronome's accent wandered away from the first beat in 7/8 and other odd bars, and a click could be missing right where playing
  started.
- With the loop on, playing from behind the loop played a moment there and then jumped into it.
- A note held while the loop started over was recorded with almost no length.
- New audio settings in the middle of a recording spoiled the take; now they end it first.
- "Recording added" was shown even when nothing had been recorded.
- Ending a recording while dragging a clip put both into one step of Undo.
- Some trimmed audio clips played one sample early.
- In Armenian and Russian the level meter didn't fit into the window on screens 1366 pixels wide.

### Developer
- TASKS.md is a board of epics now: each one is a large, finished part of the project that one session completes (`test_tasks.py`).
- The end of a long recording is quicker: 10 minutes of audio take 0.3 s less.
- `tests/sound_card.py`: a sound card without hardware whose input hears its output. The time of an audio block stays the same
  (1.24 ms of 10.7 in the demo, 1.26 before) (GB-51).

## [0.2.1] - 2026-12-29

Store: submitted on 2026-12-29, the first version that its tag sent there by itself.

Nothing changes in the app itself. It brings the tracks of 0.2.0 to the Microsoft Store.

### Developer
- A version goes to the Microsoft Store by itself: its tag builds the package on GitHub, checks that the built app works, and
  submits it to Partner Center with the texts and pictures of `store/`. No password is kept anywhere (GB-23).
- Only versions that "What's new" in `store/listing.md` speaks of are sent; for the others the run ends in seconds (GB-23).

## [0.2.0] - 2026-12-29

Not submitted to the Store: 0.2.1 has everything of it.

### Added
- **Separate into Tracks**: right-click an audio clip (or Edit → Separate into Tracks…) and a finished song becomes vocals and
  instrumental, or vocals, drums, bass and other. Each part gets a track of its own in the clip's place, with its trim,
  gain, fades and warp; the clip stays, muted, and one Undo takes everything back (GB-45, GB-46).
- It runs on your own computer and never goes online. A song takes about 3 to 4 times its length on a laptop, in the background,
  with progress and Cancel in the status bar; the sound and the window keep going meanwhile (GB-43, GB-44).

### Changed
- The app is about 450 MB bigger: the neural network that separates songs comes with it (GB-47).
- The privacy policy says where separated tracks are kept until the project is saved (GB-47).

### Fixed
- The buttons "Save", "Discard", "Cancel", "Yes" and "No" were English in every language.

### Security
- Run from source, the plug-in scan could run Python files that lay in the folder Grooveborn was started from. Installed
  versions were not affected.

### Dependencies
- numpy 2.6 (the time of an audio block stays the same: 1.2 ms of 10.7 in the demo).

### Developer
- `packaging/stem_model.py` makes the network's file from Meta's published weights; builds stop without it (GB-47).
- The network runs in numpy (`audio/stems/`); a test compares it with Meta's own code on a tiny network (GB-43).

## [0.1.13] - 2026-12-28

Nothing changes in the app itself.

### Added
- Grooveborn is in the [Microsoft Store](https://apps.microsoft.com/detail/9PN2BQL0TGLS), free, in Armenian, Russian and
  English. The README and the privacy pages link to it (GB-4).

### Developer
- A test of the mixer no longer crashes now and then on Linux.

## [0.1.12] - 2026-12-27

Store: submitted on 2026-12-27 and certified the same day, the first version in the Microsoft Store.

### Changed
- The Microsoft Store version comes without ASIO: Steinberg's licence for it has to be signed first (GB-42). It plays and
  records through WASAPI, and the audio settings show the ASIO option only where ASIO is there. Run from source, nothing
  changes.
- The Store pictures of the mixer show how it looks now (GB-4).

### Developer
- `listing_folder.py` (`store-release`) turns `store/listing.md` and the pictures into a folder that Partner Center imports
  for all three languages at once (GB-4).

## [0.1.11] - 2026-12-27

Nothing changes in the app itself.

### Developer
- Grooveborn has its name and identity in the Microsoft Store, and `build_msix.ps1` builds the package for it (GB-1).
- The packaged app passed its test on Windows 11: demo, recording, WAV export, saving, opening a project with a double
  click, the plug-in scan (GB-2).

### Fixed
- A Store build no longer changes the committed icons when they look the same.

## [0.1.10] - 2026-12-27

Nothing changes in the app itself.

### Security
- The guard hook checks what really goes out. A secret or private detail could get past it when one call committed and
  pushed, in a folder or pattern given to `git add`, in PowerShell blocks (`if ($?) { … }`), message files and tags, and
  in pushes of another branch. A push is now a call of its own, so the guard sees the finished commits.
- It also keeps files with secrets away from commands that would print them, such as `cat .env`.
- The session report shows only CI runs of pushes. The title of a pull request can be written by anybody, and the report
  goes to the agent.

### Developer
- Claude Code and Gemini (Google Antigravity) work with one setup, so either can go on where the other stopped:
  - `CLAUDE.md`, `GEMINI.md` and `AGENTS.md` hold the same text. A hook copies an edit of one to the other two.
  - Gemini gets the same rules, skills and subagents as Claude Code, and the same memory of the project.
  - The same hooks check Gemini's commands, its edits and the end of its turns.
- New rule 19: Python best practices, with the details in `.claude/rules/python.md`.
- The Stop hook runs the tests, too, when a single file in `.claude/` is the only change (it misread the file's name), and
  Claude Code no longer ignores a failed test whose output has "No such file" in it.
- A hook whose check fails says so. The session report can't outlast its hook any more.

## [0.1.9] - 2026-12-24

### Fixed
Speed
- A song with many tracks no longer freezes for a moment at every edit. Adding, moving, duplicating, renaming or deleting a
  track, adding an effect and Undo built the whole mixer anew, even while it wasn't shown. With 100 tracks that took
  0.8 s, or 0.9 s with the mixer on the screen; now it takes 0.02 s and 0.03 s. With 16 tracks it took 0.15 s. (GB-32)
- Big songs open faster: 0.02 s instead of 0.6 s for one with 100 tracks. The mixer is filled when you first look at it,
  once, which takes 0.26 s. (GB-32)
- Selecting a track takes 12 ms instead of 31, and the whole window got quicker: every event took a detour through the
  computer-keyboard piano, even while that was off. (GB-32)

Mixer
- An effect that you switch off in the mixer is shown as off in the devices panel, too, and the other way round. (GB-32)
- Long track names show their beginning and end in "…"; the mixer showed only their middle. The tooltip has the whole name.
  (GB-32)
- Both effects of a strip can be seen: one with a long name brought a scroll bar that covered the second. (GB-32)
- The Armenian word for pan is no longer cut off. (GB-32)
- The groove of the fader and its meter can be seen in the strip of the selected track, too. (GB-32)

Editing
- Names with "&" are shown as they are: tracks in the mixer, plug-ins and their parameters in menus, recent files. "Drums &
  Bass" lost its "&", and Alt+Space clicked it. (GB-32)
- A dialog or menu that opens while you hold the mouse button (F1, Ctrl+S) no longer blocks the song. Nothing that you did
  after it was shown, played or undone until you opened another project. Piano keys no longer go on sounding, and the loop
  no longer follows the mouse without a button. (GB-32)
- Ctrl+Z and Ctrl+Y work after you looked into the Edit menu while there was nothing to undo. They did nothing until you
  opened the menu again. (GB-32)
- Dragging the loop on the ruler can be undone, and closing the song asks to save it. (GB-32)
- Space plays right after a new song or another one opens. When a button of the mixer or the devices had been clicked
  last, it typed into the tempo box. (GB-32)
- Deleting a track, a clip or a note with a shortcut while you drag it no longer shows an error. (GB-32)
- The Edit menu and the status bar name every step of Undo and Redo in your language; "Add track" and others were always
  English. (GB-32)
- Menus of the right mouse button no longer stay in memory after they close. (GB-32)

### Developer
- `tests/test_mixer.py` makes 180 random edits and compares the mixer after each of them with a new one and with the
  project. The other mixer tests count the strips that an edit builds. (GB-32)
- `tests/conftest.py` sets up Qt without a screen for all tests. (GB-32)

## [0.1.8] - 2026-12-23

### Fixed
Export
- Exporting stems works when a track uses the EQ: it stopped with an error after the first file. (GB-8)
- An exported loop ends with the loop. The music after it went on for the length of the tail; now held notes are
  released there, and echoes and reverb ring out. (GB-8)
- Stems no longer begin with the end of the file before. A plug-in played the note that it still held at the end of the
  loop through all the files after it, and its echoes and reverb went on there, too. (GB-8)
- Stems no longer come with a silent file for every bus. As before, each track's file has its reverb and delay in it.
  (GB-8)
- A plug-in that plays by itself, without clips, gets a stem, too. (GB-8)
- After an export, the knobs of plug-ins still show their values as text ("50 %"); they showed bare numbers. (GB-8)

Mixer, plug-ins and playback
- Solo on a bus plays what the tracks send to it; everything was silent. (GB-8)
- Plug-ins that play by themselves with the song, such as groove boxes, are heard after a pause, and so is the keyboard
  in a plug-in's own window. After about four seconds of silence, Grooveborn stopped calling them. (GB-8)
- A plug-in's note always ends when the loop starts again. If the loop ended exactly with a block of audio, some
  plug-ins could miss it and let the note hang. (GB-8)
- Removing a CLAP plug-in and exporting with plug-ins no longer make calls on the wrong thread; strict plug-ins may end
  the program for that. (GB-8)
- When Grooveborn starts with a song without drums, the sound no longer stops for about a second at its first note.
  (GB-8)

### Developer
- The tests measure how long the engine takes for a block of audio, print it, and fail when the engine gets much slower.
  A block of the demo takes 1.3 ms on average and has 10.7 ms. (GB-8)

## [0.1.7] - 2026-12-23

### Developer
- The screenshot tool (`snap.py`) no longer leaves a folder behind in the system's temp folder after every run.

## [0.1.6] - 2026-12-23

### Security
- A project file is checked before anything in it is used. One wrong value in a shared file could end Grooveborn on
  the spot, freeze its window or ask for hundreds of gigabytes of memory. Such a file is now refused with a message
  in your language that names the damaged place, and the project you have open stays as it was. (GB-7)
- The same message now explains every damaged or crafted `.grooveborn` and `.dawproject` file, instead of Python's own
  error text. A file saved by a newer Grooveborn says so. (GB-7)
- Values that are only outside a control's range (volume, pan, a knob, a tempo from an odd import) are brought into it,
  so projects saved by older versions keep opening. (GB-7)
- Warped clips can't fill the memory any more: only as much is rendered as the audio file really holds, and all of them
  share at most half of the computer's memory. Clips that don't fit are silent and named in the status bar; an export
  that would miss them says so instead of writing a file with gaps. (GB-7)
- A crafted MIDI file (endless numbers or names, impossible times or signatures) can't freeze the import. (GB-7)
- A chain of effects that amplifies without end, or an audio file with invalid samples, is silent there instead of
  sending invalid sound to your speakers. (GB-7)
- A project can no longer send a plug-in parameters it doesn't have or values outside their range. (GB-7)

### Fixed
Editing
- Cutting a MIDI clip and pasting it works: the notes were lost when no other clip used them. (GB-7)
- Clips copied from several tracks go back to their own tracks; often they all landed on one. In another project they
  bring their notes and audio along, and new tracks with the same instrument where theirs are missing. (GB-7)
- Automation of a duplicated track moves the copy's own devices; it did nothing before. Clips that are linked stay linked
  inside the copy. (GB-7)
- Clicking into the length box of the piano roll or the step sequencer no longer shortens a long imported pattern. The
  tempo and signature boxes show a song's real values (5/32 showed as 5/2, 500 BPM as 300). (GB-7)
- Names of tracks and patterns have at most 256 characters; longer ones are cut when a project opens. (GB-7)
- A very long name no longer makes the window as wide as itself, and the Armenian "Գործարանային ձայն" on the drum pads is
  no longer cut off. (GB-7)
- The top keys of the computer-keyboard piano stop at the highest MIDI note. Notes above it in older projects keep their
  drum pad, or play an octave lower. (GB-7)

Opening and saving
- A recording is finished and kept before another project opens or Grooveborn closes; it was lost. (GB-7)
- Opening the same file again brings its plug-ins back to their saved state. (GB-7)
- Opening a file while holding a clip with the mouse no longer cuts the engine off from later edits. (GB-7)
- An import that would make a project too big to open again is taken back. A project that has grown too big is saved
  beside the last file that opens, never over it. (GB-7)
- Audio of projects you have closed no longer stays in memory, and no longer makes a good file unreadable in the next
  one. (GB-7)
- Saving and DAWproject export work with names that contain control characters or half an emoji, as some file names and
  MIDI files do. (GB-7)

Sound, import and export
- Fades and start offsets of audio clips from Bitwig (DAWproject) are right: beats were read as seconds. (GB-7)
- A MIDI file with an impossible time signature opens in 4/4. (GB-7)
- Exporting MIDI no longer hangs when a clip starts before the song, or when a tempo point is very far away. (GB-7)
- An audio clip that starts before its audio is silent until then; it played the end of the file. (GB-7)
- A clip's waveform ends as quietly as its audio: the last column showed the loudest place in the rest of the
  file. (GB-7)
- A plug-in that reports an invalid number for a parameter can't end Grooveborn any more. (GB-7)

Speed
- The step sequencer stays smooth with long patterns: a repaint of an imported 120-bar drum track took 551 ms and now
  takes 3 ms. (GB-7)
- Big songs scroll and zoom faster: the slowest repaint with 20,000 clips went from 445 to 50 ms. Long tempo and
  automation lanes draw only what is on screen. (GB-7)
- Editing a song with more than 48 warped clips no longer renders all of them again: 60 clips took 289 ms an edit and now
  take 3 ms. (GB-7)
- Songs with many notes: the piano roll takes 10 ms for a repaint with 20,000 notes (76 before) and follows the mouse at
  once. The undo history of a song with 100,000 notes takes 17 MB; it took that for every single step. (GB-7)
- Selecting one of 100 tracks takes 2 ms instead of 77. (GB-7)
- Closing Grooveborn while long clips are being stretched ends it at once. Stretching needs no second copy of a clip in
  memory. (GB-7)

### Developer
- `core/validate.py` says in one place what a project file may contain. `tests/test_validate.py` puts 21 hostile values in
  every place of a project that has one of everything (about 6,300 files), and what opens must play, save and open
  again. (GB-7)

## [0.1.5] - 2026-12-20

### Security
- A project or DAWproject file can no longer fill your disk while it opens. Before it unpacks anything,
  Grooveborn checks how much the file would unpack to. It refuses more than 64 GB in all, anything packed so
  tightly that only a "zip bomb" would be, and anything that would leave less free space on the drive than
  the audio itself takes (up to 1 GB). A refused file gets a message that says why, in your language, and
  nothing is unpacked. (GB-6)
- A project's song data (`project.json` / `project.xml`) over 1 GB, or packed like a zip bomb, is refused
  before it is read into memory. (GB-6)
- Audio inside a project is unpacked under names Grooveborn chooses, never the names written in the file, and
  is removed again if opening fails for any reason. (GB-6)
- A file can no longer fake how tightly it is packed to slip past these checks, and only the two kinds of
  packing that music apps really use are accepted. A DAWproject's `project.xml` that would multiply itself in
  memory (a DTD with entities, or millions of elements) is refused. (GB-6)
- Audio files in a project can no longer take gigabytes of memory: a few KB of silent FLAC used to decode to
  hundreds of MB, and a file with an odd sample rate made the resampler build a gigantic filter. A file may take
  up to 1000 times its size in memory (all files together 256 MB more), sample rates from 1 kHz to 768 kHz are
  read, and a file beyond that stays silent. After opening, Grooveborn names the audio files it couldn't read
  (before, only missing ones). (GB-6)
- Padding a file with data that costs nothing to download no longer helps it past the checks: compressed audio
  may unpack to 8 GB at most, and the song data's memory is bounded by its structure. (GB-6)

### Fixed
- Importing a DAWproject no longer reads each audio file whole into memory, no longer writes a copy of an
  audio file for every clip that plays it, and no longer saves that audio once per clip afterwards. (GB-6)
- Choosing a project in File → Open that can't be opened no longer moves the playhead to the start or
  changes the selection in the project you have open. (GB-6)
- If restoring the auto-saved project after a crash fails (for example on a full disk), the work is no longer
  lost: the file is kept under a dated name and Grooveborn says where, to open it later. Before, the next
  autosave or closing the app replaced it. (GB-6)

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

[0.3.1]: https://github.com/cholakhyanerik/grooveborn/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/cholakhyanerik/grooveborn/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/cholakhyanerik/grooveborn/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.13...v0.2.0
[0.1.13]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.12...v0.1.13
[0.1.12]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.11...v0.1.12
[0.1.11]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.10...v0.1.11
[0.1.10]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.9...v0.1.10
[0.1.9]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.8...v0.1.9
[0.1.8]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.7...v0.1.8
[0.1.7]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.6...v0.1.7
[0.1.6]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/cholakhyanerik/grooveborn/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/cholakhyanerik/grooveborn/releases/tag/v0.1.0
