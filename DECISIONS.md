# Decisions

Decisions taken without asking ([CLAUDE.md](CLAUDE.md) rule 12), newest first.
Each entry: the decision, then why. Revisit an entry by adding a new one; don't rewrite history.

## 2027-01-01 (a clean computer)

- **The owner's rule about clean computers is rule 20,** with its details in `docs.md`. *Why:* the numbers of the other rules stay, and
  the section on the private copy is only one part of it.
- **README names minimum versions, and an exact one only for Python.** *Why:* only `.python-version` asks for one exact version, and a
  list of what happens to be installed would be out of date every week.
- **Tests compare the section's versions of Python and Node, and the order of its steps, with the project.** *Why:* a forgotten
  update would otherwise show only on the next clean computer.
- **The hooks ask for `--python 3.15`, and keep `--no-config`.** *Why:* `--no-config` keeps uv's settings from changing how the guard
  starts, but it hides `.python-version`, too. On a computer without `.venv` uv took the 3.14 of another project.
- **The owner copies the guard's list of private details by hand, and README doesn't say from where.** *Why:* the guard lets no agent
  touch that file, and the repo is public; the owner's own file has the command. The session report says when the list is missing.
- **Rule 20 names the owner's file on Google Drive, although the repo is public.** *Why:* the owner asked for it, and a path is no
  secret: nobody else can open it.
- **The guard never lets uv download Python, the session report may.** *Why:* a download can outlast the guard's 30 seconds, and a late
  guard lets the command through. Without Python 3.15 it blocks instead.
- **The Linux packages for the window and the MIDI driver come from the documentation of Qt and python-rtmidi.** *Why:* Docker didn't
  start here; CI covers the rest. The trial belongs to GB-57.
- **Version 0.3.1 (patch), and it doesn't go to the Store.** *Why:* the app is the same.

## 2026-12-29 (epics; recording, GB-51)

- **TASKS.md holds epics, by the owner's wish.** The 34 small cards became 15 epics with new ids; each names the cards it took over
  (`from`), because the CHANGELOG and this file speak of them. *Why new ids:* an old id with a new meaning would make old entries wrong.
- **"Waiting" is a section of its own** (ASIO, faster separation). *Why:* an epic that waits for a signature or somebody else's
  release can't be completed in a session, and would block the top of To Do.
- **GB-60, the release of 1.0, is new.** *Why:* the milestone's last step had no place on the board.
- **The recording epic came first,** before the macOS test run that stood on top. *Why:* it is the first thing 1.0 needs, and the test
  run belongs to the epic about macOS downloads.
- **The count-in is off by default.** *Why:* pressing R has always started at once (rule 4).
- **During the count the song is silent,** also from the middle of it. *Why:* it works the same at bar 1, where nothing comes before.
- **Punch uses the loop region, and the region doesn't loop meanwhile.** *Why:* one region to drag; and to play into a place and out
  of it, the song has to go on.
- **A punched take replaces, a normal one lies over what is there.** *Why:* punching in repairs a bad place, and two takes at once are
  what nobody wants there. Normal takes have always been added, and adding drums over drums needs that.
- **Muted clips stay when a punched take replaces a region.** *Why:* they are silent and kept on purpose, often as an older take.
- **Punch isn't saved,** neither in the project nor in the settings. *Why:* forgotten, it would cut the takes of the next session.
- **A note up to 0.12 s before the start belongs to the take; an earlier one doesn't.** *Why:* fingers are quicker than the bar, and a
  drum hit is often over before it. A 16th note at 125 BPM is as long.
- **A jump of the playhead doesn't end a recording: the take goes on as a new piece.** With punch, a region that is played again
  replaces the first try. *Why:* going back to try again without a hand on the mouse is what musicians do, and nothing played is lost.
- **Punch can't be switched during a take.** *Why:* a take that suddenly keeps only the region would throw away the rest.
- **A take whose tracks were all deleted gets a new track,** although Redo is gone then. *Why:* a deleted track can be made again, a
  performance can't.
