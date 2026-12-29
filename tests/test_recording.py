"""Recording: the count-in, the punch region, and that a take lies on the sample where it was played."""

import math
import sys
import threading

import numpy as np
import pytest
from sound_card import BLOCK, SoundCard

from grooveborn.audio.engine import Engine
from grooveborn.audio.recording import EARLY, HANDLE, Piece, RecordingResult, Sound, Take, count_in, outside
from grooveborn.audio.samples import SampleStore
from grooveborn.core.document import Document
from grooveborn.core.model import AUDIO, INSTRUMENT, Note, Project

SR = 48000


@pytest.fixture
def song(monkeypatch):
    """(document, engine, sound card) of an empty song at 140 BPM, where beats don't fall on whole samples."""
    doc, store = Document(Project(bpm=140.0)), SampleStore(SR)
    eng = Engine(store, SR, BLOCK)
    doc.subscribe(lambda _scopes: eng.rebuild(doc.project))
    eng.rebuild(doc.project)
    yield doc, eng, SoundCard(eng, monkeypatch)
    eng.shutdown()


def _only(result: RecordingResult) -> Piece:
    assert len(result.pieces) == 1
    return result.pieces[0]


def _sound(piece: Piece) -> Sound:
    assert len(piece.sounds) == 1
    return piece.sounds[0]


def _assert_clicks(eng: Engine, result: RecordingResult, sound: Sound, beats) -> None:
    """The metronome went out, through the air and back in: in the take each click is on its own beat."""
    for beat in beats:
        at = sound.frame + eng.beat_to_sample(beat) - sound.start
        assert sound.frame <= at < sound.frame + sound.length, f"beat {beat} isn't in the take"
        click = (eng._click_hi if beat % 4 == 0 else eng._click_lo)[:, 0] * eng.metronome_gain
        np.testing.assert_allclose(result.audio[at:at + len(click), 0], click, atol=1e-6, err_msg=f"beat {beat}")


def _silent_synth(doc: Document) -> str:
    """The id of an instrument track that can be played without a sound between the clicks."""
    track = doc.add_track(INSTRUMENT, "synth")
    with doc.edit("undo.edit_clips", "params"):
        track.mute = True
    return track.id


def _loop(doc: Document, first: float, last: float, on: bool = False) -> None:
    with doc.edit("undo.loop", "transport"):
        doc.project.loop_enabled, doc.project.loop_start, doc.project.loop_end = on, first, last


def _tone(doc: Document, eng: Engine, beats: float, track: str, level: float = 0.25):
    """An audio clip from the song's start that plays one constant level: where it is silent shows in the output."""
    frames = np.full((eng.beat_to_sample(beats), 2), level, np.float32)
    eng.store.put("tone.wav", frames)
    return doc.add_audio_clip(track, doc.add_sample("tone.wav", "tone"), 0.0, len(frames) / SR)


# ---- count-in -----------------------------------------------------------------------------------
@pytest.mark.parametrize("bars", [1, 2])
@pytest.mark.parametrize("signature", [(4, 4), (7, 8), (3, 4)])
def test_the_music_starts_on_the_sample_where_the_count_ends(song, bars, signature):
    doc, eng, card = song
    with doc.edit("undo.tempo", "all"):
        doc.project.numerator, doc.project.denominator = signature
    start = doc.project.beats_per_bar()  # the second bar
    track = doc.add_track(AUDIO)
    _tone(doc, eng, 64.0, track.id)
    eng.set_position(start)
    begin = eng.pos
    eng.metronome_gain = 0.0  # only the music
    eng.play(count_in_bars=bars)
    assert eng.count_beats == bars * signature[0]
    card.run(3)
    assert eng.pos == begin and eng.count_beats > 0
    card.run_to(start + 1.0)
    beat = 60.0 / 140.0 * SR * 4 / signature[1]
    assert np.flatnonzero(card.output())[0] == round(bars * signature[0] * beat)
    assert eng.count_beats == 0


def test_the_count_follows_the_bars_of_the_song(song):
    """From the middle of a bar the accent is where the song has it; a start on a beat has no click in the count: the song's
    own metronome plays that one."""
    count = count_in(6.0, 120.0, (4, 4), 1, SR)
    assert count.length == 96000
    assert count.clicks == [(0, False), (24000, False), (48000, True), (72000, False)]
    rounded_up = 4.0 + 0.4 / 24000  # a position is a whole sample
    assert [at for at, _ in count_in(rounded_up, 120.0, (4, 4), 1, SR).clicks] == [0, 24000, 48000, 72000]
    assert [first for _, first in count_in(0.0, 120.0, (3, 4), 2, SR).clicks] == [True, False, False] * 2


