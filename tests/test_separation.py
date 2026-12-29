"""The panel that separates a song into tracks: what it asks, shows and leaves behind. The separation itself is a stand-in."""

import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from grooveborn.audio import dsp
from grooveborn.audio.engine import Engine
from grooveborn.audio.samples import SampleStore
from grooveborn.audio.stems.job import Cancelled, SeparationError
from grooveborn.audio.stems.song import PARTS
from grooveborn.core import validate
from grooveborn.core.document import Document
from grooveborn.core.model import AUDIO, AudioClip, Sample
from grooveborn.core.project_io import load_project, save_project
from grooveborn.i18n import tr
from grooveborn.ui import separation
from grooveborn.ui.context import Context
from grooveborn.ui.separation import Piece, SeparationDialog, SeparationPanel

SECONDS = 4.0


class StandIn:
    """Instead of `Job`: writes quiet noise when the test lets it."""

    def __init__(self, request):
        self.request, self.cancelled = request, False
        self.go, self.error = threading.Event(), ""
        jobs.append(self)

    def cancel(self):
        self.cancelled = True
        self.go.set()

    def run(self, progress):
        progress(0.5)
        Path(self.request.folder, "half.wav").write_bytes(b"not finished")
        assert self.go.wait(20)
        if self.cancelled:
            raise Cancelled
        if self.error:
            raise SeparationError(self.error, "the details")
        files = {}
        for i, part in enumerate(PARTS[self.request.mode]):
            files[part] = Path(self.request.folder, f"{part}.flac")
            noise = np.random.default_rng(i).normal(0, 0.05, (int((self.request.end - self.request.start) * 44100), 2))
            sf.write(files[part], noise, 44100, subtype="PCM_24")
        return files


jobs: list[StandIn] = []


@pytest.fixture
def panel(tmp_path, monkeypatch):
    dsp.load()  # scipy.signal takes a second or more, and the app has it before anything can be separated
    app = QApplication.instance() or QApplication([])
    QCoreApplication.setOrganizationName("GroovebornTest")
    store = SampleStore(48000)
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    ctx = Context(Document(), Engine(store, 48000, 512, realtime=False), store, settings)
    song, model, folders = tmp_path / "song.wav", tmp_path / "model", []
    sf.write(song, np.random.default_rng(9).normal(0, 0.1, (int(SECONDS * 44100), 2)), 44100)
    model.touch()
    jobs.clear()
    monkeypatch.setattr(separation, "Job", StandIn)
    monkeypatch.setattr(separation, "model_path", lambda: model)

    def new_folder() -> Path:
        folders.append(tmp_path / f"parts{len(folders)}")
        folders[-1].mkdir()
        return folders[-1]

    log: list[str] = []

    def write_log(text: str) -> Path:
        log.append(text)
        return tmp_path / "errors.log"

    p = SeparationPanel(ctx, new_folder, shutil.rmtree, write_log)
    ctx.separationRequested.connect(p.ask)
    p.app, p.log, p.folders, p.said, p.boxes = app, log, folders, [], []
    ctx.status.connect(p.said.append)
    monkeypatch.setattr(separation, "show_message", lambda _parent, _icon, text: p.boxes.append(text))
    t = ctx.doc.add_track(AUDIO, name="Song")
    ctx.project.samples["song"] = Sample("song", "Song", str(song))
    t.clips.append(AudioClip("clip", "song", 2.0, 0.5, 3.0, -2.0, 0.1, 0.2))
    ctx.doc._undo.clear()
    yield p
    p.stop()
    ctx.engine.shutdown()


def _wait_for(true: Callable[[], bool], ms: int) -> bool:
    """Let the window handle its events until `true()`. `QTest.qWait()` keeps the interpreter lock: no thread would run."""
    end = time.monotonic() + ms / 1000
    while not true() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    return true()


def _start(p: SeparationPanel, mode: str = "four", span: tuple[float, float] = (0.0, SECONDS)) -> StandIn:
    clip = p.ctx.project.find_clip("clip")[1]
    p.start(clip, p.ctx.project.samples["song"], mode, span)
    assert _wait_for(lambda: p.bar.value() == 500, 5000)  # the window takes events while the work goes on
    return jobs[-1]


def _end(p: SeparationPanel, job: StandIn) -> None:
    job.go.set()
    assert _wait_for(lambda: not p.running, 60_000)  # a busy computer takes its time