- **Playing from behind the loop goes on.** It used to play one block and jump into the loop. *Why:* the code shows that it was meant
  to go on, other studios do, and after a punch-out it has to.
- **The metronome follows the signature's lower number.** *Why:* quarter notes don't fit into a bar of 7/8, and in 6/8 they beat against
  the music.
- **The level meter in the transport bar is 68 pixels wide, not 120.** *Why:* the bar has to fit on 1366 pixels in Russian, too.
- **Version 0.3.0 (minor), and it goes to the Store.** *Why:* new features for everybody who records.

## 2026-12-29 (the Store by itself)

- **A tag sends the version, not a GitHub release.** *Why:* every version gets a tag already, once CI is green; this
  repository makes no releases. Tags `v*` can only be made by the owner's account (ruleset `release-tags`).
- **"What's new in X.Y.Z" decides whether a version goes to the Store.** *Why:* many versions change only documents or tools.
  An update of 470 MB that changes nothing would annoy users, and its build costs four minutes of GitHub's Windows.
- **The sign-in is GitHub's own (OIDC), as in the owner's other project,** and through the same Entra app, which got a second
  credential: this repository, environment `store-submit`. *Why:* there is no password that could leak or run out. A second
  app would be no safer: Partner Center's roles hold for the whole account.
- **The build runs no tests of its own, but stops unless `ci.yml` has passed for the same commit.** *Why:* the same tests
  twice cost minutes (rule 11). It does start the built app: only there a missing file shows.
- **The package goes up in blocks of 4 MB.** *Why:* at 470 MB one piece is more than older versions of Azure's storage take,
  and a lost connection would start it over.
- **The app gets no updater of its own.** *Why:* the Store updates it by itself, and the app makes no network calls.

## 2026-12-29 (separating a song into tracks)

- **The network is Stem Fission v1-Small (Meta, December 2026).** *Why:* it is the only good one whose authors say in plain
  words that the code *and the weights* are under the MIT licence; its encoder comes from PupuM2D, MIT too. It learned from
  17,000 songs of Meta's own, not from MUSDB18 or MoisesDB, which allow no commercial use. It gives vocals, drums, bass
  and other; guitar and piano it can't. Looked at on 2026-12-29:

  | Network | Licence of the weights | Decision |
  |---|---|---|
  | Stem Fission v1-Small | MIT, in the README and on the weights' page | taken |
  | Stem Fission v1-Large | MIT | 4.1 GB, and 40 times slower than Small by Meta's own figures |
  | Demucs v3, v4, 6 stems (guitar, piano) | "not covered by the MIT license", "only for scientific purposes" (its author, issue 327) | not allowed |
  | Open-Unmix UMX-L | CC BY-NC-SA 4.0 | not allowed |
  | Open-Unmix UMX-HQ | MIT, but it learned from MUSDB18, which allows no commercial use | in doubt, and older sound |
  | Spleeter (has piano) | MIT in its paper of 2020, only "the code" in the README; questions about it are unanswered since 2024 | in doubt, and older sound |
  | RoFormer models of the community | contradictory or none, training data unknown | in doubt |

- **It runs in numpy, without a new dependency.** *Why:* ONNX Runtime has no wheels for Python 3.15 (its issue 33271), OpenVINO
  wants a numpy below 2.6, and PyTorch adds hundreds of megabytes, on Linux with CUDA. The network is almost only matrix
  multiplication, which numpy does as fast: 25 s for a chunk of 8 s, PyTorch 34 s (both float32, Ryzen 7 260, 8 cores). The
  result is the same to -104 dB. It works on every system that Grooveborn runs on.
- **Size: 455 MB in every build, one byte per number.** *Why:* the published 1.8 GB would be a lot for the Store. In the big
  matrices this changes the sound by -38 to -53 dB; done to the small tables, too, it could be heard (-3 to -10 dB).