def test_every_click_of_the_count_is_heard(song):
    _doc, eng, card = song
    eng.play(count_in_bars=1)
    card.run_to(0.5)
    beat = 60.0 / 140.0 * SR
    out = np.abs(card.output())
    for k in range(4):
        at = round(k * beat)
        assert out[at + 1:at + 200].max() > 0.2
        assert out[at + 2000:round((k + 1) * beat)].max() < 1e-3


def test_stopping_ends_the_count_too(song):
    _doc, eng, card = song
    eng.play(count_in_bars=2)
    card.run(4)
    eng.stop()
    assert eng.count_beats == 0
    eng.play()
    card.run(1)
    assert eng.pos == BLOCK


@pytest.mark.parametrize(("signature", "bar"), [((4, 4), 4.0), ((7, 8), 3.5), ((6, 8), 3.0), ((2, 2), 4.0)])
def test_the_metronome_clicks_every_beat_of_the_signature(song, signature, bar):
    """In 7/8 its accent wandered away from the bars, in 6/8 it played three clicks. And it left out a beat that is rounded up
    to the very sample where playing starts, as the second bar at 140 BPM."""
    doc, eng, _card = song
    with doc.edit("undo.tempo", "all"):
        doc.project.numerator, doc.project.denominator = signature
    clicks = []
    eng._click = lambda at, first: clicks.append((done + at, first))
    eng.metronome = True
    eng.set_position(bar)
    begin, done = eng.pos, 0
    eng.play()
    while done < eng.beat_to_sample(3 * bar) - begin:
        eng.process(BLOCK)
        done += BLOCK
    unit, last = 4.0 / signature[1], eng.beat_to_sample(3 * bar) - begin
    wanted = [(eng.beat_to_sample(bar + k * unit) - begin, k % signature[0] == 0) for k in range(2 * signature[0])]
    assert [c for c in clicks if c[0] < last] == wanted


# ---- where a take lies ------------------------------------------------------------------------------
@pytest.mark.parametrize("lags", [(700, 900, 200), (1500, 1100, 0), (64, 512, 511)])
@pytest.mark.parametrize("begin", ["at once", "count-in", "rolling"])
def test_a_take_lies_on_the_sample_where_it_was_played(song, monkeypatch, lags, begin):
    doc, eng, _card = song
    card = SoundCard(eng, monkeypatch, *lags)
    track = doc.add_track(AUDIO)
    eng.metronome = True
    eng.set_position(4.0)
    if begin == "rolling":
        eng.play()
        card.run(7)
    assert eng.start_recording({track.id}, set()) == ""
    if begin != "rolling":
        eng.play(count_in_bars=int(begin == "count-in"))
    card.run_to(9.0)
    take = eng.stop_recording()
    piece = _sound(_only(take))
    if begin != "rolling":
        assert piece.start == eng.beat_to_sample(4.0)
    assert piece.frame + piece.length == len(take.audio) and take.audio.shape[1] == 2
    _assert_clicks(eng, take, piece, np.arange(4.0 if begin != "rolling" else 5.0, 8.0))


def test_a_busy_computer_doesnt_move_a_take(song, monkeypatch):
    """One late callback used to shift the whole take: now the earliest of many tells the time."""
    doc, eng, _card = song
    card = SoundCard(eng, monkeypatch, late=0.004)
    track = doc.add_track(AUDIO)
    eng.metronome = True
    eng.start_recording({track.id}, set())
    eng.play(count_in_bars=1)
    card.run_to(8.0)
    take = eng.stop_recording()
    piece = _sound(_only(take))
    heard = np.flatnonzero(np.abs(take.audio[piece.frame + 2000:, 0]) > 1e-3)[0] + 2000  # the click of beat 1
    assert abs(heard - eng.beat_to_sample(1.0)) <= 6  # samples: an eighth of a millisecond, not four


