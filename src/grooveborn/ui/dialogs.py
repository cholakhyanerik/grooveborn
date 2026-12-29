"""Dialogs: audio settings, export, about, keyboard shortcuts."""

import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
lazy import soundfile as sf

from grooveborn import APP_NAME, REPO_URL, SPONSORS_URL, __version__
from grooveborn.core.devices import PLUGIN
from grooveborn.core.model import safe_file_stem
from grooveborn.i18n import tr
from grooveborn.ui.widgets import draw_logo, plain_label

EXPORT_FORMATS = (  # label key, extension, soundfile format, subtype
    ("fmt.wav16", ".wav", "WAV", "PCM_16"),
    ("fmt.wav24", ".wav", "WAV", "PCM_24"),
    ("fmt.wav32", ".wav", "WAV", "FLOAT"),
    ("fmt.flac16", ".flac", "FLAC", "PCM_16"),
    ("fmt.flac24", ".flac", "FLAC", "PCM_24"),
    ("fmt.ogg", ".ogg", "OGG", "VORBIS"),
)


class AudioSettingsDialog(QDialog):
    def __init__(self, ctx, midi, parent=None) -> None:
        super().__init__(parent)
        from grooveborn.audio.asio import asio_available
        from grooveborn.audio.engine import list_devices

        self.ctx, self.midi = ctx, midi
        self.setWindowTitle(tr("dlg.audio"))
        form = QFormLayout()
        self.out = QComboBox()
        self.out.addItem(tr("label.default"), None)
        for idx, name in list_devices("output"):
            self.out.addItem(name, idx)
        self.inp = QComboBox()
        self.inp.addItem(tr("label.default"), None)
        for idx, name in list_devices("input"):
            self.inp.addItem(name, idx)
        self.sr = QComboBox()
        for v in (44100, 48000, 88200, 96000):
            self.sr.addItem(f"{v} Hz", v)
        self.block = QComboBox()
        for v in (128, 256, 512, 1024, 2048):
            self.block.addItem(f"{v} ({v / ctx.engine.sr * 1000:.1f} ms)", v)
        self.midi_in = QComboBox()
        self.midi_in.addItem(tr("label.none"), -1)
        for i, name in enumerate(midi.devices()):
            self.midi_in.addItem(name, i)
        if not midi.available:
            self.midi_in.setToolTip(tr("tip.midi_unavailable"))
        self.click = QSlider(Qt.Orientation.Horizontal)
        self.click.setRange(0, 100)
        self.click.setValue(int(ctx.engine.metronome_gain * 100))
        s = ctx.settings
        self._select(self.out, s.value("audio/output", None))
        self._select(self.inp, s.value("audio/input", None))
        self._select(self.sr, int(s.value("audio/sr", ctx.engine.sr)))
        self._select(self.block, int(s.value("audio/block", ctx.engine.block)))
        self._select(self.midi_in, int(s.value("midi/input", -1)))
        form.addRow(tr("label.output"), self.out)
        form.addRow(tr("label.input"), self.inp)
        form.addRow(tr("label.sample_rate"), self.sr)
        form.addRow(tr("label.buffer"), self.block)
        form.addRow(tr("label.midi_input"), self.midi_in)
        form.addRow(tr("label.click_volume"), self.click)
        self.asio = QCheckBox(tr("label.asio"))
        self.asio.setToolTip(tr("tip.asio"))
        self.asio.setChecked(str(s.value("audio/asio", "false")).lower() in ("true", "1"))
        if asio_available():
            form.addRow("", self.asio)
        self.status = plain_label(ctx.engine.device_name or ctx.engine.error or "")
        self.status.setObjectName("dim")
        self.status.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.status)
        lay.addWidget(bb)
        self.setMinimumWidth(460)

    @staticmethod
    def _select(combo: QComboBox, value) -> None:
        for i in range(combo.count()):
            d = combo.itemData(i)
            if d == value or (d is not None and value is not None and str(d) == str(value)):
                combo.setCurrentIndex(i)
                return

    def values(self) -> dict:
        return {"output": self.out.currentData(), "input": self.inp.currentData(), "sr": self.sr.currentData(),
                "block": self.block.currentData(), "midi": self.midi_in.currentData(),
                "click": self.click.value() / 100, "asio": self.asio.isChecked()}