- **Speed: about 3.5 times the length of the music,** measured over 100 s of full load on that laptop: 14 minutes for a song of
  4 minutes. An older processor with four cores will need two to three times as long (not measured). *Why it is accepted:*
  it runs in the background with a low priority and 1.4 GB of memory, the question says how long it takes before it starts, and a trimmed clip can
  be separated alone.
- **Quality:** a mix of speech, a trumpet and a drum-and-bass loop came apart with 15.4 dB (voice), 16.7 dB (drums and bass)
  and 18.8 dB (other) SDR. Chunks overlap by 0.8 s, not by 4 s as in Meta's code: that takes twice as long.
- **The last part is what the others leave of the song,** so all parts together are exactly the song.
- **By default the whole file is separated, not only what the clip plays.** *Why:* the new clips then have the same trim as the
  original, and their edges can be pulled out like its. The faster way is a checkbox.
- **The new tracks take over volume, pan, sends and their automation from the clip's track, but not its effects.** *Why:* so
  the parts together are as loud and in the same place as the clip was. A compressor or a distortion on each part would sound
  different from one on their mix.
- **Closing the project asks before it ends a separation.** *Why:* it may be ten minutes of work.
- **Version 0.2.0 (minor).** *Why:* a new feature. The numpy update goes out with it.

## 2026-12-28 (the Store page)

- **Each privacy page links the Store in its own language, not one address for all as planned.** *Why:* tried with the
  settings that browsers send: Russian gets the Russian page, Armenian the English one. Only a link with both the
  language and a country opens in Armenian; `gl=AM`, because it is the country of the language, and the app is free everywhere.
- **The privacy policy keeps its date.** *Why:* only the footer got a link; what the policy says is the same.
- **Version 0.1.13 (patch), no Store update.** *Why:* the app is the same.

## 2026-12-27 (the Store package)

- **The first Store version has no ASIO.** *Why:* the package contained sounddevice's ASIO library, and nothing shows that
  Steinberg's licence for it was signed. WASAPI does the same work with a little more latency, and a missing feature is
  easier to add later than a licence problem to undo. The setting is hidden, not deleted: GB-42 brings it back.
- **The listing is imported from a folder made by a script.** *Why:* three languages with four pictures and 25 texts each
  can't be pasted by hand without a mistake, and `store/listing.md` stays the one source.
- **The package was tested on the development PC, not on a clean Windows.** *Why:* there is no second computer. What differs
  there was checked on its own: a new app-data folder goes into the package's private storage, and the app wrote nothing
  into its install folder.
- **The icon script compares pictures, not bytes.** *Why:* another Qt version packs the same picture into other bytes, and
  every Store build left nine changed files behind.

## 2026-12-27 (one setup for Claude and Gemini)

- **One real file for everything, in `.claude/`; `.agents/` only points there.** *Why:* the owner wants what one of them
  changes to be there for the other, and two copies could differ. Antigravity can load rules and skills from any folder of
  the repo, Claude Code can't. So there is no `.agents/rules/` folder, although the request named one.
- **CLAUDE.md, GEMINI.md and AGENTS.md hold the same text, and a hook copies the edited one.** *Why:* the request wants all
  points in each of them, without differences, and no imports.
- **Gemini reads that text twice, 4,650 tokens more in every session.** *Why:* Antigravity loads GEMINI.md and AGENTS.md and
  has no way to leave one out (tried). GB-38 looks again when it changes.
- **Gemini gets the rules files by a description, not by file patterns.** *Why:* tried with the real program: a rule with
  `trigger: glob` never arrived, with five patterns, after reading, editing and naming a file. The description is made
  from `paths:`.
- **The shared memory is the folder that Claude Code has anyway.** *Why:* nothing to set up, and it stays private, outside
  the public repo. A folder in the repo would need other settings for Claude Code on every computer. Antigravity may ask
  the owner before Gemini opens files there; no hook answers for the owner.
- **Two different edits of the instruction files are reported, not merged.** *Why:* a wrong guess would delete rules.
- **For Gemini the guard reads the list of forbidden files from `.claude/settings.json`.** *Why:* one list. A repo can't set
  permissions in Antigravity.