@pytest.mark.parametrize("target", [2.0, 12.0])
def test_a_jump_of_the_playhead_begins_a_new_piece(song, target):
    """What was played afterwards landed where the playhead would have been without the jump."""
    doc, eng, card = song
    audio, synth = doc.add_track(AUDIO), _silent_synth(doc)
    eng.metronome = True
    eng.start_recording({audio.id}, {synth})
    eng.play()
    card.run_to(5.5)
    eng.note(synth, True, 60)
    card.run_to(6.3)  # between two clicks: the rest of one would sound into the next
    left = eng.pos
    eng.set_position(target)
    card.run_to(target + 1.5)
    eng.note(synth, False, 60)
    eng.note(synth, True, 62)
    card.run_to(target + 4.0)
    take = eng.stop_recording()
    before, after = take.pieces
    assert _sound(before).start == 0 and _sound(before).length == left
    assert _sound(after).start == eng.beat_to_sample(target)
    _assert_clicks(eng, take, _sound(before), np.arange(0.0, 5.5))
    _assert_clicks(eng, take, _sound(after), np.arange(target, target + 3.0))
    (_, first, _, ended, _), = before.notes
    (_, second, begun, _, _), = after.notes
    assert (first, second) == (60, 62) and ended == left, "a held note ends where the playhead jumped away"
    assert eng.sample_to_beat(begun) == pytest.approx(target + 1.5, abs=0.03)


def test_another_tempo_in_the_middle_of_a_take_keeps_its_beats(song):
    """The take began at beat 8, and landed at beat 4 after the tempo was halved."""
    doc, eng, card = song
    audio, synth = doc.add_track(AUDIO), _silent_synth(doc)
    eng.metronome = True
    eng.set_position(8.0)
    eng.start_recording({audio.id}, {synth})
    eng.play()
    card.run_to(9.0)
    eng.note(synth, True, 60)
    card.run_to(10.0)
    eng.note(synth, False, 60)
    eng.note(synth, True, 62)
    card.run_to(10.5)
    with doc.edit("tip.tempo", "transport"):
        doc.project.bpm = 70.0
    card.run_to(12.0)
    eng.note(synth, False, 62)
    card.run_to(14.5)
    take = eng.stop_recording()
    piece = _only(take)
    fast, slow = piece.sounds
    assert eng.sample_to_beat(fast.start) == pytest.approx(8.0, abs=1e-4)
    assert fast.length == pytest.approx(2.5 * 60 / 140 * SR, abs=BLOCK), "the audio keeps its own length"
    beats = [eng.sample_to_beat(x) for note in piece.notes for x in note[2:4]]
    assert beats == pytest.approx([9.0, 10.0, 10.0, 12.0], abs=0.03), "a held note runs on"
    _assert_clicks(eng, take, slow, np.arange(11.0, 14.0))


def test_dragging_the_tempo_during_a_take_leaves_no_hole(song):
    """Each step of the drag was too short for a clip: the audio of the whole drag was silent."""
    doc, eng, card = song
    audio = doc.add_track(AUDIO)
    eng.metronome = True
    eng.start_recording({audio.id}, set())
    eng.play()
    card.run_to(3.5)
    for step in range(40):
        with doc.edit("tip.tempo", "transport"):
            doc.project.bpm = 140.0 - step * 0.5
        card.run(2)
    card.run_to(9.0)
    take = eng.stop_recording()
    first, second = _only(take).sounds
    assert first.start == 0 and abs(first.frame + first.length - second.frame) <= 2
    _assert_clicks(eng, take, second, np.arange(math.ceil(eng.sample_to_beat(second.start)), 9.0 - 1.0))


def test_lost_input_long_before_the_region_doesnt_move_the_take(song):
    """The computer hiccuped in the lead-in: the whole region was as many samples early."""
    doc, eng, card = song
    track = doc.add_track(AUDIO)
    eng.metronome = True
    _loop(doc, 8.0, 12.0)
    eng.start_recording({track.id}, set(), punch=True)
    eng.play()
    card.run_to(2.0)
    stream, eng.in_stream = eng.in_stream, None  # nine blocks never arrive
    card.run(9)
    eng.in_stream = stream
    while not eng.take_over:
        card.run(1)
    take = eng.stop_recording()
    _assert_clicks(eng, take, _sound(_only(take)), np.arange(8.0, 12.0))


