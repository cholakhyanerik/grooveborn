"""Piano roll editor for the pattern behind the opened MIDI clip."""

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from grooveborn.core.document import quantize_notes
from grooveborn.core.model import Note
from grooveborn.core.timeline import note_name, snap, snap_floor
from grooveborn.i18n import tr
from grooveborn.ui import theme
from grooveborn.ui.widgets import ElidedLabel

KEYS_W = 58
RULER_H = 22
VEL_H = 74
KEY_H = 13
BLACK = {1, 3, 6, 8, 10}
LENGTHS = 0.25, 256.0  # bars the length box offers


class PianoRollView(QAbstractScrollArea):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.ppb = 96.0
        self.last_len = 0.25
        self.sel: set[int] = set()
        self._drag: dict | None = None
        self._preview_pitch: int | None = None  # of the note that sounds under the mouse…
        self._preview_track = ""  # …and who plays it: the open clip may be gone when it ends
        self.clipboard: list[Note] = []
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.horizontalScrollBar().valueChanged.connect(self.viewport().update)
        self.verticalScrollBar().valueChanged.connect(self.viewport().update)
        self.verticalScrollBar().setSingleStep(KEY_H)
        self._scrolled_once = False

    # ---- target ------------------------------------------------------------------
    def target(self):
        t = self.ctx.edit_target()
        if not t:
            return None
        track, clip = t
        pat = self.ctx.project.patterns.get(clip.pattern_id)
        return (track, clip, pat) if pat else None

    def notes(self) -> list[Note]:
        t = self.target()
        return t[2].notes if t else []

    def selected(self) -> list[Note]:
        return [n for n in self.notes() if id(n) in self.sel]

    def refresh(self) -> None:
        t = self.target()
        L = t[2].length if t else 4.0
        vw = max(1, self.viewport().width() - KEYS_W)
        self.horizontalScrollBar().setRange(0, max(0, int((L + 4) * self.ppb - vw)))
        self.horizontalScrollBar().setPageStep(vw)
        vh = max(1, self.viewport().height() - RULER_H - VEL_H)
        self.verticalScrollBar().setRange(0, max(0, 128 * KEY_H - vh))
        self.verticalScrollBar().setPageStep(vh)
        if t and not self._scrolled_once:
            self.center_on_notes()
        self.viewport().update()

    def center_on_notes(self) -> None:
        ns = self.notes()
        mid = (sum(n.pitch for n in ns) / len(ns)) if ns else 60
        vh = self.viewport().height() - RULER_H - VEL_H
        self.verticalScrollBar().setValue(int((127 - mid) * KEY_H - vh / 2))
        self.horizontalScrollBar().setValue(0)
        self._scrolled_once = True

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.refresh()

    # ---- coordinates ---------------------------------------------------------------
    def bx(self, beat: float) -> float:
        return KEYS_W + beat * self.ppb - self.horizontalScrollBar().value()

    def xb(self, x: float) -> float:
        return (x - KEYS_W + self.horizontalScrollBar().value()) / self.ppb

    def py(self, pitch: int) -> float:
        return RULER_H + (127 - pitch) * KEY_H - self.verticalScrollBar().value()

    def yp(self, y: float) -> int:
        return max(0, min(127, 127 - int((y - RULER_H + self.verticalScrollBar().value()) // KEY_H)))

    def grid(self) -> float:
        return self.ctx.snap or 0.25

    def note_rect(self, n: Note) -> QRectF:
        return QRectF(self.bx(n.start), self.py(n.pitch) + 1, max(3.0, n.length * self.ppb - 1), KEY_H - 2)

    def hit(self, pos) -> tuple[Note, str] | None:
        beat, pitch, least = self.xb(pos.x()), self.yp(pos.y()), 4 / self.ppb  # notes are at least 3 pixels wide
        for n in reversed(self.notes()):
            if n.pitch == pitch and n.start <= beat <= n.start + max(n.length, least):
                r = self.note_rect(n)
                if r.contains(pos):
                    return n, "right" if r.right() - pos.x() < min(6, r.width() / 3) else ""
        return None

    def vel_area(self) -> QRectF:
        h = self.viewport().height()
        return QRectF(KEYS_W, h - VEL_H, self.viewport().width() - KEYS_W, VEL_H)

    # ---- paint --------------------------------------------------------------------------
    def paintEvent(self, _e) -> None:
        p = QPainter(self.viewport())
        vw, vh = self.viewport().width(), self.viewport().height()
        p.fillRect(0, 0, vw, vh, QColor(theme.BG))
        t = self.target()
        if not t:
            return
        track, clip, pat = t
        grid_bottom = vh - VEL_H
        p.setClipRect(QRect(KEYS_W, RULER_H, vw - KEYS_W, grid_bottom - RULER_H))
        lo, hi = self.yp(grid_bottom), self.yp(RULER_H)
        for pitch in range(lo, hi + 1):
            y = self.py(pitch)
            if pitch % 12 in BLACK:
                p.fillRect(QRectF(KEYS_W, y, vw, KEY_H), QColor(theme.BG2))
            if pitch % 12 == 0:
                p.setPen(QColor(theme.LINE))
                p.drawLine(QPointF(KEYS_W, y + KEY_H), QPointF(vw, y + KEY_H))
        g = self.grid()
        bpb = self.ctx.project.beats_per_bar()
        b0, b1 = max(0.0, self.xb(KEYS_W)), self.xb(vw)
        k = int(b0 / g)
        while k * g <= b1:
            b = k * g
            x = self.bx(b)
            if abs(b / bpb - round(b / bpb)) < 1e-6:
                p.setPen(QColor("#4a5163"))
            elif abs(b - round(b)) < 1e-6:
                p.setPen(QColor(theme.LINE))
            else:
                p.setPen(QColor(32, 36, 44))
            if g * self.ppb >= 6 or abs(b - round(b)) < 1e-6:
                p.drawLine(QPointF(x, RULER_H), QPointF(x, grid_bottom))
            k += 1
        xe = self.bx(pat.length)
        p.fillRect(QRectF(xe, RULER_H, vw, grid_bottom), QColor(0, 0, 0, 90))
        col = QColor(track.color)
        first = self.xb(KEYS_W - 4)  # notes are at least 3 pixels wide
        for n in pat.notes:
            if n.start > b1 or n.start + n.length < first or not lo <= n.pitch <= hi:
                continue
            r = self.note_rect(n)
            c = QColor(col)
            c.setAlphaF(0.45 + 0.55 * n.velocity)
            p.setPen(QPen(QColor("#ffffff") if id(n) in self.sel else c.darker(170), 1.2))
            p.setBrush(c)
            p.drawRoundedRect(r, 2, 2)
            if r.width() > 26 and self.ppb > 40:
                p.setPen(QColor("#111111"))
                f = p.font()
                f.setPointSizeF(7)
                p.setFont(f)
                p.drawText(r.adjusted(3, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, note_name(n.pitch))
        d = self._drag
        if d and d["mode"] == "rubber":
            p.setPen(QPen(QColor(theme.ACCENT), 1, Qt.PenStyle.DashLine))
            p.setBrush(QColor(255, 122, 61, 30))
            p.drawRect(QRectF(d["p0"], d["p1"]).normalized())
        eng = self.ctx.engine
        if eng.playing:
            beat = eng.beat()
            if clip.start <= beat < clip.end and pat.length > 0:
                pb = (beat - clip.start + clip.offset) % pat.length
                p.setPen(QPen(QColor(theme.TEXT), 1))
                x = self.bx(pb)
                p.drawLine(QPointF(x, RULER_H), QPointF(x, grid_bottom))
        p.setClipping(False)
        self._paint_keys(p, lo, hi, grid_bottom)
        self._paint_ruler(p, vw, bpb, b0, b1, pat.length)
        self._paint_velocity(p, pat, col, vw, vh)

    def _paint_keys(self, p: QPainter, lo: int, hi: int, bottom: float) -> None:
        p.setClipRect(QRect(0, RULER_H, KEYS_W, int(bottom - RULER_H)))
        f = p.font()
        f.setPointSizeF(7)
        p.setFont(f)
        for pitch in range(lo, hi + 1):
            y = self.py(pitch)
            black = pitch % 12 in BLACK
            pressed = pitch == self._preview_pitch
            p.fillRect(QRectF(0, y, KEYS_W, KEY_H),
                       QColor(theme.ACCENT if pressed else ("#2a2e37" if black else "#c9ced8")))
            p.setPen(QColor(theme.BG))
            p.drawLine(QPointF(0, y + KEY_H), QPointF(KEYS_W, y + KEY_H))
            if pitch % 12 == 0:
                p.setPen(QColor("#222"))
                p.drawText(QRectF(2, y, KEYS_W - 6, KEY_H), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           note_name(pitch))
        p.setClipping(False)

    def _paint_ruler(self, p: QPainter, vw: int, bpb: float, b0: float, b1: float, length: float) -> None:
        p.fillRect(QRect(0, 0, vw, RULER_H), QColor(theme.BG2))
        f = p.font()
        f.setPointSizeF(8)
        p.setFont(f)
        bar = int(b0 // bpb)
        while bar * bpb <= b1:
            x = self.bx(bar * bpb)
            if x >= KEYS_W:
                p.setPen(QColor(theme.TEXT_DIM))
                p.drawLine(QPointF(x, 10), QPointF(x, RULER_H))
                p.drawText(QPointF(x + 3, RULER_H - 5), str(bar + 1))
            bar += 1
        xe = self.bx(length)
        if xe >= KEYS_W:
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.drawLine(QPointF(xe, 0), QPointF(xe, RULER_H))
        p.fillRect(QRect(0, 0, KEYS_W, RULER_H), QColor(theme.BG2))
        p.setPen(QColor(theme.LINE))
        p.drawLine(0, RULER_H - 1, vw, RULER_H - 1)

    def _paint_velocity(self, p: QPainter, pat, col: QColor, vw: int, vh: int) -> None:
        a = self.vel_area()
        p.fillRect(QRectF(0, a.top(), vw, VEL_H), QColor(theme.BG2))
        p.setPen(QColor(theme.LINE))
        p.drawLine(QPointF(0, a.top()), QPointF(vw, a.top()))
        p.setPen(QColor(theme.TEXT_DIM))
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        label = p.fontMetrics().elidedText(tr("label.velocity"), Qt.TextElideMode.ElideRight, KEYS_W - 6)
        p.drawText(QRectF(4, a.top() + 2, KEYS_W - 6, 14), label)
        p.setClipRect(a.toRect())
        first, last = self.xb(KEYS_W - 4), self.xb(vw)
        for n in pat.notes:
            if not first <= n.start <= last:
                continue
            x = self.bx(n.start)
            h = (VEL_H - 10) * n.velocity
            c = QColor("#ffffff") if id(n) in self.sel else col
            p.setPen(QPen(c, 2))
            p.drawLine(QPointF(x + 1, a.bottom() - 2), QPointF(x + 1, a.bottom() - 2 - h))
            p.setBrush(c)
            p.drawEllipse(QPointF(x + 1, a.bottom() - 2 - h), 2.5, 2.5)
        p.setClipping(False)

    # ---- mouse ------------------------------------------------------------------------------
    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            ax = e.position().x()
            beat = self.xb(ax)
            self.ppb = max(12.0, min(800.0, self.ppb * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)))
            self.refresh()
            self.horizontalScrollBar().setValue(int(beat * self.ppb - (ax - KEYS_W)))
        elif e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - e.angleDelta().y())
        else:
            super().wheelEvent(e)

    def _preview(self, pitch: int | None) -> None:
        if self._preview_pitch is not None:
            self.ctx.engine.note(self._preview_track, False, self._preview_pitch)
        t = self.target()
        self._preview_track, self._preview_pitch = (t[0].id, pitch) if t else ("", None)
        if self._preview_pitch is not None:
            self.ctx.engine.note(self._preview_track, True, self._preview_pitch, 0.8)
        self.viewport().update()

    def let_go(self) -> None:
        """End a drag without a release, and the note under the mouse."""
        self._drag = None
        if self._preview_pitch is not None:
            self._preview(None)

    def mousePressEvent(self, e) -> None:
        self.setFocus()
        t = self.target()
        if not t:
            return
        pos = e.position()
        doc = self.ctx.doc
        if pos.y() < RULER_H:
            return
        if pos.x() < KEYS_W:
            if pos.y() < self.vel_area().top():
                self._preview(self.yp(pos.y()))
                self._drag = {"mode": "keys"}
            return
        if self.vel_area().contains(pos):
            doc.begin(tr("undo.velocity"))
            self._drag = {"mode": "velocity"}
            self._set_velocity(pos)
            return
        ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        hit = self.hit(pos)
        if e.button() == Qt.MouseButton.RightButton:
            doc.begin(tr("undo.delete_notes"))
            self._drag = {"mode": "erase"}
            self._erase(pos)
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if hit:
            n, edge = hit
            if id(n) not in self.sel:
                self.sel = (self.sel | {id(n)}) if ctrl or e.modifiers() & Qt.KeyboardModifier.ShiftModifier else {id(n)}
            doc.begin(tr("undo.edit_notes"))
            sel = self.selected()
            self._drag = {"mode": "resize" if edge else "move", "b0": self.xb(pos.x()), "p0": self.yp(pos.y()),
                          "orig": {id(x): (x.start, x.pitch, x.length) for x in sel}, "anchor": n,
                          "copy": ctrl and not edge, "copied": False}
            if not edge:
                self._preview(n.pitch)
            self.last_len = n.length
            self.viewport().update()
            return
        if ctrl:
            self._drag = {"mode": "rubber", "p0": pos, "p1": pos, "base": set(self.sel)}
            return
        start = snap_floor(self.xb(pos.x()), self.grid())
        pitch = self.yp(pos.y())
        doc.begin(tr("undo.add_note"))
        n = Note(pitch, max(0.0, start), self.last_len, 0.8)
        t[2].notes.append(n)
        self.sel = {id(n)}
        self._preview(pitch)
        self._drag = {"mode": "resize", "b0": self.xb(pos.x()), "p0": pitch,
                      "orig": {id(n): (n.start, n.pitch, n.length)}, "anchor": n, "new": True}
        self.ctx.live_update("content")

    def mouseMoveEvent(self, e) -> None:
        d = self._drag
        pos = e.position()
        if d is None:
            hit = self.hit(pos)
            self.viewport().setCursor(Qt.CursorShape.SizeHorCursor if hit and hit[1] else
                                      Qt.CursorShape.ArrowCursor)
            return
        mode = d["mode"]
        if mode == "keys":
            p_ = self.yp(pos.y())
            if p_ != self._preview_pitch:
                self._preview(p_)
            return
        if mode == "velocity":
            self._set_velocity(pos)
            return
        if mode == "erase":
            self._erase(pos)
            return
        if mode == "rubber":
            d["p1"] = pos
            rect = QRectF(d["p0"], pos).normalized()
            self.sel = set(d["base"]) | {id(n) for n in self.notes() if self.note_rect(n).intersects(rect)}
            self.viewport().update()
            return
        g = self.grid()
        free = bool(e.modifiers() & Qt.KeyboardModifier.AltModifier) or not self.ctx.snap
        anchor = d["anchor"]
        a_start, a_pitch, a_len = d["orig"][id(anchor)]
        if mode == "resize":
            end = self.xb(pos.x())
            end = end if free else snap(end, g)
            delta = max(g if not free else 0.01, end - a_start) - a_len
            for n in self.selected():
                o = d["orig"].get(id(n))
                if o:
                    n.length = max(0.01 if free else g, o[2] + delta)
            self.last_len = anchor.length
        else:
            if d.get("copy") and not d.get("copied"):
                for n in self.selected():  # none if a shortcut deleted the track
                    self.target()[2].notes.append(Note(n.pitch, n.start, n.length, n.velocity))
                d["copied"] = True
            db = self.xb(pos.x()) - d["b0"]
            new_anchor = a_start + db if free else snap(a_start + db, g)
            db = new_anchor - a_start
            dp = self.yp(pos.y()) - d["p0"]
            min_start = min(o[0] for o in d["orig"].values())
            db = max(db, -min_start)
            for n in self.selected():
                o = d["orig"].get(id(n))
                if o:
                    n.start = o[0] + db
                    n.pitch = max(0, min(127, o[1] + dp))
            if anchor.pitch != self._preview_pitch:
                self._preview(anchor.pitch)
        self.ctx.live_update("content")

    def mouseReleaseEvent(self, _e) -> None:
        d, self._drag = self._drag, None
        self._preview(None)
        if d and d["mode"] in ("move", "resize", "velocity", "erase") and self.ctx.doc.in_transaction:
            self.ctx.doc.commit("content")
        self.viewport().update()

    def mouseDoubleClickEvent(self, e) -> None:
        hit = self.hit(e.position())
        if hit:
            t = self.target()
            with self.ctx.doc.edit(tr("undo.delete_notes"), "content"):
                t[2].notes = [n for n in t[2].notes if n is not hit[0]]

    def _erase(self, pos) -> None:
        hit = self.hit(pos)
        if hit:
            t = self.target()
            t[2].notes = [n for n in t[2].notes if n is not hit[0]]
            self.ctx.live_update("content")

    def _set_velocity(self, pos) -> None:
        a = self.vel_area()
        v = max(0.02, min(1.0, (a.bottom() - 2 - pos.y()) / (VEL_H - 10)))
        cands = [n for n in self.notes() if abs(self.bx(n.start) - pos.x()) < max(4.0, n.length * self.ppb / 2)
                 and self.bx(n.start) <= pos.x() + 4]
        if self.sel:
            sel_c = [n for n in cands if id(n) in self.sel]
            cands = sel_c or cands
        for n in cands:
            n.velocity = round(v, 3)
        if cands:
            self.ctx.live_update("content")

    # ---- commands -------------------------------------------------------------------------------
    def delete_selection(self) -> None:
        t = self.target()
        if not t or not self.sel:
            return
        with self.ctx.doc.edit(tr("undo.delete_notes"), "content"):
            t[2].notes = [n for n in t[2].notes if id(n) not in self.sel]
        self.sel.clear()

    def select_all(self) -> None:
        self.sel = {id(n) for n in self.notes()}
        self.viewport().update()

    def duplicate_selection(self) -> None:
        t = self.target()
        sel = self.selected()
        if not t or not sel:
            return
        span = max(n.end for n in sel) - min(n.start for n in sel)
        span = max(self.grid(), snap(span, self.grid()) if span > 0 else self.grid())
        with self.ctx.doc.edit(tr("menu.duplicate"), "content"):
            new = [Note(n.pitch, n.start + span, n.length, n.velocity) for n in sel]
            t[2].notes += new
            if max(n.end for n in new) > t[2].length:
                t[2].length = snap(max(n.end for n in new) + 0.499 * self.ctx.project.beats_per_bar(),
                                   self.ctx.project.beats_per_bar())
        self.sel = {id(n) for n in new}

    def transpose(self, semis: int) -> None:
        sel = self.selected()
        if not sel:
            return
        with self.ctx.doc.edit(tr("undo.edit_notes"), "content"):
            for n in sel:
                n.pitch = max(0, min(127, n.pitch + semis))

    def nudge(self, beats: float) -> None:
        sel = self.selected()
        if not sel:
            return
        with self.ctx.doc.edit(tr("undo.edit_notes"), "content"):
            for n in sel:
                n.start = max(0.0, n.start + beats)

    def quantize(self) -> None:
        t = self.target()
        if not t:
            return
        targets = self.selected() or t[2].notes
        with self.ctx.doc.edit(tr("menu.quantize"), "content"):
            quantize_notes(targets, self.grid())

    def copy(self) -> None:
        self.clipboard = [Note(n.pitch, n.start, n.length, n.velocity) for n in self.selected()]

    def cut(self) -> None:
        self.copy()
        self.delete_selection()

    def paste(self) -> None:
        t = self.target()
        if not t or not self.clipboard:
            return
        base = min(n.start for n in self.clipboard)
        eng = self.ctx.engine
        _, clip, pat = t
        at = snap_floor(max(0.0, (eng.beat() - clip.start + clip.offset)) % max(pat.length, 1e-6), self.grid())
        with self.ctx.doc.edit(tr("menu.paste"), "content"):
            new = [Note(n.pitch, at + n.start - base, n.length, n.velocity) for n in self.clipboard]
            pat.notes += new
        self.sel = {id(n) for n in new}

    def keyPressEvent(self, e) -> None:
        k, mods = e.key(), e.modifiers()
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selection()
        elif k == Qt.Key.Key_Up:
            self.transpose(12 if shift else 1)
        elif k == Qt.Key.Key_Down:
            self.transpose(-12 if shift else -1)
        elif k == Qt.Key.Key_Left:
            self.nudge(-self.grid())
        elif k == Qt.Key.Key_Right:
            self.nudge(self.grid())
        else:
            super().keyPressEvent(e)


class PianoRollPanel(QWidget):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.view = PianoRollView(ctx)
        self.title = ElidedLabel()  # track and pattern names come from files
        self.title.setObjectName("dim")
        self.length = QDoubleSpinBox()
        self.length.setRange(*LENGTHS)
        self._shown_length = self.length.value()
        self.length.setDecimals(2)
        self.length.setSingleStep(1)
        self.length.setSuffix(" " + tr("unit.bars"))
        self.length.setToolTip(tr("tip.pattern_length"))
        self.length.editingFinished.connect(self._length_changed)
        q = QPushButton(tr("menu.quantize"))
        q.setToolTip(tr("tip.quantize"))
        q.clicked.connect(self.view.quantize)
        self.unique = QPushButton(tr("menu.make_unique"))
        self.unique.clicked.connect(self._make_unique)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 4)
        bar.addWidget(self.title, 1)
        bar.addWidget(QLabel(tr("label.length")))
        bar.addWidget(self.length)
        bar.addWidget(q)
        bar.addWidget(self.unique)
        top = QWidget()
        top.setLayout(bar)
        self.empty = QLabel(tr("hint.open_clip"))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("dim")
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(top)
        lay.addWidget(self.view, 1)
        self.stack = QStackedLayout(self)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(holder)
        ctx.changed.connect(self._on_changed)
        ctx.clipOpened.connect(self._on_open)
        self._on_changed({"all"})

    def _on_open(self, _cid: str) -> None:
        self.view.sel.clear()
        self.view._scrolled_once = False
        self._on_changed({"all"})

    def _on_changed(self, scopes) -> None:
        if "all" in scopes:
            self.view.let_go()  # another project, or another state of this one: the notes that were held are gone
        t = self.view.target()
        self.stack.setCurrentIndex(1 if t else 0)
        if not t:
            return
        track, clip, pat = t
        users = self.ctx.project.pattern_users(pat.id)
        self.title.setText(f"{track.name}  ·  {pat.name}" + (f"  ·  {tr('label.linked', n=users)}" if users > 1 else ""))
        self.unique.setVisible(users > 1)
        if "all" in scopes or not self.length.hasFocus():
            bars = pat.length / self.ctx.project.beats_per_bar()
            self.length.blockSignals(True)
            self.length.setRange(min(LENGTHS[0], bars), max(LENGTHS[1], bars))  # imported patterns can be longer
            self.length.setValue(bars)
            self.length.blockSignals(False)
            self._shown_length = self.length.value()
        self.view.refresh()

    def _length_changed(self) -> None:
        t = self.view.target()
        if not t or self.length.value() == self._shown_length:  # the box only shows two decimals: leaving it is no edit
            return
        beats = self.length.value() * self.ctx.project.beats_per_bar()
        if abs(beats - t[2].length) > 1e-6:
            with self.ctx.doc.edit(tr("tip.pattern_length"), "content"):
                t[2].length = beats
                if abs(t[1].length - t[2].length) > 1e-6 and self.ctx.project.pattern_users(t[2].id) == 1:
                    t[1].length = beats

    def _make_unique(self) -> None:
        if self.ctx.open_clip:
            self.ctx.doc.make_unique(self.ctx.open_clip)