- **A guard that fails asks the owner in Antigravity, every time.** *Why:* there an error means "go on", unlike a refusal.
- **An agent without the hooks doesn't commit or push.** *Why:* nothing looks for secrets then, and the repo is public. It
  notices by the missing session report.
- **A push is a call of its own; together with a commit it is blocked.** *Why:* the guard looks at a call before it runs,
  when that commit doesn't exist yet. In the review, several such lines got a private text out, each past another check.
- **The holes that the reviews found in the guard were fixed now, although most of them were there before** (rule 6). A
  check by git itself and one of the commands' output became cards (GB-39, GB-40). *Why:* they are new parts, and git's
  setting would also change the owner's own pushes.
- **The new guard was compared with the old one on the 3,121 shell commands of this project's sessions,** without the scan
  of files and commits. *Why:* a guard that blocks normal work gets switched off. The only other verdicts: 24 calls that
  commit and push at once.
- **Tried with the real Gemini, in copies of the repo. What the reviews changed afterwards is covered by tests only.**
  *Why:* the documentation says that `glob` works, so it needed a try; but the real program costs quota.
- **Version 0.1.10 (patch), no Store update.** *Why:* the app is the same.

## 2026-12-24 (GB-32)

- **GB-1 skipped again (no browser tool); GB-32 taken.** *Why:* rule 12; GB-2 and GB-4 still wait on GB-1.
- **A strip is updated in place, even when its name, effects or buses change.** *Why:* the card asked to build the changed
  ones anew. But a new bus changes every strip: 1 s with 100 tracks. One more knob in each takes 0.06 s.
- **A mixer that isn't shown waits.** *Why:* nobody sees it, and a song with 100 tracks opens in 0.02 s instead of 0.6 s. The
  first look at the mixer takes 0.26 s instead of 0.1 s, once: both together are less than half of what it was.
- **The bugs met on the way, and those that the review found, were fixed in this version** (rule 6): they are in the
  CHANGELOG.
- **A drag whose release got lost is finished, not taken back, and the main window does it for all views.** *Why:* what is on
  the screen stays, and Undo takes it back. Each view could forget.
- **Drags also end when the window loses the focus, even with the button still held.** *Why:* a dialog of the system never
  tells Qt about the release. The mouse then drags nothing until it is pressed again; before, the song was blocked.
- **The Edit menu greys Undo and Redo only while it is open.** *Why:* a grey entry has no shortcut. Updating it with every
  edit would do as well, but Ctrl+Z says "Nothing to undo" now, and a dead key says nothing.
- **Undo steps are named by keys in `core/`, and the window translates them.** *Why:* the core has no translations, and one
  test now finds every label without them.
- **Strips are 4 pixels wider, faders 4 narrower (they had 6 empty ones).** *Why:* "Պանորամա" needs 59 pixels and had 56. A
  shorter word would differ from the one in the menus.
- **Names of tracks and effects end in "…"; the tooltip has all of it.** *Why:* the rule for names everywhere else. The
  effects had a horizontal scroll bar, which covered the second of two.
- **The mixer's tests have a file of their own, and Qt's test setup moved to `conftest.py`.** *Why:* they need no window, and
  `test_ui.py` is the longest part of the suite already.
- **A selected strip still gets its colour from a style sheet.** *Why:* painting it by hand would save 3 ms at each selection
  of a track. The devices panel takes more, and has a card (GB-35).
- **Store pictures not rendered again.** *Why:* GB-4 does that right before the submission.
- **The tag comes after the green CI run, not before it** (`finish-task`). *Why:* Ubuntu's wider font broke one of the new
  tests. A tag can't be moved, so 0.1.9 would have stayed on a red commit.
- **One manual run on all three systems, on a temporary branch.** *Why:* the new tests depend on fonts, focus and menus, and a
  push doesn't run macOS (rule 11).
- **0.1.9 is tagged without a macOS run.** *Why:* GitHub had no free macOS machine, twice for 15 minutes, and no macOS build
  is published yet (GB-21). Windows and Ubuntu were green. GB-37 makes up for it.