def test_a_microphone_that_falls_silent_doesnt_keep_the_take_open(song):
    doc, eng, card = song
    track = doc.add_track(AUDIO)
    _loop(doc, 2.0, 4.0)
    eng.start_recording({track.id}, set(), punch=True)
    eng.play()
    card.run_to(3.0)
    eng.in_stream.callback = lambda *_args: None
    while not eng.take_over:
        card.run(1)
    assert eng.pos <= eng.beat_to_sample(4.0) + 1.1 * SR
    piece = _only(eng.stop_recording())
    assert piece.sounds[0].start == eng.beat_to_sample(2.0)


def test_keys_and_the_tempo_can_come_at_once():
    """The MIDI input has a thread of its own."""
    take = Take(SR, (), {"t"})
    take.moves(0, BLOCK, BLOCK, 0.0)
    ends, failed = threading.Event(), []

    def play() -> None:
        try:
            while not ends.is_set():
                for pitch in range(100):
                    take.press("t", pitch, 0.5, 10)
                for pitch in range(100):
                    take.release("t", pitch, 20)
        except RuntimeError as exc:
            failed.append(exc)

    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    player = threading.Thread(target=play)
    player.start()
    try:
        for _ in range(300):
            take.retime(lambda pos: pos)
            take._played.clear()
    finally:
        ends.set()
        player.join()
        sys.setswitchinterval(interval)
    assert not failed


def test_what_came_just_before_a_take_is_kept_beside_it(song):
    """An attack a little too early isn't lost: the clip's left edge can be pulled out to it."""
    doc, eng, card = song
    track = doc.add_track(AUDIO)
    eng.start_recording({track.id}, set())
    eng.play(count_in_bars=2)
    card.run_to(4.0)
    piece = _sound(_only(eng.stop_recording()))
    assert piece.frame == HANDLE * SR and piece.start == 0


def test_without_an_output_device_the_microphone_is_still_recorded(song, monkeypatch):
    doc, eng, card = song
    monkeypatch.setattr(eng, "stream", None)
    track = doc.add_track(AUDIO)
    eng.start_recording({track.id}, set())
    for i in range(20):
        card.clock = i * BLOCK / SR
        eng._in_callback(np.full((BLOCK, 1), 0.5, np.float32), BLOCK, None, None)
    eng.latency = 0.0
    eng.in_stream.latency = 0.0
    piece = _sound(_only(eng.stop_recording()))
    assert (piece.start, piece.frame, piece.length) == (0, 0, 20 * BLOCK)


def test_a_microphone_that_fails_leaves_the_notes(song, monkeypatch):
    doc, eng, card = song
    audio, synth = doc.add_track(AUDIO), doc.add_track(INSTRUMENT, "synth")
    monkeypatch.setattr(card, "_open_input", None)
    monkeypatch.setattr("grooveborn.audio.engine.sd.InputStream", lambda **_options: 1 / 0)
    assert "division" in eng.start_recording({audio.id}, {synth.id})
    eng.play()
    card.run(2)
    eng.note(synth.id, True, 60)
    card.run(5)
    eng.note(synth.id, False, 60)
    assert eng.recorded_tracks == (frozenset(), {synth.id})
    take = eng.stop_recording()
    assert take.audio is None and _only(take).notes == [(synth.id, 60, 2 * BLOCK, 7 * BLOCK, 0.8)]


# ---- punch ----------------------------------------------------------------------------------------
def test_a_punched_take_has_only_the_region(song):
    """The loop region is recorded and nothing else; the song goes on behind it, and doesn't jump back."""
    doc, eng, card = song
    track, other = doc.add_track(AUDIO), doc.add_track(AUDIO)
    _tone(doc, eng, 32.0, track.id)
    _loop(doc, 4.0, 8.0, on=True)
    eng.start_recording({track.id}, set(), punch=True)
    eng.play()
    card.run_to(3.0)
    assert eng.growing_take() == []
    card.run_to(6.0)
    (tracks, first, last), (no_tracks, _, _) = eng.growing_take()
    assert tracks == {track.id} and not no_tracks and first == pytest.approx(4.0, abs=1e-4) and last == pytest.approx(eng.beat())
    assert not eng.take_over
    while not eng.take_over:
        card.run(1)
    region = eng.beat_to_sample(4.0), eng.beat_to_sample(8.0)
    assert region[1] + card.out_lag + card.in_lag <= eng.pos + BLOCK, "the input hears the end of the region later"
    piece = _only(eng.stop_recording())
    take = _sound(piece)
    assert (take.start, take.start + take.length) == region == piece.span
    way = card.out_lag + card.in_lag - card.phase  # from the engine through the air to the first frame of a take
    assert take.frame == region[0] + way < HANDLE * SR  # all that came before: less than the handle
    card.run_to(9.0)
    out = card.output()
    assert np.all(out[:region[0]] > 0.2) and np.all(out[region[0]:region[1]] == 0.0)
    assert other.clips == []  # and after the take, the old clip plays again: only the window replaces it
    assert np.all(out[-BLOCK:] > 0.2)


