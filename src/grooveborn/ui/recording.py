"""Recording in the window: what the ● button records, the count-in, the punch region, and the clips a take becomes."""

import math
from collections.abc import Callable
from itertools import product
from pathlib import Path

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox
lazy import soundfile as sf

from grooveborn import APP_NAME
from grooveborn.audio.recording import Piece, RecordingResult
from grooveborn.core.model import AUDIO, INSTRUMENT, Note, new_id
from grooveborn.i18n import tr
from grooveborn.ui.widgets import show_message

SHORTEST_NOTE = 0.03  # beats
TICKS = 5040  # per beat: every note value from halves to sevenths and 16ths lies on one
PUNCH_FADE = 0.005  # seconds: old and new sound meet without a click


class Recorder(QObject):
    """Starts and ends takes for the main window. `folder` says where their audio files go."""

    def __init__(self, window, folder: Callable[[], Path]) -> None:
        super().__init__(window)
        self.window, self.ctx, self.folder = window, window.ctx, folder
        self.engine, self.doc = window.ctx.engine, window.ctx.doc
        self.count_in = min(2, max(0, self.ctx.settings.value("audio/count_in", 0, type=int)))  # bars
        self.count_menu = self._make_count_menu()

    def _make_count_menu(self) -> QMenu:
        menu = QMenu(tr("menu.count_in"), self.window)
        group = QActionGroup(menu)
        for bars, text in enumerate((tr("menu.count_in_off"), tr("menu.count_in_one"), tr("menu.count_in_two"))):
            act = QAction(text, group, checkable=True, checked=bars == self.count_in)
            act.triggered.connect(lambda _on=False, n=bars: self.set_count_in(n))
            menu.addAction(act)
        return menu

    def set_count_in(self, bars: int) -> None:
        self.count_in = bars
        self.ctx.settings.setValue("audio/count_in", bars)

    def set_punch(self, on: bool) -> None:
        """Record only inside the loop region. A song without one gets it at the playhead, four bars long."""
        self.ctx.punch = on
        if on:
            self._make_region()
        self.window.arrangement.viewport().update()
        self.window.message(tr("msg.punch_on") if on else tr("msg.punch_off"))

    def _make_region(self) -> None:
        p = self.doc.project
        if p.loop_end <= p.loop_start:
            bar = p.beats_per_bar()
            with self.doc.edit("undo.loop", "transport"):
                p.loop_start = math.floor(self.engine.beat() / bar + 1e-6) * bar
                p.loop_end = p.loop_start + 4 * bar

    def new_project(self) -> None:
        """Another project is open: its takes aren't cut by a region of the last one."""
        self.ctx.punch = False
        self._check("punch", False)

    # ---- a take ----------------------------------------------------------------------------
    def toggle(self, on: bool) -> None:
        if on:
            self._start()
        elif self.engine.recording:
            self.finish()

    def _targets(self) -> tuple[set[str], set[str]]:
        """The audio and the instrument tracks to record on: the armed ones, or else the selected one."""
        tracks = [t for t in self.doc.project.tracks if t.arm and t.kind in (AUDIO, INSTRUMENT)]
        selected = self.ctx.track()
        if not tracks and selected and selected.kind in (AUDIO, INSTRUMENT):
            tracks = [selected]
        return {t.id for t in tracks if t.kind == AUDIO}, {t.id for t in tracks if t.kind == INSTRUMENT}

    def _start(self) -> None:
        audio, midi = self._targets()
        if not audio and not midi:
            QMessageBox.information(self.window, APP_NAME, tr("msg.arm_first"))
            self._show_recording(False)
            return
        if self.ctx.punch:
            self._make_region()  # Undo may have taken it away
            if self.engine.beat() >= self.doc.project.loop_end - 1e-6:
                self.window.message(tr("msg.punch_passed"))
                self._show_recording(False)
                return
        err = self.engine.start_recording(audio, midi, self.ctx.punch)
        if err and not midi:
            self.engine.stop_recording()
            self._show_recording(False)
            self.window.message(tr("msg.no_input", err=err[:160]))
            return
        self._show_recording(True)
        if not self.engine.playing:  # without a sound card that plays, a count would never end
            self.window.start_playing(self.count_in if self.engine.stream is not None else 0)
        if err:
            self.window.message(tr("msg.no_input", err=err[:160]))
        elif self.engine.count_beats:
            self.window.message(tr("msg.count_in"))
        else:
            self.window.message(tr("msg.recording_punch") if self.ctx.punch else tr("msg.recording"))

    def _check(self, action: str, on: bool) -> None:
        """Show a switch as on or off, without the click that this would be."""
        act = self.window.actions_[action]
        act.blockSignals(True)
        act.setChecked(on)
        act.blockSignals(False)

    def _show_recording(self, on: bool) -> None:
        self._check("record", on)
        self.window.actions_["punch"].setEnabled(not on)  # what a take is, is settled when it begins
        self.window.arrangement.viewport().update()

    def tick(self) -> None:
        """A punched take ends by itself behind the region, and the song plays on. Not while a drag holds an edit open."""
        if self.engine.take_over and not self.doc.in_transaction:
            self.finish()

    def finish(self) -> None:
        """End the take and put it on its tracks, as one step of Undo."""
        if self.doc.in_transaction:  # a drag: the take would disappear with its Undo
            self.window.let_go()
        counting = self.engine.count_beats > 0
        audio_tracks, _midi = self.engine.recorded_tracks
        take = self.engine.stop_recording()
        self._show_recording(False)
        if counting:  # the song hasn't begun, and nobody asked for it
            self.window.stop()
        if not take.pieces:
            self.window.message(tr("msg.nothing_recorded"))
            return
        path = self._write(take) if take.audio is not None else None
        if path is None and not any(piece.notes for piece in take.pieces):
            return  # the user gave it up
        with self.doc.edit("menu.record", "content"):
            if path is not None:
                self._add_audio(take, path, audio_tracks)
            self._add_notes(take)
            self.doc.project.drop_unused_patterns()
        self.window.message(tr("msg.recorded"))

    def _write(self, take: RecordingResult) -> Path | None:
        """Save the take's audio. If the disk is full, the user chooses another place: nobody can play it a second time."""
        path = None
        while True:
            try:
                target = path or self.folder() / f"rec-{new_id()}.wav"
                sf.write(str(target), take.audio, self.engine.sr, subtype="PCM_24")
                return target
            except (OSError, sf.SoundFileError):
                show_message(self.window, QMessageBox.Icon.Warning, tr("msg.take_not_saved"))
            chosen, _ = QFileDialog.getSaveFileName(self.window, tr("dlg.save_take"), str(Path.home() / "take.wav"),
                                                    "WAV (*.wav)")
            if not chosen:
                return None
            path = Path(chosen)
            if path.suffix.lower() != ".wav":  # the system's dialog adds it itself on Windows, and asks before it overwrites
                path = path.with_name(f"{path.name}.wav")
                path = path.with_name(f"{path.stem}-{new_id()}.wav") if path.exists() else path

    def _add_audio(self, take: RecordingResult, path: Path, track_ids: frozenset[str]) -> None:
        sr, p = self.engine.sr, self.doc.project
        self.ctx.store.put(str(path), take.audio)
        sample = self.doc.add_sample(str(path), f"Rec {len(p.samples) + 1}")
        tracks = [t.id for t in p.tracks if t.id in track_ids] or [self.doc.add_track(AUDIO).id]  # all of them were deleted
        for track_id, piece in product(tracks, take.pieces):
            if piece.span and piece.sounds:
                last = piece.sounds[-1]
                self.doc.clear_range(track_id, self._beat(piece.sounds[0].start), self._beat(last.start + last.length), PUNCH_FADE)
            for sound in piece.sounds:
                clip = self.doc.add_audio_clip(track_id, sample, self._beat(sound.start), sound.length / sr)
                clip.source_offset = sound.frame / sr
                if piece.span:
                    clip.fade_in = clip.fade_out = PUNCH_FADE

    def _beat(self, sample: int) -> float:
        """The beat where something begins or is cut at this sample. A beat is rounded to a sample, often up: the sample's own
        beat is then just behind it, and a cut there would leave the old note that lies on the beat."""
        p, exact = self.doc.project, self.engine.sample_to_beat(sample)
        for beat in (p.loop_start, p.loop_end, round(exact * TICKS) / TICKS):
            if self.engine.beat_to_sample(beat) == sample:
                return beat
        return self.engine.sample_to_beat(sample - 0.49)  # the first of all beats that are rounded to it

    def _add_notes(self, take: RecordingResult) -> None:
        homes = {t.id: t.id for t in self.doc.project.tracks}
        for piece in take.pieces:
            for track_id in dict.fromkeys(note[0] for note in piece.notes):
                if track_id not in homes:  # it was deleted while it was recorded
                    homes[track_id] = self.doc.add_track(INSTRUMENT, "synth").id
                self._add_clip(homes[track_id], piece, [note[1:] for note in piece.notes if note[0] == track_id])

    def _add_clip(self, track_id: str, piece: Piece, played: list[tuple[int, int, int, float]]) -> None:
        beat = self.engine.sample_to_beat
        notes = [(pitch, beat(start), beat(end), velocity) for pitch, start, end, velocity in played]
        if piece.span:  # the clip is what was played of the region, and replaces it
            first, last = self._beat(piece.span[0]), self._beat(piece.span[1])
            self.doc.clear_range(track_id, first, last)
        else:  # whole bars around the notes, over what the track has already
            bar = self.doc.project.beats_per_bar()
            first = math.floor(min(n[1] for n in notes) / bar + 1e-6) * bar
            last = math.ceil(max(n[2] for n in notes) / bar - 1e-6) * bar
        self.doc.add_midi_clip(track_id, first, max(last - first, SHORTEST_NOTE), [
            Note(pitch, max(0.0, start - first), max(SHORTEST_NOTE, end - start), velocity)
            for pitch, start, end, velocity in notes], "Rec")