def test_the_song_becomes_tracks_and_one_undo_takes_them_back(panel):
    before = panel.ctx.project.to_dict()
    job = _start(panel)
    assert panel.isVisibleTo(None) and "Song" in panel.label._whole
    assert panel.ctx.project.to_dict() == before  # nothing changes until it is done
    _end(panel, job)
    tracks = panel.ctx.project.tracks
    names = [tr("label.part_vocals"), tr("label.part_drums"), tr("label.part_bass"), tr("label.part_other")]
    assert [t.name for t in tracks] == ["Song", *names] and tracks[0].clips[0].muted
    assert all((c.start, c.source_offset, c.duration, c.gain_db) == (2.0, 0.5, 3.0, -2.0) for t in tracks for c in t.clips)
    assert panel.ctx.selected_clips == {t.clips[0].id for t in tracks[1:]}
    assert not panel.isVisibleTo(None) and tr("msg.separated", name="Song") in panel.said
    panel.ctx.doc.undo()
    assert panel.ctx.project.to_dict() == before and not panel.ctx.doc.can_undo()


def test_the_new_audio_is_inside_the_saved_project(panel, tmp_path):
    _end(panel, _start(panel, "two"))
    assert save_project(panel.ctx.project, tmp_path / "song.grooveborn") == []
    heard = {s.name: SampleStore(48000).load(s.path).frames for s in panel.ctx.project.samples.values()}
    shutil.rmtree(panel.folders[0])
    (tmp_path / "unpacked").mkdir()
    opened = load_project(tmp_path / "song.grooveborn", tmp_path / "unpacked")
    assert len(opened.samples) == 3
    for s in opened.samples.values():
        assert np.array_equal(SampleStore(48000).load(s.path).frames, heard[s.name])


def test_a_piece_keeps_its_place(panel):
    _end(panel, _start(panel, "two", (0.5, 3.5)))
    assert (jobs[-1].request.start, jobs[-1].request.end) == (0.5, 3.5)
    assert [c.source_offset for t in panel.ctx.project.tracks[1:] for c in t.clips] == [0.0, 0.0]


def test_cancel_leaves_nothing_behind(panel):
    before = panel.ctx.project.to_dict()
    _start(panel)
    panel.cancel_button.click()
    assert _wait_for(lambda: not panel.running, 5000)
    assert panel.ctx.project.to_dict() == before and not panel.ctx.doc.can_undo()
    assert not panel.folders[0].exists() and panel.said == [tr("msg.cancelled")] and not panel.boxes


@pytest.mark.parametrize("reason", ["unreadable", "silent", "model", "memory", "disk", "failed", "something new"])
def test_an_error_is_told_and_leaves_nothing_behind(panel, reason):
    before = panel.ctx.project.to_dict()
    job = _start(panel)
    job.error = reason
    _end(panel, job)
    assert panel.ctx.project.to_dict() == before and not panel.folders[0].exists()
    [text] = panel.boxes
    assert text.startswith(separation.error_text(reason))
    # the policy says that the log is written only when something unexpected goes wrong, and that the message names it
    assert ("errors.log" in text) == bool(panel.log) == (reason in ("failed", "something new"))
    assert all("the details" in entry for entry in panel.log)


def test_a_clip_that_went_away_gets_no_tracks(panel):
    job = _start(panel)
    panel.ctx.doc.delete_clips(["clip"])
    before = panel.ctx.project.to_dict()
    _end(panel, job)
    assert panel.ctx.project.to_dict() == before and not panel.folders[0].exists()
    assert tr("msg.separate_gone") in panel.said


def test_the_parts_go_where_the_clip_is_by_then(panel):
    job = _start(panel, "two")
    with panel.ctx.doc.edit("undo.add_clip", "content") as p:
        p.find_clip("clip")[1].start = 10.0
    _end(panel, job)
    assert [c.start for t in panel.ctx.project.tracks for c in t.clips] == [10.0] * 3


def test_it_waits_for_the_mouse(panel):
    """A drag holds its edit open: the new tracks would become a part of it, and Undo would take back both."""
    doc = panel.ctx.doc
    job = _start(panel, "two")
    doc.begin("undo.add_clip")
    job.go.set()
    assert not _wait_for(lambda: not panel.running, 400)
    assert panel.running and len(doc.project.tracks) == 1
    doc.commit("content")
    assert _wait_for(lambda: not panel.running, 5000)
    assert len(doc.project.tracks) == 3 and doc.undo_label() == "undo.separate"


def test_closing_the_project_ends_it(panel):
    _start(panel)
    panel.stop()
    assert not panel.running and jobs[-1].cancelled and not panel.folders[0].exists()
    panel.app.processEvents()  # what the worker had said before goes nowhere
    assert not panel.boxes and not panel.said