def test_a_punched_instrument_is_silent_only_where_it_is_played_again(song):
    doc, eng, _card = song
    synth = doc.add_track(INSTRUMENT, "synth")
    doc.add_midi_clip(synth.id, 0.0, 8.0, [Note(60 + k, float(k), 0.5) for k in range(8)])
    plan = next(plan for plan, _rt in eng._order if plan.id == synth.id)
    region = eng.beat_to_sample(2.0), eng.beat_to_sample(4.0)
    events = eng._events(plan, [(0, eng.beat_to_sample(8.0), 0)], region)
    started = [pitch for _at, kind, _key, pitch, _vel in events if kind == 1]
    ended = [pitch for _at, kind, _key, pitch, _vel in events if kind != 1]
    assert started == [60, 61, 64, 65, 66, 67] and ended == list(range(60, 68))


@pytest.mark.parametrize("jump", ["to the region", "back and again", "from the middle"])
def test_a_jump_during_a_punched_take_doesnt_move_it(song, jump):
    """Audio from elsewhere in the song replaced the region: a click on the ruler was enough."""
    doc, eng, card = song
    audio, synth = doc.add_track(AUDIO), _silent_synth(doc)
    eng.metronome = True
    _loop(doc, 4.0, 8.0)
    begin, leave, back = {"to the region": (0.0, 1.0, 3.0), "back and again": (0.0, 6.0, 0.0),
                          "from the middle": (6.0, 7.0, 3.0)}[jump]
    eng.set_position(begin)
    eng.start_recording({audio.id}, {synth}, punch=True)
    eng.play()
    card.run_to(leave)
    eng.note(synth, True, 50)
    eng.note(synth, False, 50)
    eng.set_position(back)
    card.run_to(4.5)
    eng.note(synth, True, 60)
    eng.note(synth, False, 60)
    while not eng.take_over:
        card.run(1)
    assert eng.beat() < 8.3
    take = eng.stop_recording()
    piece = _only(take)  # what the first try left in the region was played again
    sound = _sound(piece)
    assert piece.span == (eng.beat_to_sample(4.0), eng.beat_to_sample(8.0)) == (sound.start, sound.start + sound.length)
    _assert_clicks(eng, take, sound, np.arange(4.0, 8.0))
    assert [note[1] for note in piece.notes] == [60]


def test_two_halves_of_a_region_stay_beside_each_other(song):
    doc, eng, card = song
    track = doc.add_track(AUDIO)
    eng.metronome = True
    _loop(doc, 4.0, 8.0)
    eng.set_position(4.0)
    eng.start_recording({track.id}, set(), punch=True)
    eng.play()
    card.run_to(5.5)
    eng.set_position(6.0)
    while not eng.take_over:
        card.run(1)
    take = eng.stop_recording()
    first, second = take.pieces
    _assert_clicks(eng, take, _sound(first), [4.0, 5.0])
    _assert_clicks(eng, take, _sound(second), [6.0, 7.0])


def test_undoing_the_region_keeps_the_punch(song):
    """It became an empty region at once, and the take was thrown away."""
    doc, eng, card = song
    track = doc.add_track(AUDIO)
    _loop(doc, 0.0, 0.0)
    _loop(doc, 1.0, 2.0)
    eng.start_recording({track.id}, set(), punch=True)
    eng.play()
    card.run_to(1.5)
    doc.undo()
    assert doc.project.loop_end == 0.0 and not eng.take_over
    with doc.edit("tip.tempo", "transport"):
        doc.project.bpm = 100.0
    card.run_to(2.2)
    assert _only(eng.stop_recording()).span == pytest.approx((eng.beat_to_sample(1.0), eng.beat_to_sample(2.0)), abs=1)