- **Version 0.1.9 (patch).** *Why:* speed and fixes, no new feature.

## 2026-12-23 (GB-8)

- **GB-1 skipped again (no browser tool); GB-8 taken.** *Why:* rule 12; GB-2 and GB-4 still wait on GB-1.
- **The block time has a limit of 7 "yardsticks", a fixed piece of numpy/scipy work timed between the blocks.** *Why:*
  the card asked for a generous share of the block budget. But a filter written as a Python loop takes 33 % of it on
  this computer, 39 % on CI's macOS and 41 % on its Ubuntu, while a healthy engine takes 23 % on CI's Windows and twice
  its usual time on a busy computer: no share tells them apart. The yardstick slows down with the computer: a block
  takes 4.7 to 5.4 of them on all four systems, quiet or busy, and 7.6 or more with a slow loop in a single effect. A
  cheap loop still passes (GB-34).
- **The budget stays as the second limit, all of it instead of half.** *Why:* the yardsticks notice a slower engine long
  before half of the budget does, and a busy CI runner could reach that half without any change.
- **The fastest of three passes counts for each block, and only the mean has a limit.** *Why:* other programs can only
  make a block slower; the worst block of a single pass was anywhere between 2.7 and 12.5 ms.
- **The numbers are printed on every run, not only when it fails.** *Why:* CI's logs then keep a record for free.
- **One manual CI run on a temporary branch, before the push.** *Why:* the limit must hold on macOS too, which an
  ordinary push doesn't run (rule 11); a wrong guess would have shown up as a red Dependabot PR.
- **The bugs that the reviews found in the engine, the export and the plug-in hosts were fixed in this version** (rule
  6): they are in the CHANGELOG.
- **Plug-ins are reset between renders with their format's own call, besides hearing that their notes are over.** *Why:*
  the note-offs alone leave the release and the reverb of one stem in the next. VST3's `setActive` would clear more, but
  it belongs to the UI thread, and an export renders in a worker.
- **The music of an export ends at its last beat; effects and automation go on in the tail.** *Why:* after an exported
  loop the song played on. Stopping the whole transport would lose a fade that lies after the last clip and let a volume
  shaper jump to its resting level there; both worked before (rule 4).
- **Solo on a bus: the tracks that feed it are heard only through it.** *Why:* other DAWs do the same; here the solo
  muted those tracks, and the bus with them.
- **Buses get no stem of their own.** *Why:* those files were always silent, and every track's stem has its reverb and
  delay in it. A file for the bus would bring them a second time.
- **A plug-in instrument is called as long as the song plays or its window is open, even if it is silent.** *Why:*
  nothing tells the host that a groove box is about to start, or that a key in the plug-in's window was clicked. It
  costs 5 µs a block for each silent plug-in, besides its own work, and the effects of its track still rest.
- **scipy.signal is loaded when the sound card opens, not when the program starts.** *Why:* it takes about a second
  here. A song with drums loads it before the window shows; without them, the window is on the screen by then.
- **Version 0.1.8 (patch).** *Why:* fixes and tests, no new feature.

## 2026-12-23 (GB-7)

- **GB-1 skipped again (no browser tool); GB-7 taken.** *Why:* rule 12; GB-2 and GB-4 still wait on GB-1.
- **Refuse or repair:** wrong types, unknown kinds, NaN and positions beyond any song are refused. Numbers that only left
  their control's range are brought into it. *Why:* versions up to 0.1.5 saved such numbers from imported MIDI and
  DAWproject files. Refusing them would lock the user's work in its file (rule 4), and no knob can show them anyway.
- **One check before the model is built (`core/validate.py`), not checks inside `Project.from_dict()`.** *Why:* undo
  and every export copy use `from_dict()`; they would pay for checks on our own data. One module also reads as the
  file format's specification.
