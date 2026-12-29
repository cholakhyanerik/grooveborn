"""Separating a song into tracks: the question before it, and the progress in the status bar while it runs."""

import math
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from grooveborn import APP_NAME
from grooveborn.audio.samples import SampleStore, audio_info
from grooveborn.audio.stems.job import Cancelled, Job, Request, SeparationError
from grooveborn.audio.stems.weights import model_path
from grooveborn.core.model import AudioClip, Sample, new_id, one_line
from grooveborn.core.validate import InvalidProject
from grooveborn.i18n import tr
from grooveborn.ui.context import Context
from grooveborn.ui.widgets import ElidedLabel, plain_label, show_message

USUAL_SPEED = 56.0  # seconds of work for a second of music, divided by the number of processors: a laptop of 2025
LABEL_WIDTH = 340  # pixels in the status bar: the time left in every language, and the start of the song's name
CANCELLED = "cancelled"
MOST_OF_IT = 0.95  # a clip that plays more of its file than this isn't asked about the rest


def part_name(part: str) -> str:
    return {"vocals": tr("label.part_vocals"), "instrumental": tr("label.part_instrumental"),
            "drums": tr("label.part_drums"), "bass": tr("label.part_bass"), "other": tr("label.part_other")}[part]


def error_text(reason: str) -> str:
    """What to tell the user; `reason` of a `SeparationError`."""
    texts = {"unreadable": tr("msg.separate_unreadable"), "silent": tr("msg.separate_silent"),
             "model": tr("msg.separate_no_model"), "memory": tr("msg.no_memory"), "disk": tr("msg.separate_disk")}
    return texts.get(reason, tr("msg.separate_failed"))


@dataclass(frozen=True, slots=True)
class Piece:
    """The part of an audio file that a clip plays, in seconds."""

    start: float
    end: float
    length: float  # of the whole file

    @classmethod
    def of(cls, clip: AudioClip, length: float) -> Piece:
        start = min(max(0.0, clip.source_offset), length)
        return cls(start, max(start, min(length, clip.source_offset + clip.duration)), length)

    @property
    def is_most(self) -> bool:
        return self.end - self.start > MOST_OF_IT * self.length