def test_what_a_stopped_one_still_says_doesnt_reach_the_next(panel):
    _start(panel, "two").go.set()
    panel._task.worker.wait()  # its answer is under way; nothing keeps the worker alive, as in the app
    panel.stop()
    job = _start(panel, "two")
    assert panel.running and len(panel.ctx.project.tracks) == 1
    _end(panel, job)
    assert len(panel.ctx.project.tracks) == 3 and all(Path(s.path).is_file() for s in panel.ctx.project.samples.values())


def test_cancel_counts_until_the_tracks_are_there(panel):
    """Clicked while the answer was under way, it only made its own button grey."""
    _start(panel, "two").go.set()
    panel._task.worker.wait()
    panel.cancel_button.click()
    assert _wait_for(lambda: not panel.running, 5000)
    assert len(panel.ctx.project.tracks) == 1 and panel.said == [tr("msg.cancelled")] and not panel.folders[0].exists()


def test_from_the_clip_menu_the_panel_begins_anew(panel, monkeypatch):
    """The menu asks through a signal: the panel took that for a late answer, and kept showing the song before."""
    monkeypatch.setattr(SeparationDialog, "exec", lambda self: 1)
    panel.label.setText("the song before")
    panel.bar.setValue(990)
    monkeypatch.setattr(StandIn, "run", lambda self, progress: self.go.wait(20) and {} or {})
    panel.ctx.separationRequested.emit("clip")
    assert panel.running and panel.bar.value() == 0 and "Song" in panel.label._whole
    panel.stop()


def test_only_one_at_a_time_and_only_with_the_network(panel, monkeypatch):
    monkeypatch.setattr(SeparationDialog, "exec", lambda self: pytest.fail("asked"))
    _start(panel)
    panel.ask("clip")
    assert panel.said == [tr("msg.separate_busy")]
    panel.stop()
    separation.model_path().unlink()
    panel.ask("clip")
    assert panel.boxes == [tr("msg.separate_no_model")]


def test_a_clip_without_its_audio_is_told_at_once(panel):
    panel.ctx.project.samples["song"].path += ".gone"
    panel.ask("clip")
    assert panel.boxes == [tr("msg.separate_unreadable")] and not panel.running


def test_the_question(panel, monkeypatch):
    def answer(dialog: SeparationDialog) -> int:
        assert not dialog.only_piece.isHidden()  # the clip plays 3 of 4 seconds
        dialog.four.setChecked(True)
        dialog.only_piece.setChecked(True)
        return 1

    monkeypatch.setattr(SeparationDialog, "exec", answer)
    panel.ask("clip")
    assert jobs[-1].request.mode == "four" and (jobs[-1].request.start, jobs[-1].request.end) == (0.5, 3.5)


def test_the_question_tells_the_time(panel):
    whole = SeparationDialog(Piece(0.0, 240.0, 240.0), 3.5)
    assert whole.only_piece.isHidden() and whole.mode() == "two" and "14" in whole.time.text()
    cut = SeparationDialog(Piece(60.0, 100.0, 240.0), 3.5)
    assert cut.span() == (0.0, 240.0) and "14" in cut.time.text()
    cut.only_piece.setChecked(True)
    assert cut.span() == (60.0, 100.0) and "3" in cut.time.text()


@pytest.mark.parametrize(("offset", "duration", "expected"), [(-2.0, 5.0, (0.0, 3.0)), (3.0, 9.0, (3.0, 4.0)), (9.0, 1.0, (4.0, 4.0))])
def test_a_clip_may_reach_beyond_its_file(offset, duration, expected):
    piece = Piece.of(AudioClip("c", "s", 0.0, offset, duration), 4.0)
    assert (piece.start, piece.end) == expected


def test_tracks_that_dont_fit_arent_added(panel, monkeypatch):
    before = panel.ctx.project.to_dict()
    monkeypatch.setattr(validate, "MAX_TRACKS", 3)
    _end(panel, _start(panel))
    assert panel.ctx.project.to_dict() == before and not panel.ctx.doc.can_undo() and not panel.folders[0].exists()
    assert len(panel.said) == 1 and panel.said[0].startswith(tr("msg.separate_too_big", where="|").split("|")[0])


def test_closing_asks_first(panel, monkeypatch):
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *_: answers.pop(0))
    assert panel.may_stop() and len(answers) == 2  # nothing runs: no question
    _start(panel)
    assert not panel.may_stop() and panel.may_stop()