- **The DAWproject importer's result goes through the same check.** *Why:* the same values reach the same engine.
- **The message names the place (`tracks[3].clips[0].start`), not the reason.** *Why:* the place needs no translation and is
  what a bug report needs. The card asked for no English detail, and the reason could quote the file.
- **A newer format version is refused with its own message.** *Why:* installed copies can't be taught later what
  version 2 means; "not valid" would be untrue, and opening it could lose what only the newer version knows.
- **Limits:** 1,000,000 beats, 1,000 tracks, 10,000 sends (tracks × buses), 1,000 devices with 200 delays, 100,000 clips,
  200,000 automation and tempo points, 5 million played notes, 10,000 samples, names of 256 characters. *Why:* measured: a
  project at each limit still opens, slowly. They are 10 to 100 times what the window can work with. Sends and delays
  count apart because of their cost: a knob for every pair of track and bus, 9 MB of sound for every delay.
- **An import that would pass a limit is taken back. A project that passes one is saved to a new file beside the old
  one, and stays unsaved.** *Why:* the review imported a 999-track MIDI file; it saved fine and never opened again. A
  limit only at opening locks the user's work in, and writing over the last file that opens would lose both.
- **Notes above 127 are folded (8 on drums, 12 elsewhere), not cut.** *Why:* every version recorded up to 136 from the
  computer keyboard's top octave; cut to 127, seven different drum pads became one hi-hat. The keyboard ends at 127 now.
- **Warped audio: 20 times each file's own length, 93 minutes shared beyond that, and never more than half of the
  computer's memory.** *Why:* stretched stems need 1–4 times their length; loops repeated under tempo automation need
  more, which the shared part covers. A fixed total alone would have silenced a 40-stem remix that works today, and half
  of the memory alone let a 2-second file take 14 GB and 30 seconds here.
- **Clips without room are silent and named, an export with them fails.** *Why:* the window must stay usable, but a
  written file with gaps is worse than none.
- **Impossible MIDI signatures are ignored (4/4), not guessed.** *Why:* (6, 8) surely means 6/8, but the same mistake with
  a quarter gives (4, 4), which is a valid 4/16. A half-right guess is harder to notice than 4/4.
- **Pasted clips go to their own tracks; only the clips of a single track follow the selected one. Another project gets
  new tracks for them, and its own copy of the pattern.** *Why:* the clipboard's order was random, so two tracks'
  clips landed on one in half of the tries. Two versions of a song share all ids, so an id says nothing about content.
- **The undo history shares what an edit didn't change, and also ends at 3 million notes.** *Why:* the audit found 192 MB a
  step with a million notes; a real song with 100,000 notes needed 5 GB for 300 steps. Now it is 17 MB.
- **A track whose level runs away (past 300 dB) is silent, and its effects start afresh with the next change.** *Why:* a chain
  of 300 gains gives NaN, which the sound card, the meters and the master's limiter kept until a restart.
- **Python's reason for an unreadable MIDI file is no longer shown.** *Why:* "index out of range" helps nobody, and rule
  14 wants every text in three languages.
- **The interpreter's thread switch interval stays as it is.** *Why:* a simulation in the speed review suggested late
  audio blocks during long repaints; on the real sound device none of 2,246 blocks was late (worst 6 of 10.7 ms).
- **The bugs found on the way were fixed in the same version** (rule 6): they are in the CHANGELOG.
- **The export test renders 8 beats of the demo instead of 32.** *Why:* it took 12–18 s, most of the suite; the exact
  length is checked now, which says more than "longer than 10 s".
- **Version 0.1.6 (patch).** *Why:* security and fixes, no new feature.

## 2026-12-20 (GB-6)

- **GB-1 skipped again (no browser tool); GB-6 taken.** *Why:* rule 12; GB-2 and GB-4 still wait on GB-1.
- **The DAWproject importer got the same guard in this card.** *Why:* it had the same hole, and worse (whole
  members read into memory, one copy per clip); rule 6 says a bug found is fixed now.