def test_moving_the_region_during_a_take_moves_the_punch(song):
    doc, eng, card = song
    synth = doc.add_track(INSTRUMENT, "synth")
    eng.start_recording(set(), {synth.id}, punch=True)
    eng.play()
    card.run(2)
    eng.note(synth.id, True, 60)
    _loop(doc, 1.0, 2.0)
    card.run_to(1.2)
    eng.note(synth.id, True, 62)
    card.run_to(2.1)
    assert eng.take_over
    piece = _only(eng.stop_recording())
    assert [note[1] for note in piece.notes] == [62]
    assert piece.span == (eng.beat_to_sample(1.0), eng.beat_to_sample(2.0))


@pytest.mark.parametrize(("region", "parts"), [
    ((100, 200), [(50, 50, 0)]), ((0, 60), [(60, 40, 10)]), ((60, 80), [(50, 10, 0), (80, 20, 30)]), ((0, 500), []),
    ((200, 300), [(50, 50, 0)])])
def test_outside(region, parts):
    assert outside([(50, 50, 0)], region) == parts


# ---- notes ----------------------------------------------------------------------------------------
def _take(punch=None) -> Take:
    take = Take(SR, (), {"t"}, punch)
    take.moves(1000, 201_000, 200_000, 0.0)
    return take


def test_a_note_a_little_before_the_first_beat_belongs_to_it():
    """The finger is often quicker than the bar. What was played earlier in the count-in was only for warming up."""
    take = _take()
    early = int(EARLY * SR)
    take.press("t", 36, 0.9, 1000, count_left=early // 2)
    take.release("t", 36, 1000 - early // 4)  # a drum: over before the take begins
    take.press("t", 60, 0.8, 1000, count_left=early)
    take.release("t", 60, 9000)
    take.press("t", 61, 0.7, 1000, count_left=early + 1)
    take.release("t", 61, 9000)
    assert _only(take.finish(201_000, 0)).notes == [("t", 36, 1000, 1001, 0.9), ("t", 60, 1000, 9000, 0.8)]


def test_another_tempo_in_the_count_in_leaves_the_warming_up_out(song):
    """From the song's first beat on, a note a second early came into the take."""
    doc, eng, card = song
    synth = doc.add_track(INSTRUMENT, "synth")
    eng.start_recording(set(), {synth.id})
    eng.play(count_in_bars=1)
    card.run(20)
    eng.note(synth.id, True, 60)
    with doc.edit("tip.tempo", "transport"):
        doc.project.bpm = 100.0
    card.run_to(1.0)
    eng.note(synth.id, True, 62)
    card.run_to(2.0)
    assert [note[1] for note in _only(eng.stop_recording()).notes] == [62]


def test_punched_notes_stay_inside_the_region():
    take = _take((50_000, 90_000))
    for pitch, start, end in ((1, 10_000, 20_000), (2, 10_000, 60_000), (3, 49_000, 60_000), (4, 60_000, 70_000),
                              (5, 80_000, 95_000), (6, 90_000, 99_000)):
        take.press("t", pitch, 0.5, start)
        take.release("t", pitch, end)
    take.press("t", 7, 0.5, 89_000)  # still held at the end
    result = _only(take.finish(201_000, 0))
    assert result.notes == [("t", 3, 50_000, 60_000, 0.5), ("t", 4, 60_000, 70_000, 0.5), ("t", 5, 80_000, 90_000, 0.5),
                            ("t", 7, 89_000, 90_000, 0.5)]
    assert result.span == (50_000, 90_000)


def test_a_note_held_while_the_loop_turns_ends_at_the_loops_end():
    """It got almost no length."""
    take = _take()
    take.press("t", 60, 0.5, 90_000)
    take.release("t", 60, 2_000, turn=96_000)
    assert _only(take.finish(3_000, 0, 96_000)).notes == [("t", 60, 90_000, 96_000, 0.5)]


def test_a_take_that_ends_in_its_count_in_is_empty(song):
    doc, eng, card = song
    audio, synth = doc.add_track(AUDIO), doc.add_track(INSTRUMENT, "synth")
    eng.start_recording({audio.id}, {synth.id})
    eng.play(count_in_bars=2)
    card.run(5)
    eng.note(synth.id, True, 60)
    card.run(5)
    take = eng.stop_recording()
    assert take.audio is None and take.pieces == [] and not eng.recording
