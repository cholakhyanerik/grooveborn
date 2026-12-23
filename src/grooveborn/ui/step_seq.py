"""Step sequencer (drum grid) for drum tracks — edits the same pattern notes."""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget

from grooveborn.core.devices import DRUM_PADS
from grooveborn.core.model import INSTRUMENT, MidiClip, Note
from grooveborn.i18n import tr
from grooveborn.ui import theme
from grooveborn.ui.widgets import ElidedLabel

NAME_W = 118
CELL_W = 28
CELL_H = 30
STEP = 0.25
MAX_STEPS = 500_000  # Qt's widgets end at 16.7 million pixels
MAX_BARS = 16  # the length box offers


class StepGrid(QWidget):
    def __init__(self, panel) -> None:
        super().__init__()
        self.panel = panel
        self.ctx = panel.ctx
        self._paint_value: bool | None = None
        self._pressed_pad = -1
        self.setMouseTracking(True)

    def steps(self) -> int:
        t = self.panel.target()
        return min(MAX_STEPS, max(1, int(round(t[2].length / STEP)))) if t else 16

    def sizeHint(self):
        from PySide6.QtCore import QSize

        return QSize(NAME_W + self.steps() * CELL_W + 8, len(DRUM_PADS) * CELL_H + 8)

    def resize_to_content(self) -> None:
        self.setFixedSize(self.sizeHint())
        self.update()

    def _cell(self, pos) -> tuple[int, int] | None:
        row = int((pos.y() - 4) // CELL_H)
        if not 0 <= row < len(DRUM_PADS):
            return None
        if pos.x() < NAME_W:
            return row, -1
        step = int((pos.x() - NAME_W) // CELL_W)
        return (row, step) if 0 <= step < self.steps() else None

    def _find(self, pat, pitch: int, step: int) -> Note | None:
        b = step * STEP
        return next((n for n in pat.notes if n.pitch == pitch and abs(n.start - b) < STEP / 2), None)

    @staticmethod
    def _by_cell(pat) -> dict[tuple[int, int], Note]:
        """(pitch, step) -> the note `_find()` returns for that cell."""
        cells: dict[tuple[int, int], Note] = {}
        for n in pat.notes:
            step = math.floor(n.start / STEP + 0.5)
            if abs(n.start - step * STEP) < STEP / 2:
                cells.setdefault((n.pitch, step), n)
        return cells

    def paintEvent(self, e) -> None:
        """Only the steps on screen: an imported drum track has thousands."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = e.rect()
        p.fillRect(area, QColor(theme.BG))
        t = self.panel.target()
        if not t:
            return
        track, _clip, pat = t
        first = max(0, (area.left() - NAME_W) // CELL_W)
        last = min(self.steps(), (area.right() - NAME_W) // CELL_W + 1)
        notes = self._by_cell(pat)
        col = QColor(track.color)
        playing_step = -1
        eng = self.ctx.engine
        if eng.playing:
            _, clip, _ = t
            beat = eng.beat()
            if clip.start <= beat < clip.end and pat.length > 0:
                playing_step = int(((beat - clip.start + clip.offset) % pat.length) / STEP)
        f = p.font()
        for r, (key, pitch) in enumerate(DRUM_PADS):
            y = 4 + r * CELL_H
            name_rect = QRectF(2, y + 2, NAME_W - 8, CELL_H - 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT if r == self._pressed_pad else theme.BG3))
            p.drawRoundedRect(name_rect, 4, 4)
            p.setPen(QColor("#111" if r == self._pressed_pad else theme.TEXT))
            f.setPointSizeF(8.5)
            p.setFont(f)
            p.drawText(name_rect.adjusted(8, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, tr(key))
            for s in range(first, last):
                x = NAME_W + s * CELL_W
                cell = QRectF(x + 2, y + 3, CELL_W - 4, CELL_H - 6)
                n = notes.get((pitch, s))
                beat_group = (s // 4) % 2 == 0
                base = QColor(theme.BG3 if beat_group else theme.BG2)
                if s == playing_step:
                    base = base.lighter(160)
                p.setPen(Qt.PenStyle.NoPen)
                if n:
                    c = QColor(col)
                    c.setAlphaF(0.35 + 0.65 * n.velocity)
                    p.setBrush(c)
                else:
                    p.setBrush(base)
                p.drawRoundedRect(cell, 4, 4)
        p.setPen(QColor(theme.TEXT_DIM))
        for s in range(first - first % 16, last, 16):
            x = NAME_W + s * CELL_W
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))

    def mousePressEvent(self, e) -> None:
        c = self._cell(e.position())
        t = self.panel.target()
        if not c or not t:
            return
        row, step = c
        track, _clip, pat = t
        pitch = DRUM_PADS[row][1]
        if step < 0:
            self._pressed_pad = row
            self.ctx.engine.note(track.id, True, pitch, 0.9)
            self.update()
            return
        n = self._find(pat, pitch, step)
        self.ctx.doc.begin(tr("undo.steps"))
        if e.button() == Qt.MouseButton.RightButton:
            if n:
                n.velocity = 0.45 if n.velocity > 0.6 else 0.9
            self._paint_value = None
        else:
            self._paint_value = n is None
            self._set(pat, pitch, step, self._paint_value,
                      0.45 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.85)
            if self._paint_value:
                self.ctx.engine.note(track.id, True, pitch, 0.85)
        self.ctx.live_update("content")

    def _set(self, pat, pitch: int, step: int, on: bool, vel: float) -> None:
        n = self._find(pat, pitch, step)
        if on and n is None:
            pat.notes.append(Note(pitch, step * STEP, STEP, vel))
        elif not on and n is not None:
            pat.notes.remove(n)

    def mouseMoveEvent(self, e) -> None:
        if self._paint_value is None:
            return
        c = self._cell(e.position())
        t = self.panel.target()
        if c and t and c[1] >= 0:
            self._set(t[2], DRUM_PADS[c[0]][1], c[1], self._paint_value, 0.85)
            self.ctx.live_update("content")

    def let_go(self) -> None:
        """End a drag without a release."""
        self._paint_value = None
        if self._pressed_pad >= 0:
            self.mouseReleaseEvent(None)

    def mouseReleaseEvent(self, _e) -> None:
        if self._pressed_pad >= 0:
            t = self.panel.target()
            if t:
                self.ctx.engine.note(t[0].id, False, DRUM_PADS[self._pressed_pad][1])
            self._pressed_pad = -1
            self.update()
            return
        self._paint_value = None
        if self.ctx.doc.in_transaction:
            self.ctx.doc.commit("content")


class StepSeqPanel(QWidget):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.title = ElidedLabel()  # track and pattern names come from files
        self.title.setObjectName("dim")
        self.bars = QSpinBox()
        self.bars.setRange(1, MAX_BARS)
        self.bars.setSuffix(" " + tr("unit.bars"))
        self.bars.valueChanged.connect(self._bars_changed)
        self.new_btn = QPushButton(tr("btn.new_pattern"))
        self.new_btn.clicked.connect(self._new_pattern)
        hint = QLabel(tr("hint.steps"))
        hint.setObjectName("dim")
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 4)
        bar.addWidget(self.title, 1)
        bar.addWidget(hint)
        bar.addSpacing(16)
        bar.addWidget(QLabel(tr("label.length")))
        bar.addWidget(self.bars)
        bar.addWidget(self.new_btn)
        self.grid = StepGrid(self)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.grid)
        self.scroll.setWidgetResizable(False)
        self.empty = QLabel(tr("hint.steps_empty"))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("dim")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        top = QWidget()  # its own widget, like the piano roll's: a nested layout would inherit spacing 0
        top.setLayout(bar)
        lay.addWidget(top)
        lay.addWidget(self.scroll, 1)
        lay.addWidget(self.empty, 1)
        ctx.changed.connect(self._on_changed)
        ctx.selectionChanged.connect(self.refresh)
        ctx.clipOpened.connect(lambda _c: self.refresh())
        self.refresh()

    def _on_changed(self, scopes) -> None:
        if "all" in scopes:
            self.grid.let_go()  # another project, or another state of this one: the drag is over
        self.refresh()

    def drum_track(self):
        t = self.ctx.track()
        return t if t and t.kind == INSTRUMENT and t.instrument and t.instrument.kind == "drums" else None

    def target(self):
        tgt = self.ctx.edit_target()
        if tgt and tgt[0].instrument and tgt[0].instrument.kind == "drums":
            track, clip = tgt
        else:
            track = self.drum_track()
            if not track:
                return None
            clip = next((c for c in sorted(track.clips, key=lambda c: c.start) if isinstance(c, MidiClip)), None)
            if not clip:
                return None
        pat = self.ctx.project.patterns.get(clip.pattern_id)
        return (track, clip, pat) if pat else None

    def refresh(self) -> None:
        t = self.target()
        has_drums = t is not None or self.drum_track() is not None
        self.scroll.setVisible(t is not None)
        self.empty.setVisible(t is None)
        self.empty.setText(tr("hint.steps_create") if has_drums else tr("hint.steps_empty"))
        self.new_btn.setEnabled(self.drum_track() is not None or t is not None)
        if t:
            track, _clip, pat = t
            self.title.setText(f"{track.name}  ·  {pat.name}")
            bars = max(1, int(round(pat.length / self.ctx.project.beats_per_bar())))
            self.bars.blockSignals(True)
            self.bars.setMaximum(max(MAX_BARS, bars))  # an imported pattern can be longer: show it, don't cut it
            self.bars.setValue(bars)
            self.bars.blockSignals(False)
            self.grid.resize_to_content()
        else:
            self.title.setText("")

    def tick(self) -> None:
        if self.isVisible() and self.ctx.engine.playing:
            self.grid.update()

    def _bars_changed(self, v: int) -> None:
        t = self.target()
        if not t:
            return
        track, clip, pat = t
        beats = v * self.ctx.project.beats_per_bar()
        with self.ctx.doc.edit(tr("tip.pattern_length"), "content"):
            pat.length = beats
            if self.ctx.project.pattern_users(pat.id) == 1:
                clip.length = beats

    def _new_pattern(self) -> None:
        track = (self.target() or (self.drum_track(),))[0]
        if not track:
            return
        bpb = self.ctx.project.beats_per_bar()
        end = max((self.ctx.project.clip_end(c) for c in track.clips), default=0.0)
        start = -(-end // bpb) * bpb
        clip = self.ctx.doc.add_midi_clip(track.id, start, bpb, name="Beat")
        if clip:
            self.ctx.open_for_edit(clip.id)