- **Limits:** 64 GB in all, 1 GB of song data, and above 64 MB no more than 200:1 compression, per member and
  over all. Free space on the cache's drive: the audio's size plus as much again, up to 1 GB. No per-file
  cap. *Why:* the review showed that a 4 GB per-file cap and a 64 MB song-data cap were below what a save can
  produce (RF64 WAV and long FLAC files, plug-in states in project.json). It also showed that a fixed 1 GB
  reserve refused every project, even crash recovery, on a nearly full disk. The ratio check is what stops a
  small file from making Grooveborn write gigabytes (stored audio is 1:1, deflated PCM about 1–2, a zip
  bomb's zeros about 1000). Only a deflated, almost silent audio file over 64 MB could be refused wrongly.
- **The ratio is checked over the whole set too, not only per member.** *Why:* many members just under the
  floor would otherwise make a bomb together.
- **Unpacked files get names of ours:** `<index>` for a project or `<new id>` for a DAWproject, plus the
  member's suffix only if it is an audio one. Any member a sample names is unpacked. *Why:* an archive's name
  could be `CON.wav`, `..` or another sample's name. Versions up to 0.1.1 saved any file the user imported
  (`.caf`, `.w64`…), so refusing non-audio suffixes would lose their audio. soundfile reads those by content.
- **Each refusal reason has its own message** (too big in all, song data too big, packed like a zip bomb, not
  enough space on the named drive). *Why:* one message ("far more than any real project") was untrue for most
  reasons, and "its drive" pointed at the file's drive instead of the cache's.
- **After the security audit: ratios against the archive's real size, stored and deflated members only, a
  pass over project.xml (no DTD, at most 2 million elements), at most 10,000 audio files, and a decode limit in
  `SampleStore`.** *Why:* the audit showed that a faked packed size switched the ratio check off (1.3 KB wrote
  180 MB), that a small project.xml with entities took gigabytes, and that silent FLAC decoded 5000:1. The real
  file size can't be faked, and the other limits are far above real projects. The per-member ratio check went:
  the total against the real size covers it and no longer refuses a nearly silent deflated stem.
- **After the re-audit: sample rates 1 kHz–768 kHz, a decode ratio of 1000 with one 256 MB allowance per store
  (instead of a 16 MB floor per file), at most 8 GB of deflated members, at most 20 M values in project.json,
  project.xml at most 256 MB, and song data at the general 200:1 ratio.** *Why:* the re-audit showed that the
  per-file floor added up over 10,000 tiny files, that a 52-byte WAV at 1,000,003 Hz built a gigabyte filter,
  that padding a file (free to download when zipped) bought back ratio, that a 200:1 decode limit silenced
  low-bitrate voice memos, and that a 20:1 song-data ratio refused Grooveborn's own files with duplicated
  patterns (35:1). Limits by structure and on compressed content can't be padded around.
- **Odd sample rates are resampled at the nearest small ratio (up/down at most about 4096).** *Why:* exact for
  every standard pair; for 47,999 Hz the pitch error is 0.002 %, far below hearing.
- **`unrecovered-*.grooveborn` files are never removed automatically.** *Why:* they hold the user's work;
  they only appear after a failed recovery, and the message says where they are.
- **Refusals that only a crafted file meets (a DTD, too many elements or files, an unknown packing) show the
  generic "could not open" message with an English detail.** *Why:* GB-7 adds the translated "not a valid
  Grooveborn project" message for invalid content; until then these are rare enough.
- **The unpack cache stays in the app's AppData folder for now (a card, not this change).** *Why:* the Store
  build's MSIX keeps that folder inside its package, so nothing roams there; moving it to the local cache
  folder means handling the old folder's leftovers and three test stubs, which is its own small task.
- **A free-space check can race with a recording or another window.** Accepted: the unpack then fails with
  "disk full", the files it wrote are removed, and the error is shown.
- **Sizes in messages use "." as the decimal point in every language.** *Why:* the app formats all its numbers
  that way; a locale-aware format would be a separate change across the app.
- **Version 0.1.5 (patch).** *Why:* a security fix, no new feature.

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