class SeparationDialog(QDialog):
    """Which parts, and whether the whole file or only what the clip plays; `speed` in seconds of work per second."""

    def __init__(self, piece: Piece, speed: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.piece, self.speed = piece, speed
        self.setWindowTitle(tr("dlg.separate"))
        self.two = QRadioButton(tr("label.separate_two"))
        self.four = QRadioButton(tr("label.separate_four"))
        self.two.setChecked(True)
        self.only_piece = QCheckBox(tr("label.separate_piece"))
        self.only_piece.setToolTip(tr("tip.separate_piece"))
        self.only_piece.setHidden(piece.is_most)
        self.only_piece.toggled.connect(self._show_time)
        self.time = plain_label()
        self.time.setObjectName("dim")
        self.time.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        start = buttons.addButton(tr("btn.separate"), QDialogButtonBox.ButtonRole.AcceptRole)
        start.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        for w in (self.two, self.four, self.only_piece, self.time, buttons):
            lay.addWidget(w)
        self.setMinimumWidth(420)
        self._show_time()

    def _show_time(self) -> None:
        start, end = self.span()
        self.time.setText(tr("label.separate_time", n=minutes((end - start) * self.speed)))

    def mode(self) -> str:
        return "two" if self.two.isChecked() else "four"

    def span(self) -> tuple[float, float]:
        """Seconds of the file to separate."""
        return (self.piece.start, self.piece.end) if self.only_piece.isChecked() else (0.0, self.piece.length)


def minutes(seconds: float) -> int:
    return max(1, math.ceil(seconds / 60))


class SeparationWorker(QThread):
    """Waits for the process that separates, and decodes what it wrote: the window would stop for it otherwise."""

    # Each says which separation it belongs to: a signal can still be under way when that one was stopped, and
    # `QObject.sender()` doesn't tell (it is None once the worker is gone, and someone else's inside other slots)
    progressed = Signal(int, float)  # 0…1
    done = Signal(int, object)  # part -> Path
    failed = Signal(int, str, str)  # the reason of a SeparationError, or "cancelled"; details for the log

    def __init__(self, number: int, request: Request, store: SampleStore) -> None:
        super().__init__()
        self.number, self.job, self.store = number, Job(request), store

    def run(self) -> None:
        try:
            files = self.job.run(lambda share: self.progressed.emit(self.number, share))
            for path in files.values():
                if self.store.load(str(path)) is None:
                    raise SeparationError("memory", f"{path.name} can't be loaded")
            if self.job.cancelled:
                raise Cancelled
            self.done.emit(self.number, files)
        except Cancelled:
            self.failed.emit(self.number, CANCELLED, "")
        except SeparationError as exc:
            self.failed.emit(self.number, exc.reason, exc.detail)
        except Exception as exc:  # the boundary of the thread: without an answer the panel would wait forever
            self.failed.emit(self.number, "failed", f"{type(exc).__name__}: {exc}")


@dataclass(slots=True)
class _Task:
    clip_id: str
    sample_id: str
    name: str  # of the song
    begin: float  # seconds into the song's file
    seconds: float  # of music
    folder: Path
    worker: SeparationWorker
    started: float


class SeparationPanel(QWidget):
    """Progress and Cancel in the status bar, only there while a separation runs. One runs at a time."""

    focusFreed = Signal()  # the panel had the focus and goes away: Qt would pass it on to the tempo box

    def __init__(self, ctx: Context, new_folder: Callable[[], Path], drop_folder: Callable[[Path], None],
                 log: Callable[[str], Path | None]) -> None:
        """`log` writes details for a bug report, and returns the file."""
        super().__init__()
        self.ctx, self._new_folder, self._drop_folder, self._log = ctx, new_folder, drop_folder, log
        self.speed = USUAL_SPEED / (os.process_cpu_count() or 1)  # measured by the first separation
        self._task: _Task | None = None
        self._count = 0
        self.label = ElidedLabel()
        self.label.setFixedWidth(LABEL_WIDTH)
        self.label.setStyleSheet("padding: 0")  # the status bar's own would hide the "…" of a long name
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedWidth(150)
        self.cancel_button = QPushButton(tr("btn.cancel"))
        self.cancel_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.cancel_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # a click leaves the focus where it is
        self.cancel_button.clicked.connect(self.cancel)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for w in (self.label, self.bar, self.cancel_button):
            lay.addWidget(w)
        self.hide()

    @property
    def running(self) -> bool:
        return self._task is not None

    # ---- start -------------------------------------------------------------------------------------------
    def ask(self, clip_id: str) -> None:
        """Ask what to separate the clip into, and start."""
        found = self.ctx.project.find_clip(clip_id)
        if self.running:
            self.ctx.status.emit(tr("msg.separate_busy"))
            return
        if not found or not isinstance(found[1], AudioClip):
            return
        clip = found[1]
        sample = self.ctx.project.samples.get(clip.sample_id)
        if not model_path().is_file():
            self._tell("model")
            return
        try:
            length = audio_info(sample.path)[0] if sample else 0.0
        except (OSError, RuntimeError):  # gone, or not audio (soundfile)
            length = 0.0
        piece = Piece.of(clip, length)
        if sample is None or piece.end <= piece.start:
            self._tell("unreadable")
            return
        dialog = SeparationDialog(piece, self.speed, self.window())
        if dialog.exec():
            self.start(clip, sample, dialog.mode(), dialog.span())
        dialog.deleteLater()

    def start(self, clip: AudioClip, sample: Sample, mode: str, span: tuple[float, float]) -> None:
        folder = self._new_folder()
        self._count += 1
        worker = SeparationWorker(self._count, Request(sample.path, str(folder), mode, *span), self.ctx.store)
        self._task = _Task(clip.id, sample.id, sample.name, span[0], span[1] - span[0], folder, worker, time.monotonic())
        worker.progressed.connect(self._progress)
        worker.done.connect(self._finish)  # methods, not lambdas: those would run in the worker's thread
        worker.failed.connect(self._fail)
        self._show_progress(self._task, 0.0)
        self.cancel_button.setEnabled(True)
        self.show()
        worker.start()

    def _progress(self, number: int, share: float) -> None:
        if (task := self._current(number)) is not None:
            self._show_progress(task, share)

    def _show_progress(self, task: _Task, share: float) -> None:
        spent = time.monotonic() - task.started
        # the first per cents say little: they hold the start of the process, too
        whole = spent / share if share > 0.05 else max(spent, task.seconds * self.speed)
        self.bar.setValue(int(share * 1000))
        self.label.setText(tr("status.separating", name=one_line(task.name), n=minutes(whole - spent)))

    # ---- end ---------------------------------------------------------------------------------------------
    def cancel(self) -> None:
        if self._task is not None:
            self._free_focus()
            self.cancel_button.setEnabled(False)
            self._task.worker.job.cancel()  # `_fail(CANCELLED)` follows

    def may_stop(self) -> bool:
        """Before the project closes: ask whether the separation may be lost."""
        return not self.running or QMessageBox.question(
            self.window(), APP_NAME, tr("msg.separate_running")) == QMessageBox.StandardButton.Yes

    def stop(self) -> None:
        """End it now, without a word: the project is closing."""
        if (task := self._close()) is not None:
            task.worker.job.cancel()
            task.worker.wait()
            self._drop_folder(task.folder)

    def _current(self, number: int) -> _Task | None:
        """The separation with this number, if it is still the one that runs."""
        return self._task if self._task is not None and self._task.worker.number == number else None

    def _free_focus(self) -> None:
        if self.isAncestorOf(self.window().focusWidget()):
            self.focusFreed.emit()

    def _close(self) -> _Task | None:
        task, self._task = self._task, None
        self._free_focus()
        self.hide()
        return task

    def _fail(self, number: int, reason: str, detail: str) -> None:
        if (task := self._current(number)) is None:
            return
        self._close()
        task.worker.wait()
        self._drop_folder(task.folder)
        if reason == CANCELLED:
            self.ctx.status.emit(tr("msg.cancelled"))
        else:
            self._tell(reason, detail)

    def _finish(self, number: int, files: dict[str, Path]) -> None:
        if (task := self._current(number)) is None:  # also when it was stopped while it waited below
            return
        if task.worker.job.cancelled:  # just before it was done
            self._fail(number, CANCELLED, "")
            return
        if self.ctx.doc.in_transaction:  # the mouse is holding something: its edit must not take in this one
            QTimer.singleShot(100, lambda: self._finish(number, files))
            return
        self._close()
        task.worker.wait()
        self.speed = (time.monotonic() - task.started) / max(task.seconds, 1.0)
        found = self.ctx.project.find_clip(task.clip_id)
        if not found or found[1].sample_id != task.sample_id:
            self._drop_folder(task.folder)
            self.ctx.status.emit(tr("msg.separate_gone"))
            return
        parts = [(name := part_name(part), Sample(new_id(), tr("label.part_of", song=task.name, part=name), str(path)))
                 for part, path in files.items()]
        try:
            clips = self.ctx.doc.separate_clip(task.clip_id, parts, task.begin)
        except InvalidProject as exc:
            self._drop_folder(task.folder)
            self.ctx.status.emit(tr("msg.separate_too_big", where=exc.where))
            return
        self.ctx.select_clips(clips, self.ctx.project.find_clip(clips[0])[0].id)
        self.ctx.status.emit(tr("msg.separated", name=task.name))

    def _tell(self, reason: str, detail: str = "") -> None:
        text = error_text(reason)
        if text == error_text("failed") and (log := self._log(f"Separating into tracks: {reason}: {detail}")):
            text += "\n\n" + tr("msg.log_at", path=str(log))
        show_message(self.window(), QMessageBox.Icon.Warning, text)