class ExportDialog(QDialog):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle(tr("dlg.export"))
        s = ctx.settings
        form = QFormLayout()
        self.fmt = QComboBox()
        for key, *_rest in EXPORT_FORMATS:
            self.fmt.addItem(tr(key))
        self.fmt.setCurrentIndex(int(s.value("export/format", 1)))
        self.sr = QComboBox()
        for v in (44100, 48000, 96000):
            self.sr.addItem(f"{v} Hz", v)
        self.sr.setCurrentIndex(max(0, self.sr.findData(int(s.value("export/sr", 44100)))))
        self.range = QComboBox()
        self.range.addItem(tr("label.range_song"), "song")
        self.range.addItem(tr("label.range_loop"), "loop")
        self.tail = QDoubleSpinBox()
        self.tail.setRange(0, 30)
        self.tail.setValue(2.0)
        self.tail.setSuffix(" s")
        self.normalize = QCheckBox(tr("label.normalize"))
        self.stems = QCheckBox(tr("label.stems"))
        self.path = QLineEdit()
        default_dir = s.value("dirs/export", str(Path.home() / "Music"))
        name = safe_file_stem(ctx.project.name)
        self.path.setText(str(Path(default_dir) / f"{name}{EXPORT_FORMATS[self.fmt.currentIndex()][1]}"))
        browse = QPushButton(tr("btn.browse"))
        browse.clicked.connect(self._browse)
        self.fmt.currentIndexChanged.connect(self._fix_ext)
        row = QHBoxLayout()
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        form.addRow(tr("label.format"), self.fmt)
        form.addRow(tr("label.sample_rate"), self.sr)
        form.addRow(tr("label.range"), self.range)
        form.addRow(tr("label.tail"), self.tail)
        form.addRow("", self.normalize)
        form.addRow("", self.stems)
        form.addRow(tr("label.file"), row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        ok = bb.addButton(tr("btn.export"), QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)
        self.setMinimumWidth(520)

    def _fix_ext(self) -> None:
        p = Path(self.path.text())
        self.path.setText(str(p.with_suffix(EXPORT_FORMATS[self.fmt.currentIndex()][1])))

    def _browse(self) -> None:
        ext = EXPORT_FORMATS[self.fmt.currentIndex()][1]
        path, _ = QFileDialog.getSaveFileName(self, tr("dlg.export"), self.path.text(), f"*{ext}")
        if path:
            self.path.setText(str(Path(path).with_suffix(ext)))

    def values(self) -> dict:
        s = self.ctx.settings
        s.setValue("export/format", self.fmt.currentIndex())
        s.setValue("export/sr", self.sr.currentData())
        s.setValue("dirs/export", str(Path(self.path.text()).parent))
        return {"format": EXPORT_FORMATS[self.fmt.currentIndex()], "sr": self.sr.currentData(),
                "range": self.range.currentData(), "tail": self.tail.value(),
                "normalize": self.normalize.isChecked(), "stems": self.stems.isChecked(),
                "path": self.path.text()}


class RenderWorker(QThread):
    progressed = Signal(int)
    done = Signal(str, list)  # error message ('' = ok), written files

    def __init__(self, project, opts: dict, plugin_lookup=None) -> None:
        """Create on the UI thread: plug-ins for the render are instantiated here."""
        super().__init__()
        from grooveborn.audio.engine import OfflineRenderer
        from grooveborn.audio.samples import SampleStore

        self.project, self.opts = project, opts
        self.cancelled = False
        self.renderer = OfflineRenderer(project, SampleStore(opts["sr"]), opts["sr"], plugin_lookup=plugin_lookup)
        self.finished.connect(self.release)  # queued to the UI thread when run in the background

    def release(self) -> None:
        """Destroy the render engine's plug-ins (UI thread)."""
        if self.renderer is not None:
            self.renderer.close()
            self.renderer = None

    def run(self) -> None:
        try:
            self._run()
        finally:
            if threading.current_thread() is threading.main_thread():  # run() called directly
                self.release()

    def _run(self) -> None:
        o, p = self.opts, self.project
        try:
            if o["range"] == "loop" and p.loop_end > p.loop_start:
                a, b = p.loop_start, p.loop_end
            else:
                a, b = 0.0, max(p.content_end(), p.beats_per_bar())
            jobs, by_itself = [(None, Path(o["path"]))], set()
            if o["stems"]:
                base = Path(o["path"])
                folder = base.with_suffix("")
                folder.mkdir(parents=True, exist_ok=True)
                safe = lambda s: "".join(ch for ch in s if ch.isalnum() or ch in " -_").strip() or "Track"  # noqa: E731
                by_itself = {t.id for t in p.tracks if not t.clips and t.instrument and t.instrument.kind == PLUGIN}
                jobs = [(t.id, folder / f"{i + 1:02d} {safe(t.name)}{base.suffix}")  # with what its buses give back
                        for i, t in enumerate(p.tracks) if t.clips or t.id in by_itself]
            written = []
            _label, ext, fmt, subtype = o["format"]
            for j, (tid, path) in enumerate(jobs):
                def prog(f, j=j):
                    self.progressed.emit(int((j + f) / len(jobs) * 100))
                    return not self.cancelled
                audio = self.renderer.render(a, b, o["tail"], solo_track=tid, master_fx=tid is None, progress=prog)
                if self.cancelled:
                    self.done.emit("cancelled", written)
                    return
                peak = float(np.abs(audio).max(initial=0.0))
                if tid in by_itself and peak < 1e-6:  # it waits for notes and has none
                    continue
                if o["normalize"] and peak > 1e-6:
                    audio = audio * (10 ** (-0.3 / 20) / peak)
                path.parent.mkdir(parents=True, exist_ok=True)
                sf.write(str(path), audio, o["sr"], subtype=subtype, format=fmt)
                written.append(str(path))
            self.done.emit("", written)
        except MemoryError:
            self.done.emit(tr("msg.no_memory"), [])
        except Exception as exc:
            self.done.emit(f"{type(exc).__name__}: {exc}", [])


class AboutDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("menu.about"))
        logo = QLabel()
        pm = QPixmap(96, 96)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_logo(p, 96)
        p.end()
        logo.setPixmap(pm)
        title = QLabel(f"<h2>{APP_NAME}</h2><p>{tr('about.tagline')}</p><p>{tr('label.version')} {__version__}</p>")
        title.setWordWrap(True)
        head = QHBoxLayout()
        head.addWidget(logo)
        head.addWidget(title, 1)
        body = QLabel(tr("about.body"))
        body.setWordWrap(True)
        body.setObjectName("dim")
        credits = QLabel(tr("about.credits"))
        credits.setWordWrap(True)
        credits.setObjectName("dim")
        sponsor = QPushButton("♥ " + tr("menu.support"))
        sponsor.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(SPONSORS_URL)))
        site = QPushButton("GitHub")
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(REPO_URL)))
        close = QPushButton(tr("btn.close"))
        close.clicked.connect(self.accept)
        btns = QHBoxLayout()
        btns.addWidget(sponsor)
        btns.addWidget(site)
        btns.addStretch()
        btns.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addWidget(body)
        lay.addWidget(credits)
        lay.addLayout(btns)
        self.setMinimumWidth(480)


SHORTCUTS = (
    ("Space", "sc.play"), ("Enter", "sc.stop_start"), ("R", "sc.record"), ("L", "sc.loop"),
    ("P", "sc.punch"),
    ("Home", "sc.start"), ("Ctrl+K", "sc.keyboard"), ("Z…M / Q…U", "sc.piano_keys"),
    ("[  ]", "sc.octave"), ("V / B / E / C", "sc.tools"), ("Ctrl+Z / Ctrl+Y", "sc.undo"),
    ("Ctrl+C / X / V", "sc.clipboard"), ("Ctrl+D", "sc.duplicate"), ("Delete", "sc.delete"),
    ("Ctrl+A", "sc.select_all"), ("Ctrl+E", "sc.split"), ("Ctrl+Q", "sc.quantize"),
    ("↑ ↓ / Shift+↑ ↓", "sc.transpose"), ("Ctrl+Wheel", "sc.zoom"), ("Shift+Wheel", "sc.hscroll"),
    ("Alt+Drag", "sc.no_snap"), ("Ctrl+Drag", "sc.copy_drag"), ("Ctrl+S", "sc.save"),
    ("Ctrl+Shift+M", "menu.tempo_lane"),
)


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("menu.shortcuts"))
        table = QTableWidget(len(SHORTCUTS), 2)
        table.setHorizontalHeaderLabels([tr("label.keys"), tr("label.action")])
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for i, (keys, key) in enumerate(SHORTCUTS):
            table.setItem(i, 0, QTableWidgetItem(keys))
            table.setItem(i, 1, QTableWidgetItem(tr(key)))
        table.resizeColumnToContents(0)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(table)
        lay.addWidget(bb)
        self.resize(520, 560)
