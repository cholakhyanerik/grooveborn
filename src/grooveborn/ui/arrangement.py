"""Arrangement view: track headers, ruler, clips, automation lanes.

A single QAbstractScrollArea painted by hand (fast: only visible items are
drawn, waveforms come from pre-computed peak envelopes).
"""

import math
import os
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from operator import itemgetter

import numpy as np
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractScrollArea, QColorDialog, QInputDialog, QMenu

from grooveborn.core.devices import INSTRUMENT_KINDS, ParamSpec, automatable_params, device_spec, format_value
from grooveborn.core.model import (
    AUDIO,
    INSTRUMENT,
    MAX_NAME,
    TRACK_COLORS,
    AudioClip,
    AutomationLane,
    Device,
    MidiClip,
    Pattern,
    Sample,
    Track,
    new_id,
)
from grooveborn.core.tempo import MAX_BPM, MIN_BPM, TempoMap
from grooveborn.core.timeline import clip_notes, loops, snap, snap_floor
from grooveborn.i18n import tr
from grooveborn.ui import theme
from grooveborn.ui.widgets import context_menu, elided, no_mnemonic, plain_tip

HEADER_W = 214
RULER_H = 26
TRACK_H = 62
LANE_H = 46
TEMPO_H = 54
EDGE = 6

VOLUME_SPEC = ParamSpec("volume", "p.volume", -60.0, 6.0, 0.0, "dB")
PAN_SPEC = ParamSpec("pan", "p.pan", -1.0, 1.0, 0.0)
AUDIO_EXT = (".wav", ".flac", ".ogg", ".mp3", ".aif", ".aiff", ".opus")
MIDI_EXT = (".mid", ".midi")
HEADER_TEXT_X = 14  # after the colour bar
HEADER_METER_W = 16  # the level meter at the right edge, with a gap before it
KIND_SHARE = 0.45  # at most this much of the first row for the type label (a plug-in's name can be long)
QT_MAX = 2**31 - 1  # Qt's scroll bars count pixels in 32 bits
MAX_LAYERS = 8  # clips on top of each other that are painted: nothing shows through more


def header_labels(name: str, kind: str, name_fm: QFontMetrics, kind_fm: QFontMetrics) -> tuple[str, str]:
    """Track name and type label, elided so they share the header's first row without touching."""
    room = HEADER_W - HEADER_TEXT_X - HEADER_METER_W
    kind = elided(kind_fm, kind, room * KIND_SHARE)
    return elided(name_fm, name, room - kind_fm.horizontalAdvance(kind) - 8), kind


def lane_spec(track: Track, target: str) -> tuple[ParamSpec, str]:
    """ParamSpec and display name for an automation target."""
    if target == "volume":
        return VOLUME_SPEC, tr("p.volume")
    if target == "pan":
        return PAN_SPEC, tr("p.pan")
    if target.startswith("dev:"):
        _, did, pid = target.split(":", 2)
        d = track.device(did)
        ds = device_spec(d) if d else None
        if ds:
            spec = ds.param(pid)
            if spec:
                return spec, f"{tr(ds.label)} · {tr(spec.label)}"
    return VOLUME_SPEC, target


@dataclass(slots=True)
class Row:
    track: Track
    y: int
    h: int
    lane: AutomationLane | None = None


class ArrangementView(QAbstractScrollArea):
    filesDropped = Signal(list, str, float)  # paths, track id ('' = new), beat
    focused = Signal()
    tempoLaneToggled = Signal(bool)

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.ppb = 22.0  # pixels per beat
        self.rows: list[Row] = []
        self._drag: dict | None = None
        self._hover_edge = ""
        self.levels: dict[str, tuple[float, float]] = {}
        self._pitches: dict[str, tuple[int, int]] = {}  # pattern id -> lowest and highest pitch, for one repaint
        self.show_tempo = False
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.horizontalScrollBar().setSingleStep(20)
        self.verticalScrollBar().setSingleStep(20)
        self.horizontalScrollBar().valueChanged.connect(self.viewport().update)
        self.verticalScrollBar().valueChanged.connect(self.viewport().update)
        ctx.changed.connect(self._on_changed)
        ctx.selectionChanged.connect(self.viewport().update)
        self.relayout()

    # ---- geometry ----------------------------------------------------------------
    @property
    def project(self):
        return self.ctx.doc.project

    @property
    def top(self) -> int:
        """y where the track area starts (below the ruler and the optional tempo lane)."""
        return RULER_H + (TEMPO_H if self.show_tempo else 0)

    def set_tempo_visible(self, on: bool) -> None:
        self.show_tempo = bool(on)
        self._update_scrollbars()
        self.viewport().update()

    def relayout(self) -> None:
        rows, y = [], 0
        for t in self.project.tracks:
            rows.append(Row(t, y, TRACK_H))
            y += TRACK_H
            for lane in t.automation:
                if lane.visible:
                    rows.append(Row(t, y, LANE_H, lane))
                    y += LANE_H
        self.rows = rows
        self._content_h = y + TRACK_H
        self._update_scrollbars()
        self.viewport().update()

    def _update_scrollbars(self) -> None:
        bpb = self.project.beats_per_bar()
        beats = max(self.project.content_end(), self.project.loop_end, 64 * bpb / 4) + 16 * bpb
        vw = max(1, self.viewport().width() - HEADER_W)
        self.horizontalScrollBar().setRange(0, max(0, int(min(beats * self.ppb, QT_MAX) - vw)))
        self.horizontalScrollBar().setPageStep(vw)
        vh = max(1, self.viewport().height() - self.top)
        self.verticalScrollBar().setRange(0, max(0, self._content_h - vh))
        self.verticalScrollBar().setPageStep(vh)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._update_scrollbars()

    def bx(self, beat: float) -> float:
        return HEADER_W + beat * self.ppb - self.horizontalScrollBar().value()

    def xb(self, x: float) -> float:
        return (x - HEADER_W + self.horizontalScrollBar().value()) / self.ppb

    def ry(self, row: Row) -> int:
        return self.top + row.y - self.verticalScrollBar().value()

    def row_at(self, y: float) -> Row | None:
        cy = y - self.top + self.verticalScrollBar().value()
        for r in self.rows:
            if r.y <= cy < r.y + r.h:
                return r
        return None

    def snapv(self, beat: float) -> float:
        return snap(beat, self.ctx.snap)

    def clip_rect(self, row: Row, clip, end: float | None = None) -> QRectF:
        """Where the clip is drawn; `end` is its last beat if `Project.clip_ends()` already found it."""
        x0 = self.bx(clip.start)
        x1 = self.bx(self.project.clip_end(clip) if end is None else end)
        return QRectF(x0, self.ry(row) + 2, max(3.0, x1 - x0), row.h - 4)

    def _reaching(self, row: Row, x0: float, x1: float, tm: TempoMap) -> list:
        """The row's clips that may touch x0…x1. A guess on the safe side, before the tempo map gives their real ends:
        most clips of a song are out of sight."""
        first, last = self.xb(x0 - 4), self.xb(x1 + 1)  # clips are at least 3 pixels wide
        fastest = tm.bpm if tm.constant else MAX_BPM
        return [c for c in row.track.clips if c.start <= last and (
            c.start >= first or first <= c.start + (c.length if isinstance(c, MidiClip) else c.duration / 60.0 * (
                c.source_bpm if c.warped else fastest)))]

    def _placed(self, row: Row, x0: float, x1: float) -> list[tuple]:
        """(clip, rectangle) of the row's clips that may touch x0…x1."""
        near = self._reaching(row, x0, x1, self.project.tempo_map())
        return [(c, self.clip_rect(row, c, end)) for c, end in zip(near, self.project.clip_ends(near), strict=True)]

    def hit_clip(self, pos) -> tuple[Row, object, str] | None:
        r = self.row_at(pos.y())
        if r is None or r.lane is not None or pos.x() < HEADER_W:
            return None
        for c, rect in reversed(self._placed(r, pos.x(), pos.x())):
            if rect.contains(pos):
                edge = ""
                if rect.width() > 3 * EDGE:
                    if pos.x() - rect.left() < EDGE:
                        edge = "left"
                    elif rect.right() - pos.x() < EDGE:
                        edge = "right"
                return r, c, edge
        return None

    def ensure_visible(self, beat: float) -> None:
        x = self.bx(beat)
        if x < HEADER_W or x > self.viewport().width() - 40:
            self.horizontalScrollBar().setValue(int(max(0, beat * self.ppb - (self.viewport().width() - HEADER_W) * 0.2)))

    def zoom(self, factor: float, anchor_x: float | None = None) -> None:
        ax = anchor_x if anchor_x is not None else HEADER_W + (self.viewport().width() - HEADER_W) / 2
        beat = self.xb(ax)
        self.ppb = max(1.5, min(400.0, self.ppb * factor))
        self._update_scrollbars()
        self.horizontalScrollBar().setValue(int(beat * self.ppb - (ax - HEADER_W)))
        self.viewport().update()

    def zoom_to_fit(self) -> None:
        end = max(self.project.content_end(), self.project.beats_per_bar() * 4)
        self.ppb = max(1.5, min(400.0, (self.viewport().width() - HEADER_W - 30) / end))
        self._update_scrollbars()
        self.horizontalScrollBar().setValue(0)

    # ---- change handling ----------------------------------------------------------------
    def _on_changed(self, scopes) -> None:
        if "all" in scopes:
            self._drag = None  # another project, or another state of this one: what was held is gone
        if scopes & {"all", "structure", "content", "transport"}:
            self.relayout()
        else:
            self.viewport().update()

    def let_go(self) -> None:
        """End a drag without a release. Files that are dragged in from outside never had a button here."""
        if self._drag is not None and self._drag["mode"] != "drop":
            self._drag = None
            self.viewport().update()

    def update_playhead(self, beat: float, follow: bool) -> None:
        if follow:
            x = self.bx(beat)
            if x > self.viewport().width() - 30 or x < HEADER_W:
                self.horizontalScrollBar().setValue(int(max(0, beat * self.ppb - 20)))
        self.viewport().update()

    # ---- painting ---------------------------------------------------------------------------
    def paintEvent(self, e) -> None:
        p = QPainter(self.viewport())
        vw, vh = self.viewport().width(), self.viewport().height()
        p.fillRect(0, 0, vw, vh, QColor(theme.BG))
        proj = self.project
        bpb = proj.beats_per_bar()
        b0, b1 = max(0.0, self.xb(HEADER_W)), self.xb(vw)
        p.setClipRect(QRect(HEADER_W, self.top, vw - HEADER_W, vh - self.top))
        self._paint_grid(p, b0, b1, bpb, vh)
        sel_track = self.ctx.selected_track
        tm, uses = proj.tempo_map(), proj.pattern_uses()
        recorded, take = frozenset().union(*self.ctx.engine.recorded_tracks), self.ctx.engine.growing_take()
        self._pitches.clear()
        for r in self.rows:
            y = self.ry(r)
            if y > vh or y + r.h < self.top:
                continue
            if r.lane is None:
                if r.track.id == sel_track:
                    p.fillRect(QRectF(HEADER_W, y, vw, r.h), QColor(255, 255, 255, 8))
                p.setPen(QColor(theme.LINE))
                p.drawLine(HEADER_W, y + r.h - 1, vw, y + r.h - 1)
                for c, rect in self._on_top([x for x in self._placed(r, HEADER_W, vw) if x[1].right() >= HEADER_W], vw):
                    self._paint_clip(p, r, c, rect, tm, isinstance(c, MidiClip) and uses[c.pattern_id] > 1)
                if r.track.id in recorded:
                    for tracks, first, last in take:
                        if r.track.id in tracks:
                            self._paint_take(p, y, first, last)
                elif r.track.kind == AUDIO and not r.track.clips:
                    self._paint_hint(p, y, vw)
            else:
                self._paint_lane(p, r, y, vw)
        if self.ctx.punch or proj.loop_enabled:
            x0, x1 = self.bx(proj.loop_start), self.bx(proj.loop_end)
            shade = QColor(theme.REC if self.ctx.punch else theme.ACCENT2)
            shade.setAlpha(18 if self.ctx.punch else 10)
            p.fillRect(QRectF(x0, self.top, x1 - x0, vh), shade)
        d = self._drag
        if d and d["mode"] == "rubber":
            p.setPen(QPen(QColor(theme.ACCENT), 1, Qt.PenStyle.DashLine))
            p.setBrush(QColor(255, 122, 61, 30))
            p.drawRect(QRectF(d["p0"], d["p1"]).normalized())
        if d and d["mode"] == "drop":
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.drawLine(QPointF(d["x"], self.top), QPointF(d["x"], vh))
        px = self.bx(self.ctx.engine.beat())
        p.setPen(QPen(QColor(theme.TEXT), 1))
        p.drawLine(QPointF(px, self.top), QPointF(px, vh))
        p.setClipping(False)
        self._paint_headers(p, vh)
        if self.show_tempo:
            self._paint_tempo(p, vw, px)
        self._paint_ruler(p, b0, b1, bpb, vw, px)

    def _paint_take(self, p: QPainter, y: int, first: float, last: float) -> None:
        """What is being recorded grows with the playhead."""
        fill = QColor(theme.REC)
        fill.setAlpha(90)
        p.setPen(QPen(QColor(theme.REC), 1.2))
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(self.bx(first), y + 2, (last - first) * self.ppb, TRACK_H - 4), 4, 4)

    @staticmethod
    def _paint_hint(p: QPainter, y: int, vw: int) -> None:
        """How to record on an audio track that has nothing yet. It stays in view when the song scrolls."""
        f = p.font()
        f.setPointSizeF(9)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_DIM))
        room = vw - HEADER_W - 28
        p.drawText(QRectF(HEADER_W + 14, y, room, TRACK_H), Qt.AlignmentFlag.AlignVCenter,
                   elided(p.fontMetrics(), tr("hint.record_audio"), room))

    # ---- tempo lane ------------------------------------------------------------------------
    def _tempo_range(self) -> tuple[float, float]:
        """Displayed BPM range: fits the points with some room; frozen while a point is dragged."""
        d = self._drag
        if d and d.get("mode") == "tempo_point":
            return d["range"]
        vals = [v for _, v in self.project.tempo_points] or [min(MAX_BPM, max(MIN_BPM, self.project.bpm))]
        lo, hi = max(MIN_BPM, min(vals) - 30.0), min(MAX_BPM, max(vals) + 30.0)
        if hi - lo < 80.0:
            mid = (hi + lo) / 2
            lo, hi = max(MIN_BPM, mid - 40.0), min(MAX_BPM, mid + 40.0)
        return lo, hi

    def _ty(self, bpm: float, shown: tuple[float, float]) -> float:
        """y of a tempo in the lane that shows `_tempo_range()`."""
        lo, hi = shown
        n = (min(hi, max(lo, bpm)) - lo) / (hi - lo)
        return RULER_H + 5 + (1 - n) * (TEMPO_H - 10)

    def _tv(self, y: float) -> float:
        lo, hi = self._tempo_range()
        n = 1 - (y - RULER_H - 5) / (TEMPO_H - 10)
        return round(min(MAX_BPM, max(MIN_BPM, lo + n * (hi - lo))) * 2) / 2

    def _paint_tempo(self, p: QPainter, vw: int, px: float) -> None:
        proj = self.project
        y0 = RULER_H
        p.fillRect(QRect(0, y0, vw, TEMPO_H), QColor(theme.BG2))
        p.setClipRect(QRect(HEADER_W, y0, vw - HEADER_W, TEMPO_H))
        pts, shown = self._in_view(sorted(proj.tempo_points)), self._tempo_range()
        col = QColor(theme.ACCENT2)
        if not pts:
            yy = self._ty(proj.bpm, shown)
            p.setPen(QPen(QColor(theme.TEXT_DIM), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(HEADER_W, yy), QPointF(vw, yy))
        else:
            poly = [QPointF(HEADER_W, self._ty(pts[0][1], shown))]
            poly += [QPointF(self.bx(b), self._ty(v, shown)) for b, v in pts]
            poly.append(QPointF(vw, self._ty(pts[-1][1], shown)))
            fc = QColor(col)
            fc.setAlpha(36)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fc)
            p.drawPolygon(QPolygonF(poly + [QPointF(vw, y0 + TEMPO_H - 1), QPointF(HEADER_W, y0 + TEMPO_H - 1)]))
            p.setPen(QPen(col, 1.6))
            p.drawPolyline(QPolygonF(poly))
            p.setBrush(QColor(theme.TEXT))
            f = p.font()
            f.setPointSizeF(7)
            p.setFont(f)
            last = (-math.inf, 0.0)  # x where the last label ends, and its y
            for b, v in pts:
                x, y = self.bx(b), self._ty(v, shown)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(x, y), 3.2, 3.2)
                label_y = max(y0 + 10.0, y - 3)
                if x >= last[0] or abs(label_y - last[1]) >= 8:  # crowded points' labels would only cover each other
                    p.setPen(QColor(theme.TEXT_DIM))
                    p.drawText(QPointF(x + 5, label_y), f"{v:g}")
                    last = x + 5 + p.fontMetrics().horizontalAdvance(f"{v:g}"), label_y
        if px >= HEADER_W:
            p.setPen(QPen(QColor(theme.TEXT), 1))
            p.drawLine(QPointF(px, y0), QPointF(px, y0 + TEMPO_H))
        p.setClipping(False)
        p.fillRect(QRect(0, y0, HEADER_W, TEMPO_H), QColor(theme.BG))
        p.fillRect(QRect(0, y0, 5, TEMPO_H - 1), col)
        f = p.font()
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(14, y0 + 4, HEADER_W - 50, 18), Qt.AlignmentFlag.AlignVCenter, tr("label.tempo_lane"))
        f.setBold(False)
        f.setPointSizeF(7.5)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_DIM))
        p.drawText(QRectF(14, y0 + 22, HEADER_W - 30, 28), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
                   f"{self.ctx.engine.tempo_now():.1f} BPM · " + tr("hint.tempo_lane"))
        p.drawText(self._lane_close_rect(y0), Qt.AlignmentFlag.AlignCenter, "×")
        p.setPen(QColor(theme.LINE))
        p.drawLine(0, y0 + TEMPO_H - 1, vw, y0 + TEMPO_H - 1)
        p.drawLine(HEADER_W - 1, y0, HEADER_W - 1, y0 + TEMPO_H)

    def _tempo_hit(self, pos) -> int | None:
        shown = self._tempo_range()
        for i, (b, v) in enumerate(sorted(self.project.tempo_points)):
            if abs(self.bx(b) - pos.x()) < 7 and abs(self._ty(v, shown) - pos.y()) < 7:
                return i
        return None

    def _tempo_press(self, pos, e) -> None:
        proj, doc = self.project, self.ctx.doc
        if pos.x() < HEADER_W:
            if self._lane_close_rect(RULER_H).contains(pos):
                self.set_tempo_visible(False)
                self.tempoLaneToggled.emit(False)
            return
        hit = self._tempo_hit(pos)
        btn = e.button()
        if btn == Qt.MouseButton.RightButton:
            if hit is not None:
                pts = sorted(proj.tempo_points)
                del pts[hit]
                doc.set_tempo_points(pts, tr("undo.tempo"))
            else:
                self._tempo_menu(e.globalPosition().toPoint())
            return
        if btn != Qt.MouseButton.LeftButton:
            return
        rng = self._tempo_range()
        doc.begin(tr("undo.tempo"))
        pts = sorted(proj.tempo_points)
        if hit is None:
            b = max(0.0, self.snapv(self.xb(pos.x())))
            v = self._tv(pos.y())
            if not pts and b > 0:
                pts.append((0.0, proj.bpm))
            pts = [q for q in pts if abs(q[0] - b) > 1e-6] + [(b, v)]
            pts.sort()
            hit = pts.index((b, v))
        proj.tempo_points = pts
        self._drag = {"mode": "tempo_point", "point": pts[hit], "range": rng}
        self.ctx.live_update("transport")

    def _tempo_drag(self, pos) -> None:
        d, proj = self._drag, self.project
        pts = sorted(proj.tempo_points)
        try:
            i = pts.index(d["point"])
        except ValueError:
            return
        b = 0.0 if d["point"][0] == 0.0 else max(0.0, self.snapv(self.xb(pos.x())))
        v = self._tv(pos.y())
        pts[i] = (b, v)
        pts.sort()
        proj.tempo_points = pts
        d["point"] = (b, v)
        self.setToolTip(f"{v:.1f} BPM")
        self.ctx.live_update("transport")

    def _tempo_menu(self, gpos) -> None:
        m = context_menu(self)
        proj = self.project
        clear = m.addAction(tr("menu.tempo_clear"))
        clear.setEnabled(bool(proj.tempo_points))
        hide = m.addAction(tr("menu.tempo_hide"))
        chosen = m.exec(gpos)
        if chosen is clear:
            first = sorted(proj.tempo_points)[0][1]
            with self.ctx.doc.edit(tr("undo.tempo"), "transport", "content"):
                proj.bpm = first
                proj.tempo_points = []
        elif chosen is hide:
            self.set_tempo_visible(False)
            self.tempoLaneToggled.emit(False)

    def _tempo_double_click(self, pos) -> None:
        hit = self._tempo_hit(pos)
        if hit is None:
            return
        pts = sorted(self.project.tempo_points)
        b, v = pts[hit]
        val, ok = QInputDialog.getDouble(self, tr("label.tempo_lane"), "BPM", v, MIN_BPM, MAX_BPM, 2)
        if ok:
            pts[hit] = (b, val)
            self.ctx.doc.set_tempo_points(pts, tr("undo.tempo"))

    def _paint_grid(self, p: QPainter, b0: float, b1: float, bpb: float, vh: int) -> None:
        bar_px = bpb * self.ppb
        step_bars = 1
        while bar_px * step_bars < 8:
            step_bars *= 2
        bar0 = int(b0 // bpb)
        bar = bar0
        while bar * bpb <= b1:
            x = self.bx(bar * bpb)
            if bar % 2 == 1:
                p.fillRect(QRectF(x, self.top, bar_px, vh), QColor(255, 255, 255, 5))
            if bar % step_bars == 0:
                p.setPen(QColor(theme.LINE))
                p.drawLine(QPointF(x, self.top), QPointF(x, vh))
            if self.ppb >= 10:
                p.setPen(QColor(38, 42, 52))
                for k in range(1, int(round(bpb))):
                    xx = self.bx(bar * bpb + k)
                    p.drawLine(QPointF(xx, self.top), QPointF(xx, vh))
            bar += 1

    def _in_view(self, points: list[tuple[float, float]]) -> list[tuple[float, float]]:
        """The points (in time order) on screen or near it (their labels reach to the right), and the next one on each
        side, for the lines that lead there."""
        margin = 60
        first = bisect_left(points, self.xb(HEADER_W - margin), key=itemgetter(0))
        last = bisect_right(points, self.xb(self.viewport().width() + margin), key=itemgetter(0))
        return points[max(0, first - 1):last + 1]

    @staticmethod
    def _on_top(clips: list[tuple], vw: int) -> list[tuple]:
        """A row's (clip, rect) without those that lie under MAX_LAYERS others along their whole width. A song has none;
        a crafted file can pile up thousands."""
        if len(clips) <= MAX_LAYERS:
            return clips
        layers, seen = np.zeros(vw + 1, np.int32), []
        for clip, rect in reversed(clips):  # the last one is painted on top
            left = min(int(max(rect.left(), HEADER_W)), vw)
            under = layers[left:max(int(min(rect.right(), vw)), left) + 1]  # never empty
            if under.min() < MAX_LAYERS:
                under += 1
                seen.append((clip, rect))
        return seen[::-1]

    def _paint_clip(self, p: QPainter, r: Row, c, rect: QRectF, tm: TempoMap, linked: bool) -> None:
        col = QColor(r.track.color)
        selected = c.id in self.ctx.selected_clips
        body = QColor(col)
        body.setAlpha(70 if not c.muted else 25)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(body)
        p.drawRoundedRect(rect, 4, 4)
        head = QRectF(rect.left(), rect.top(), rect.width(), 15)
        hc = QColor(col)
        hc.setAlpha(220 if not c.muted else 70)
        p.setBrush(hc)
        p.drawRoundedRect(head, 4, 4)
        p.drawRect(QRectF(head.left(), head.top() + 8, head.width(), 7))
        if isinstance(c, MidiClip):
            pat = self.project.patterns.get(c.pattern_id)
            name = pat.name if pat else "?"
            if pat:
                self._paint_notes(p, c, pat, rect.adjusted(2, 16, -2, -3), col)
        else:
            s = self.project.samples.get(c.sample_id)
            name = s.name if s else "?"
            if s:
                self._paint_wave(p, c, s, rect.adjusted(0, 16, 0, -2), col, tm)
        p.setPen(QColor("#111111"))
        f = p.font()
        f.setPointSizeF(8)
        p.setFont(f)
        text_x = max(rect.left() + 4, HEADER_W + 4)
        tw = rect.right() - text_x - (14 if linked else 4)
        if tw > 12:
            p.drawText(QRectF(text_x, rect.top() + 1, tw, 14), Qt.AlignmentFlag.AlignVCenter,
                       elided(p.fontMetrics(), name, tw))
        if isinstance(c, AudioClip) and c.warped and rect.width() > 30:
            p.setPen(QColor("#111111"))
            p.drawText(QRectF(rect.right() - 16, rect.top() + 1, 13, 14), Qt.AlignmentFlag.AlignCenter,
                       "W" if c.warp == "stretch" else "R")
        if linked and rect.width() > 24:
            p.setPen(QPen(QColor("#111111"), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(rect.right() - 12, rect.top() + 3, 6, 6))
            p.drawRect(QRectF(rect.right() - 9, rect.top() + 6, 6, 6))
        if selected:
            p.setPen(QPen(QColor("#ffffff"), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)

    def _paint_notes(self, p: QPainter, c: MidiClip, pat, area: QRectF, col: QColor) -> None:
        if not pat.notes or area.height() < 6 or not loops(c, pat):
            return
        if pat.id not in self._pitches:  # once for all clips that play it
            self._pitches[pat.id] = min(n.pitch for n in pat.notes), max(n.pitch for n in pat.notes)
        lo, hi = self._pitches[pat.id]
        span = max(8, hi - lo + 1)
        nh = max(1.5, min(5.0, area.height() / span))
        light = QColor(col).lighter(150)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(light)
        vw = self.viewport().width()
        for start, length, pitch, _vel in clip_notes(c, pat, (self.xb(HEADER_W - 2), self.xb(vw))):
            x = self.bx(start)
            if x > vw:
                break
            w = max(1.5, length * self.ppb - 1)
            if x + w < HEADER_W:
                continue
            y = area.bottom() - (pitch - lo + 1) / span * area.height()
            p.drawRect(QRectF(x, y, w, nh))

    def _paint_wave(self, p: QPainter, c: AudioClip, s, area: QRectF, col: QColor, tm: TempoMap) -> None:
        sd = self.ctx.store.cached(s.path) or self.ctx.store.load(s.path)
        if sd is None or area.width() < 2:
            return
        vw = self.viewport().width()
        x0 = int(max(area.left(), HEADER_W))
        x1 = int(min(area.right(), vw))
        if x1 - x0 < 2:
            return
        cols = np.arange(x0, x1 + 1, dtype=np.float64)
        beats = c.start + (cols - area.left()) / self.ppb
        if c.warped:
            t = c.source_offset + (beats - c.start) * 60.0 / c.source_bpm
        else:
            t = c.source_offset + (np.asarray(tm.seconds(beats)) - tm.seconds(c.start))
        idx = np.clip((t * sd.sr / 256).astype(np.int64), 0, len(sd.peaks) - 1)
        peaks, cuts = sd.peaks[idx[0]:idx[-1] + 1], idx[:-1] - idx[0]  # not to the file's end: the last column took it all
        mins, maxs = np.minimum.reduceat(peaks[:, 0], cuts), np.maximum.reduceat(peaks[:, 1], cuts)
        g = 10 ** (c.gain_db / 20)
        mid, half = area.center().y(), area.height() / 2 - 1
        xs = cols[:-1]
        top = [QPointF(x, mid - min(1.0, v * g) * half) for x, v in zip(xs.tolist(), maxs.tolist())]
        bot = [QPointF(x, mid - max(-1.0, v * g) * half) for x, v in zip(reversed(xs.tolist()), reversed(mins.tolist()))]
        wc = QColor(col).lighter(160)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(wc)
        p.drawPolygon(QPolygonF(top + bot))

    def _paint_lane(self, p: QPainter, r: Row, y: int, vw: int) -> None:
        p.fillRect(QRectF(HEADER_W, y, vw, r.h), QColor(theme.BG2))
        p.setPen(QColor(theme.LINE))
        p.drawLine(HEADER_W, y + r.h - 1, vw, y + r.h - 1)
        spec, _ = lane_spec(r.track, r.lane.target)
        pts = self._in_view(r.lane.points)
        col = QColor(r.track.color)
        if not pts:
            cur = self._current_value(r.track, r.lane.target, spec)
            yy = y + 4 + (1 - spec.to_norm(cur)) * (r.h - 8)
            p.setPen(QPen(QColor(theme.TEXT_DIM), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(HEADER_W, yy), QPointF(vw, yy))
            return
        poly = [QPointF(HEADER_W, self._vy(spec, pts[0][1], y, r.h))]
        poly += [QPointF(self.bx(b), self._vy(spec, v, y, r.h)) for b, v in pts]
        poly.append(QPointF(vw, self._vy(spec, pts[-1][1], y, r.h)))
        fill = QPolygonF(poly + [QPointF(vw, y + r.h - 1), QPointF(HEADER_W, y + r.h - 1)])
        fc = QColor(col)
        fc.setAlpha(40)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fc)
        p.drawPolygon(fill)
        p.setPen(QPen(col, 1.6))
        p.drawPolyline(QPolygonF(poly))
        p.setBrush(QColor(theme.TEXT))
        for b, v in pts:
            p.drawEllipse(QPointF(self.bx(b), self._vy(spec, v, y, r.h)), 3.2, 3.2)

    @staticmethod
    def _vy(spec: ParamSpec, v: float, y: int, h: int) -> float:
        return y + 4 + (1 - spec.to_norm(v)) * (h - 8)

    def _current_value(self, track: Track, target: str, spec: ParamSpec) -> float:
        if target == "volume":
            return track.volume_db
        if target == "pan":
            return track.pan
        _, did, pid = target.split(":", 2)
        d = track.device(did)
        return d.params.get(pid, spec.default) if d else spec.default

    def _paint_headers(self, p: QPainter, vh: int) -> None:
        p.fillRect(QRect(0, self.top, HEADER_W, vh), QColor(theme.BG2))
        p.setClipRect(QRect(0, self.top, HEADER_W, vh - self.top))
        sel = self.ctx.selected_track
        f = p.font()
        for r in self.rows:
            y = self.ry(r)
            if y > vh or y + r.h < self.top:
                continue
            t = r.track
            if r.lane is None:
                if t.id == sel:
                    p.fillRect(QRectF(0, y, HEADER_W, r.h), QColor(theme.BG3))
                p.fillRect(QRectF(0, y, 5, r.h - 1), QColor(t.color))
                ds = device_spec(t.instrument) if t.instrument else None
                f.setPointSizeF(9.5)
                f.setBold(True)
                name_fm = QFontMetrics(f)
                f.setBold(False)
                f.setPointSizeF(7.5)
                name, kind = header_labels(t.name, tr(ds.label) if ds else tr(f"kind.{t.kind}"), name_fm, QFontMetrics(f))
                p.setFont(f)
                p.setPen(QColor(theme.TEXT_DIM))
                p.drawText(QRectF(HEADER_TEXT_X, y + 5, HEADER_W - HEADER_TEXT_X - HEADER_METER_W, 18),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, kind)
                f.setPointSizeF(9.5)
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(HEADER_TEXT_X, y + 5, HEADER_W - HEADER_TEXT_X - HEADER_METER_W, 18),
                           Qt.AlignmentFlag.AlignVCenter, name)
                f.setBold(False)
                for key, rect in self._header_buttons(t, y).items():
                    on = {"M": t.mute, "S": t.solo, "R": t.arm,
                          "A": any(a.visible for a in t.automation)}[key]
                    bg = {"M": theme.MUTE, "S": theme.SOLO, "R": theme.REC, "A": theme.ACCENT}[key] if on else theme.BG4
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(bg))
                    p.drawRoundedRect(rect, 3, 3)
                    p.setPen(QColor("#111111" if on else theme.TEXT))
                    f.setPointSizeF(7.5)
                    f.setBold(True)
                    p.setFont(f)
                    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "●" if key == "R" else key)
                    f.setBold(False)
                lv = self.levels.get(t.id)
                if lv:
                    for i, v in enumerate(lv):
                        db = 20 * math.log10(v) if v > 1e-5 else -100
                        n = max(0.0, min(1.0, (db + 60) / 66))
                        h = (r.h - 12) * n
                        p.fillRect(QRectF(HEADER_W - 11 + i * 4, y + r.h - 6 - h, 3, h),
                                   QColor(theme.GREEN if db < -6 else theme.SOLO if db < -0.5 else theme.REC))
            else:
                p.fillRect(QRectF(0, y, HEADER_W, r.h), QColor(theme.BG))
                p.fillRect(QRectF(0, y, 5, r.h - 1), QColor(t.color).darker(160))
                _, name = lane_spec(t, r.lane.target)
                f.setPointSizeF(8)
                p.setFont(f)
                p.setPen(QColor(theme.TEXT_DIM))
                p.drawText(QRectF(18, y, HEADER_W - 44, r.h), Qt.AlignmentFlag.AlignVCenter,
                           elided(p.fontMetrics(), "↳ " + name, HEADER_W - 46))
                p.drawText(self._lane_close_rect(y), Qt.AlignmentFlag.AlignCenter, "×")
            p.setPen(QColor(theme.LINE))
            p.drawLine(0, y + r.h - 1, HEADER_W, y + r.h - 1)
        p.setClipping(False)
        p.setPen(QColor(theme.LINE))
        p.drawLine(HEADER_W - 1, self.top, HEADER_W - 1, vh)

    def _header_buttons(self, t: Track, y: int) -> dict[str, QRectF]:
        keys = ["M", "S"] + (["R"] if t.kind in (AUDIO, INSTRUMENT) else []) + ["A"]
        return {k: QRectF(14 + i * 26, y + TRACK_H - 26, 22, 18) for i, k in enumerate(keys)}

    @staticmethod
    def _lane_close_rect(y: int) -> QRectF:
        return QRectF(HEADER_W - 26, y + 4, 18, 18)

    def _paint_ruler(self, p: QPainter, b0: float, b1: float, bpb: float, vw: int, px: float) -> None:
        p.fillRect(QRect(0, 0, vw, RULER_H), QColor(theme.BG2))
        proj = self.project
        if proj.loop_end > proj.loop_start:
            x0, x1 = self.bx(proj.loop_start), self.bx(proj.loop_end)
            c = QColor(theme.REC if self.ctx.punch else theme.ACCENT2 if proj.loop_enabled else theme.BG4)
            c.setAlpha(150 if self.ctx.punch or proj.loop_enabled else 255)
            p.fillRect(QRectF(max(x0, HEADER_W), 3, max(0.0, x1 - max(x0, HEADER_W)), 8), c)
        bar_px = bpb * self.ppb
        step = 1
        while bar_px * step < 36:
            step *= 2
        f = p.font()
        f.setPointSizeF(8)
        p.setFont(f)
        bar = int(b0 // bpb)
        bar -= bar % step
        while bar * bpb <= b1:
            x = self.bx(bar * bpb)
            if x >= HEADER_W - 1:
                p.setPen(QColor(theme.TEXT_DIM))
                p.drawLine(QPointF(x, 12), QPointF(x, RULER_H))
                p.drawText(QPointF(x + 3, RULER_H - 4), str(bar + 1))
            bar += step
        if px >= HEADER_W:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.TEXT))
            p.drawPolygon(QPolygonF([QPointF(px - 5, 12), QPointF(px + 5, 12), QPointF(px, RULER_H - 2)]))
        p.fillRect(QRect(0, 0, HEADER_W, RULER_H), QColor(theme.BG2))
        p.setPen(QColor(theme.LINE))
        p.drawLine(0, RULER_H - 1, vw, RULER_H - 1)

    # ---- mouse -------------------------------------------------------------------------------
    def focusInEvent(self, e) -> None:
        super().focusInEvent(e)
        self.focused.emit()

    def wheelEvent(self, e) -> None:
        mods = e.modifiers()
        dy = e.angleDelta().y()
        if mods & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.15 if dy > 0 else 1 / 1.15, e.position().x())
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - dy)
        else:
            super().wheelEvent(e)

    def mousePressEvent(self, e) -> None:
        pos = e.position()
        btn = e.button()
        ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if pos.y() < RULER_H:
            if pos.x() >= HEADER_W and btn == Qt.MouseButton.LeftButton:
                beat = max(0.0, self.snapv(self.xb(pos.x())))
                self._drag = {"mode": "ruler", "b0": beat, "x0": pos.x()}
                self._seek(beat)
            elif btn == Qt.MouseButton.RightButton:
                self._ruler_menu(e.globalPosition().toPoint())
            return
        if pos.y() < self.top:
            self._tempo_press(pos, e)
            return
        row = self.row_at(pos.y())
        if pos.x() < HEADER_W:
            if row is not None:
                self._header_press(row, pos, e)
            return
        if row is not None and row.lane is not None:
            self._lane_press(row, pos, btn)
            return
        hit = self.hit_clip(pos)
        tool = self.ctx.tool
        if btn == Qt.MouseButton.RightButton:
            if hit:
                if hit[1].id not in self.ctx.selected_clips:
                    self.ctx.select_clips({hit[1].id}, hit[0].track.id)
                self._clip_menu(hit[0], hit[1], e.globalPosition().toPoint())
            elif row is not None:
                self.ctx.select_track(row.track.id)
                self._empty_menu(row, self.xb(pos.x()), e.globalPosition().toPoint())
            return
        if btn != Qt.MouseButton.LeftButton:
            return
        if tool == "erase":
            self.ctx.doc.begin(tr("undo.delete_clips"))
            self._drag = {"mode": "erase"}
            self._erase_at(pos)
            return
        if hit:
            r, c, edge = hit
            if tool == "split":
                self.ctx.doc.split_clip(c.id, self.snapv(self.xb(pos.x())))
                return
            if c.id not in self.ctx.selected_clips:
                ids = (self.ctx.selected_clips | {c.id}) if ctrl else {c.id}
                self.ctx.select_clips(ids, r.track.id)
            elif ctrl:
                self._drag = {"mode": "toggle", "id": c.id}
                return
            else:
                self.ctx.select_track(r.track.id)
            self.ctx.doc.begin(tr("undo.edit_clips"))
            self._drag = self._start_clip_drag(c, edge, pos, ctrl)
            return
        if row is None:
            self.ctx.select_clips(set())
            return
        self.ctx.select_track(row.track.id)
        if tool == "draw" and row.track.kind == INSTRUMENT:
            start = snap_floor(self.xb(pos.x()), self.ctx.snap or 1.0)
            length = self.project.beats_per_bar()
            self.ctx.doc.begin(tr("undo.add_clip"))
            clip = self.ctx.doc.add_midi_clip(row.track.id, start, length)
            self.ctx.select_clips({clip.id}, row.track.id)
            self._drag = {"mode": "resize_r", "clip": clip, "orig": (clip.start, clip.length, 0, 0)}
            self.ctx.live_update("content")
            return
        if not ctrl:
            self.ctx.select_clips(set(), row.track.id)
        self._drag = {"mode": "rubber", "p0": pos, "p1": pos, "base": set(self.ctx.selected_clips)}

    def _start_clip_drag(self, c, edge: str, pos, ctrl: bool) -> dict:
        beat = self.xb(pos.x())
        if edge == "right":
            if isinstance(c, MidiClip):
                orig = (c.start, c.length, c.offset, 0.0)
            else:
                orig = (c.start, c.duration, c.source_offset, 0.0)
            return {"mode": "resize_r", "clip": c, "orig": orig}
        if edge == "left":
            if isinstance(c, MidiClip):
                orig = (c.start, c.length, c.offset, 0.0)
            else:
                orig = (c.start, c.duration, c.source_offset, 0.0)
            return {"mode": "resize_l", "clip": c, "orig": orig, "end": self.project.clip_end(c)}
        tracks = self.project.tracks
        origs = {}
        for cid in self.ctx.selected_clips:
            f = self.project.find_clip(cid)
            if f:
                origs[cid] = (tracks.index(f[0]), f[1].start)
        row = self.row_at(pos.y())
        return {"mode": "move", "primary": c.id, "b0": beat, "t0": tracks.index(row.track) if row else 0,
                "origs": origs, "copy": ctrl, "copied": False, "moved": False, "x0": pos.x(), "y0": pos.y()}

    def mouseMoveEvent(self, e) -> None:
        pos = e.position()
        d = self._drag
        if d is None:
            self._update_cursor(pos)
            return
        mode = d["mode"]
        proj = self.project
        if mode == "ruler":
            beat = max(0.0, self.snapv(self.xb(pos.x())))
            if abs(pos.x() - d["x0"]) > 4:
                a, b = sorted((d["b0"], beat))
                if b - a >= (self.ctx.snap or 0.25):
                    if not self.ctx.doc.in_transaction:  # before the change, or Undo doesn't know of it
                        self.ctx.doc.begin(tr("undo.loop"))
                    proj.loop_start, proj.loop_end, proj.loop_enabled = a, b, True
                    self.ctx.live_update("transport")
            return
        if mode == "rubber":
            d["p1"] = pos
            rect = QRectF(d["p0"], pos).normalized()
            ids = set(d["base"])
            for r in self.rows:
                if r.lane is None:
                    ids |= {c.id for c, at in self._placed(r, rect.left(), rect.right()) if at.intersects(rect)}
            self.ctx.select_clips(ids)
            return
        if mode == "erase":
            self._erase_at(pos)
            return
        if mode == "lane_point":
            self._lane_drag(pos)
            return
        if mode == "tempo_point":
            self._tempo_drag(pos)
            return
        if mode == "reorder":
            r, t = self.row_at(pos.y()), proj.track(d["track"])  # which a shortcut may have deleted meanwhile
            if r is not None and t is not None and r.track is not t:
                tracks = proj.tracks
                tracks.remove(t)
                tracks.insert(tracks.index(r.track) + (1 if pos.y() > self.ry(r) + r.h / 2 else 0), t)
                self.ctx.live_update("structure")
            return
        if mode == "toggle":
            return
        c = d.get("clip")
        if mode == "resize_r":
            end = max(self.xb(pos.x()), c.start + 1e-3)
            end = self.snapv(end) if self.ctx.snap else end
            minlen = self.ctx.snap or 0.0625
            if isinstance(c, MidiClip):
                c.length = max(minlen, end - c.start)
            else:
                sd = self._sample_len(c)
                c.duration = max(0.01, min(sd - c.source_offset, proj.audio_seconds_between(c, c.start, end)))
            self.ctx.live_update("content")
        elif mode == "resize_l":
            s0, l0, o0, _ = d["orig"]
            nb = self.snapv(self.xb(pos.x()))
            if isinstance(c, MidiClip):
                nb = min(nb, s0 + l0 - (self.ctx.snap or 0.0625))
                nb = max(0.0, nb)
                delta = nb - s0
                c.start, c.length, c.offset = nb, l0 - delta, o0 + delta
            else:
                end_b = d["end"]
                nb = max(0.0, min(nb, end_b - 0.01))
                if c.warped:
                    dsec = max(-o0, (nb - s0) * 60.0 / c.source_bpm)
                    nb = s0 + dsec * c.source_bpm / 60.0
                else:
                    tm = proj.tempo_map()
                    dsec = max(-o0, tm.seconds(nb) - tm.seconds(s0))
                    nb = float(tm.beats(tm.seconds(s0) + dsec))
                c.start, c.source_offset, c.duration = nb, o0 + dsec, l0 - dsec
            self.ctx.live_update("content")
        elif mode == "move":
            if not d["moved"] and abs(pos.x() - d["x0"]) < 3 and abs(pos.y() - d["y0"]) < 3:
                return
            d["moved"] = True
            if d["copy"] and not d["copied"]:
                for t, cl in [f for cid in d["origs"] if (f := proj.find_clip(cid))]:  # those that weren't deleted
                    t.clips.append(self._copy_clip(cl))
                d["copied"] = True
            delta = self.xb(pos.x()) - d["b0"]
            prim_track_idx, prim_start = d["origs"].get(d["primary"], (0, 0.0))
            if self.ctx.snap and not (e.modifiers() & Qt.KeyboardModifier.AltModifier):
                delta = self.snapv(prim_start + delta) - prim_start
            min_start = min(s for _, s in d["origs"].values())
            delta = max(delta, -min_start)
            row = self.row_at(pos.y())
            tracks = proj.tracks
            there = row is not None and row.lane is None and row.track in tracks  # a shortcut may have deleted it
            dt = tracks.index(row.track) - d["t0"] if there else 0
            for cid, (ti, s0) in d["origs"].items():
                f = proj.find_clip(cid)
                if not f:
                    continue
                cur_t, cl = f
                cl.start = s0 + delta
                target_i = max(0, min(len(tracks) - 1, ti + dt))
                target = tracks[target_i]
                want = INSTRUMENT if isinstance(cl, MidiClip) else AUDIO
                if target.kind != want:
                    target = tracks[ti] if ti < len(tracks) and tracks[ti].kind == want else cur_t
                if target is not cur_t:
                    cur_t.clips.remove(cl)
                    target.clips.append(cl)
            self.ctx.live_update("content")

    def mouseReleaseEvent(self, e) -> None:
        d, self._drag = self._drag, None
        if d is None:
            return
        mode = d["mode"]
        if mode == "toggle":
            self.ctx.select_clips(self.ctx.selected_clips ^ {d["id"]})
        elif mode in ("move", "resize_r", "resize_l", "erase", "lane_point"):
            if self.ctx.doc.in_transaction:
                self.ctx.doc.commit("content")
        elif mode == "tempo_point":
            proj = self.project
            if proj.tempo_points:
                proj.bpm = sorted(proj.tempo_points)[0][1]
            if self.ctx.doc.in_transaction:
                self.ctx.doc.commit("transport", "content")
        elif mode == "ruler":
            if self.ctx.doc.in_transaction:
                self.ctx.doc.commit("transport")
        elif mode == "reorder":
            if self.ctx.doc.in_transaction:
                self.ctx.doc.commit("structure")
        self.viewport().update()

    def mouseDoubleClickEvent(self, e) -> None:
        pos = e.position()
        if pos.y() < self.top:
            if pos.y() >= RULER_H and pos.x() >= HEADER_W:
                self._tempo_double_click(pos)
            return
        row = self.row_at(pos.y())
        if pos.x() < HEADER_W:
            if row is not None and row.lane is None and pos.y() < self.ry(row) + 26:
                self.rename_track(row.track)
            return
        hit = self.hit_clip(pos)
        if hit and isinstance(hit[1], MidiClip):
            self.ctx.open_for_edit(hit[1].id)
            return
        if hit or row is None or row.lane is not None:
            return
        if row.track.kind == INSTRUMENT:
            bpb = self.project.beats_per_bar()
            start = snap_floor(self.xb(pos.x()), bpb)
            clip = self.ctx.doc.add_midi_clip(row.track.id, start, bpb)
            if clip:
                self.ctx.open_for_edit(clip.id)

    def _update_cursor(self, pos) -> None:
        cur = Qt.CursorShape.ArrowCursor
        if pos.x() >= HEADER_W and pos.y() >= self.top:
            hit = self.hit_clip(pos)
            if self.ctx.tool == "draw":
                cur = Qt.CursorShape.CrossCursor
            elif self.ctx.tool == "erase":
                cur = Qt.CursorShape.ForbiddenCursor
            elif self.ctx.tool == "split":
                cur = Qt.CursorShape.IBeamCursor
            if hit and hit[2] and self.ctx.tool in ("select", "draw"):
                cur = Qt.CursorShape.SizeHorCursor
            elif hit and self.ctx.tool == "select":
                cur = Qt.CursorShape.OpenHandCursor
        self.viewport().setCursor(cur)

    # ---- helpers ------------------------------------------------------------------------------
    def _seek(self, beat: float) -> None:
        self.ctx.engine.set_position(beat)
        self.viewport().update()

    def _sample_len(self, c: AudioClip) -> float:
        s = self.project.samples.get(c.sample_id)
        sd = self.ctx.store.cached(s.path) if s else None
        return sd.duration if sd else c.source_offset + c.duration

    def _copy_clip(self, c):
        import copy

        dup = copy.copy(c)
        dup.id = new_id()
        return dup

    def _erase_at(self, pos) -> None:
        hit = self.hit_clip(pos)
        if hit:
            t, c = hit[0].track, hit[1]
            t.clips = [x for x in t.clips if x.id != c.id]
            self.ctx.selected_clips.discard(c.id)
            self.ctx.live_update("content")

    def _header_press(self, row: Row, pos, e) -> None:
        t = row.track
        y = self.ry(row)
        doc = self.ctx.doc
        if row.lane is not None:
            if self._lane_close_rect(y).contains(pos):
                with doc.edit(tr("undo.automation"), "content", "structure"):
                    row.lane.visible = False
            return
        self.ctx.select_track(t.id)
        if e.button() == Qt.MouseButton.RightButton:
            self._track_menu(t, e.globalPosition().toPoint())
            return
        for key, rect in self._header_buttons(t, y).items():
            if rect.contains(pos):
                if key == "A":
                    self._automation_menu(t, e.globalPosition().toPoint())
                    return
                with doc.edit(tr("undo.track_state"), "params"):
                    if key == "M":
                        t.mute = not t.mute
                    elif key == "S":
                        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                            for o in self.project.tracks:
                                o.solo = False
                        t.solo = not t.solo
                    elif key == "R":
                        t.arm = not t.arm
                return
        doc.begin(tr("undo.move_track"))
        self._drag = {"mode": "reorder", "track": t.id}

    def _lane_press(self, row: Row, pos, btn) -> None:
        lane = row.lane
        spec, _ = lane_spec(row.track, lane.target)
        y = self.ry(row)
        hit_i = None
        for i, (b, v) in enumerate(lane.points):
            if abs(self.bx(b) - pos.x()) < 7 and abs(self._vy(spec, v, y, row.h) - pos.y()) < 7:
                hit_i = i
                break
        doc = self.ctx.doc
        if btn == Qt.MouseButton.RightButton:
            if hit_i is not None:
                with doc.edit(tr("undo.automation"), "content"):
                    del lane.points[hit_i]
            return
        doc.begin(tr("undo.automation"))
        if hit_i is None:
            b = max(0.0, self.snapv(self.xb(pos.x())))
            v = spec.from_norm(1 - (pos.y() - y - 4) / (row.h - 8))
            lane.points.append((b, v))
            lane.points.sort()
            hit_i = lane.points.index((b, v))
            self.ctx.live_update("content")
        self._drag = {"mode": "lane_point", "row": row, "lane": lane, "spec": spec, "point": lane.points[hit_i]}

    def _lane_drag(self, pos) -> None:
        d = self._drag
        lane, spec, row = d["lane"], d["spec"], d["row"]
        y = self.ry(row)
        try:
            i = lane.points.index(d["point"])
        except ValueError:
            return
        b = max(0.0, self.snapv(self.xb(pos.x())))
        v = spec.from_norm(1 - (pos.y() - y - 4) / (row.h - 8))
        lane.points[i] = (b, v)
        lane.points.sort()
        d["point"] = (b, v)
        self.setToolTip(plain_tip(format_value(spec, v, tr)))
        self.ctx.live_update("content")

    # ---- menus ------------------------------------------------------------------------------------
    def _ruler_menu(self, gpos) -> None:
        m = context_menu(self)
        proj = self.project
        act = m.addAction(tr("menu.loop_on"))
        act.setCheckable(True)
        act.setChecked(proj.loop_enabled)
        sel = [f[1] for cid in self.ctx.selected_clips if (f := proj.find_clip(cid))]
        a2 = m.addAction(tr("menu.loop_selection"))
        a2.setEnabled(bool(sel))
        m.addSeparator()
        a3 = m.addAction(tr("menu.tempo_lane"))
        a3.setCheckable(True)
        a3.setChecked(self.show_tempo)
        a3.triggered.connect(lambda on: (self.set_tempo_visible(on), self.tempoLaneToggled.emit(on)))
        chosen = m.exec(gpos)
        if chosen is act:
            with self.ctx.doc.edit(tr("undo.loop"), "transport"):
                proj.loop_enabled = not proj.loop_enabled
        elif chosen is a2:
            with self.ctx.doc.edit(tr("undo.loop"), "transport"):
                proj.loop_start = max(0.0, min(c.start for c in sel))
                proj.loop_end = max(proj.clip_end(c) for c in sel)
                proj.loop_enabled = True

    def _clip_menu(self, row: Row, c, gpos) -> None:
        m = context_menu(self)
        doc = self.ctx.doc
        ids = set(self.ctx.selected_clips) or {c.id}
        if isinstance(c, MidiClip):
            m.addAction(tr("menu.edit_notes"), lambda: self.ctx.open_for_edit(c.id))
            m.addAction(tr("menu.rename"), lambda: self._rename_pattern(c))
            if self.project.pattern_users(c.pattern_id) > 1:
                m.addAction(tr("menu.make_unique"), lambda: doc.make_unique(c.id))
        else:
            m.addAction(tr("menu.clip_gain"), lambda: self._clip_gain(c))
            m.addAction(tr("menu.fades"), lambda: self._clip_fades(c))
            wm = m.addMenu(tr("menu.warp"))
            for mode, key in (("off", "warp.off"), ("stretch", "warp.stretch"), ("repitch", "warp.repitch")):
                a = wm.addAction(tr(key))
                a.setCheckable(True)
                a.setChecked(c.warp == mode)
                a.triggered.connect(lambda _=False, md=mode: self._set_warp(ids, md))
            wm.addSeparator()
            wm.addAction(tr("menu.warp_bpm", bpm=f"{c.source_bpm:g}"), lambda: self._warp_bpm(c))
            wm.addAction(tr("menu.warp_detect"), lambda: self._warp_detect(c))
            m.addAction(tr("menu.separate"), lambda: self.ctx.separationRequested.emit(c.id))
        m.addSeparator()
        m.addAction(tr("menu.duplicate") + "\tCtrl+D", lambda: self._dup(ids))
        m.addAction(tr("menu.split_playhead"), lambda: doc.split_clip(c.id, self.ctx.engine.beat()))
        mute = m.addAction(tr("menu.mute_clip"))
        mute.setCheckable(True)
        mute.setChecked(c.muted)
        mute.triggered.connect(lambda: self._toggle_mute(ids))
        m.addSeparator()
        m.addAction(tr("menu.delete") + "\tDel", lambda: doc.delete_clips(ids))
        m.exec(gpos)

    def _empty_menu(self, row: Row, beat: float, gpos) -> None:
        m = context_menu(self)
        t = row.track
        if t.kind == INSTRUMENT:
            bpb = self.project.beats_per_bar()
            m.addAction(tr("menu.new_clip"),
                        lambda: self.ctx.doc.add_midi_clip(t.id, snap_floor(beat, bpb), bpb))
        if self.ctx.clipboard:
            m.addAction(tr("menu.paste") + "\tCtrl+V", lambda: self.paste(snap_floor(beat, self.ctx.snap or 1.0)))
        if m.isEmpty():
            m.deleteLater()
        else:
            m.exec(gpos)

    def _track_menu(self, t: Track, gpos) -> None:
        m = context_menu(self)
        doc = self.ctx.doc
        m.addAction(tr("menu.rename"), lambda: self.rename_track(t))
        m.addAction(tr("menu.color"), lambda: self._color(t))
        m.addAction(tr("menu.duplicate_track"), lambda: doc.duplicate_track(t.id))
        auto = m.addMenu(tr("menu.automation"))
        self._fill_automation_menu(auto, t)
        m.addSeparator()
        m.addAction(tr("menu.delete_track"), lambda: doc.remove_track(t.id))
        m.exec(gpos)

    def _automation_menu(self, t: Track, gpos) -> None:
        m = context_menu(self)
        self._fill_automation_menu(m, t)
        m.exec(gpos)

    def _fill_automation_menu(self, m: QMenu, t: Track) -> None:
        targets = [("volume", tr("p.volume")), ("pan", tr("p.pan"))]
        for d in ([t.instrument] if t.instrument else []) + t.effects:
            spec = device_spec(d)
            if spec is None:
                continue
            sub = [(f"dev:{d.id}:{ps.id}", tr(ps.label)) for ps in automatable_params(d)[:128]]
            if sub:
                targets.append((tr(spec.label), sub))
        for item in targets:
            if isinstance(item[1], list):
                sm = m.addMenu(no_mnemonic(item[0]))
                for tgt, name in item[1]:
                    self._automation_action(sm, t, tgt, name)
            else:
                self._automation_action(m, t, item[0], item[1])

    def _automation_action(self, m: QMenu, t: Track, target: str, name: str) -> None:
        lane = next((a for a in t.automation if a.target == target), None)
        act = m.addAction(no_mnemonic(name))
        act.setCheckable(True)
        act.setChecked(bool(lane and lane.visible))
        act.triggered.connect(lambda checked, tgt=target: self.show_lane(t.id, tgt, checked))

    def show_lane(self, track_id: str, target: str, visible: bool = True) -> None:
        t = self.project.track(track_id)
        if not t:
            return
        with self.ctx.doc.edit(tr("undo.automation"), "content", "structure"):
            lane = next((a for a in t.automation if a.target == target), None)
            if lane is None and visible:
                t.automation.append(AutomationLane(new_id(), target))
            elif lane is not None:
                lane.visible = visible

    def rename_track(self, t: Track) -> None:
        name, ok = QInputDialog.getText(self, tr("menu.rename"), tr("label.name"), text=t.name)
        if ok and name.strip():
            with self.ctx.doc.edit(tr("menu.rename"), "structure"):
                t.name = name.strip()[:MAX_NAME]

    def _rename_pattern(self, c: MidiClip) -> None:
        pat = self.project.patterns.get(c.pattern_id)
        if not pat:
            return
        name, ok = QInputDialog.getText(self, tr("menu.rename"), tr("label.name"), text=pat.name)
        if ok and name.strip():
            with self.ctx.doc.edit(tr("menu.rename"), "content"):
                pat.name = name.strip()[:MAX_NAME]

    def _color(self, t: Track) -> None:
        dlg = QColorDialog(QColor(t.color), self)
        for i, c in enumerate(TRACK_COLORS):
            QColorDialog.setCustomColor(i, QColor(c))
        if dlg.exec():
            with self.ctx.doc.edit(tr("menu.color"), "structure"):
                t.color = dlg.selectedColor().name()

    def _clip_gain(self, c: AudioClip) -> None:
        v, ok = QInputDialog.getDouble(self, tr("menu.clip_gain"), "dB", c.gain_db, -48, 24, 1)
        if ok:
            with self.ctx.doc.edit(tr("menu.clip_gain"), "content"):
                c.gain_db = v

    def _clip_fades(self, c: AudioClip) -> None:
        fi, ok = QInputDialog.getDouble(self, tr("menu.fades"), tr("label.fade_in"), c.fade_in * 1000, 0, 60000, 0)
        if not ok:
            return
        fo, ok = QInputDialog.getDouble(self, tr("menu.fades"), tr("label.fade_out"), c.fade_out * 1000, 0, 60000, 0)
        if ok:
            with self.ctx.doc.edit(tr("menu.fades"), "content"):
                c.fade_in, c.fade_out = fi / 1000, fo / 1000

    def _set_warp(self, ids, mode: str) -> None:
        proj = self.project
        with self.ctx.doc.edit(tr("undo.warp"), "content"):
            for cid in ids:
                f = proj.find_clip(cid)
                if f and isinstance(f[1], AudioClip) and f[1].warp != mode:
                    c = f[1]
                    if mode != "off" and not c.warped:  # keep the clip's current length on the timeline
                        end = proj.clip_end(c)
                        if end > c.start:
                            c.source_bpm = (end - c.start) * 60.0 / c.duration
                    c.warp = mode

    def _warp_bpm(self, c: AudioClip) -> None:
        v, ok = QInputDialog.getDouble(self, tr("menu.warp"), tr("label.source_bpm"), c.source_bpm, 20.0, 400.0, 2)
        if ok:
            with self.ctx.doc.edit(tr("undo.warp"), "content"):
                c.source_bpm = v
                if c.warp == "off":
                    c.warp = "stretch"

    def _warp_detect(self, c: AudioClip) -> None:
        from grooveborn.audio.warp import detect_tempo

        s = self.project.samples.get(c.sample_id)
        sd = self.ctx.store.load(s.path) if s else None
        bpm = detect_tempo(sd.frames, sd.sr) if sd is not None else None
        if not bpm:
            self.ctx.status.emit(tr("status.tempo_unknown"))
            return
        with self.ctx.doc.edit(tr("undo.warp"), "content"):
            c.source_bpm = bpm
            if c.warp == "off":
                c.warp = "stretch"
        self.ctx.status.emit(tr("status.tempo_detected", bpm=f"{bpm:g}"))

    def _toggle_mute(self, ids) -> None:
        with self.ctx.doc.edit(tr("menu.mute_clip"), "content"):
            for cid in ids:
                f = self.project.find_clip(cid)
                if f:
                    f[1].muted = not f[1].muted

    def _dup(self, ids) -> None:
        new = self.ctx.doc.duplicate_clips(ids)
        self.ctx.select_clips(new)

    # ---- editor commands (Edit menu) ------------------------------------------------------------
    def delete_selection(self) -> None:
        self.ctx.doc.delete_clips(self.ctx.selected_clips)
        self.ctx.select_clips(set())

    def duplicate_selection(self) -> None:
        if self.ctx.selected_clips:
            self._dup(self.ctx.selected_clips)

    def select_all(self) -> None:
        self.ctx.select_clips({c.id for t in self.project.tracks for c in t.clips})

    def copy(self) -> None:
        proj = self.project
        clips = [(t, c) for t in proj.tracks for c in t.clips if c.id in self.ctx.selected_clips]
        if not clips:
            return
        base = min(c.start for _, c in clips)
        # What the clips play goes along: cutting the last clip of a pattern removes the pattern from the project,
        # and another project has neither the pattern nor the sample, nor perhaps the track with its instrument.
        ids = {c.pattern_id if isinstance(c, MidiClip) else c.sample_id for _, c in clips}
        instruments = {t.id: t.instrument.to_dict() for t, _ in clips
                       if t.instrument and t.instrument.kind in INSTRUMENT_KINDS}
        ids.update(sample for d in instruments.values() for sample in d["data"].values())
        content = {i: x.to_dict() for i in ids if (x := proj.patterns.get(i) or proj.samples.get(i))}
        self.ctx.clipboard = [{"track": t.id, "name": t.name, "clip": c.to_dict(), "rel": c.start - base,
                               "instrument": instruments.get(t.id), "content": content,
                               "project": self.ctx.doc.serial} for t, c in clips]

    def cut(self) -> None:
        self.copy()
        self.delete_selection()

    def paste(self, at: float | None = None) -> None:
        """Clips go back to the tracks they came from, the clips of a single track to the selected one if it can hold
        them. Where such a track is missing (another project), a new one is added."""
        if not self.ctx.clipboard:
            return
        from grooveborn.core.model import clip_from_dict

        at = self.ctx.engine.beat() if at is None else at
        at = snap_floor(at, self.ctx.snap) if self.ctx.snap else at
        proj, doc, items = self.project, self.ctx.doc, self.ctx.clipboard
        elsewhere = items[0]["project"] != doc.serial
        alone = len({item["track"] for item in items}) == 1
        targets: dict[tuple[str, str], Track] = {}
        renamed: dict[str, str] = {}
        new_ids = set()
        with doc.edit(tr("menu.paste"), "content"):
            for item in items:
                c = clip_from_dict(dict(item["clip"]))
                c.id = new_id()
                c.start = at + item["rel"]
                if not self._restore_content(c, item["content"], renamed if elsewhere else None):
                    continue
                want = INSTRUMENT if isinstance(c, MidiClip) else AUDIO
                key = (item["track"], want)
                if key not in targets:
                    choices = (proj.track(self.ctx.selected_track) if alone else None, proj.track(item["track"]))
                    targets[key] = next((t for t in choices if t and t.kind == want), None) or self._new_track(item, want)
                targets[key].clips.append(c)
                new_ids.add(c.id)
        self.ctx.select_clips(new_ids)

    def _new_track(self, item: dict, kind: str) -> Track:
        """A track for pasted clips whose own isn't here: with its name, and its built-in instrument and sounds."""
        t = self.ctx.doc.add_track(kind, name=item["name"])
        if kind == INSTRUMENT and item["instrument"]:
            t.instrument = Device.from_dict({**item["instrument"], "id": new_id()})
            samples, content = self.project.samples, item["content"]
            samples.update({i: Sample(**content[i]) for i in t.instrument.data.values() if i in content and i not in samples})
        return t

    def _restore_content(self, c, content: dict[str, dict], renamed: dict[str, str] | None) -> bool:
        """Bring the pattern or sample a pasted clip plays into the project if it isn't there. False: a MIDI clip
        without a pattern, which can't be pasted. `renamed` (old id -> new id) is given in another project: its pattern
        with the same id is another version of the song and may hold other notes, so the clip gets its own."""
        proj = self.project
        if not isinstance(c, MidiClip):
            if c.sample_id not in proj.samples and c.sample_id in content:
                proj.samples[c.sample_id] = Sample(**content[c.sample_id])
            return True
        notes = content.get(c.pattern_id)
        if renamed is not None and notes:
            if c.pattern_id not in renamed:
                pattern = Pattern.from_dict({**notes, "id": new_id()})
                renamed[c.pattern_id] = pattern.id
                proj.patterns[pattern.id] = pattern
            c.pattern_id = renamed[c.pattern_id]
        elif c.pattern_id not in proj.patterns and notes:
            proj.patterns[c.pattern_id] = Pattern.from_dict(notes)
        return c.pattern_id in proj.patterns

    def split_at_playhead(self) -> None:
        beat = self.ctx.engine.beat()
        for cid in list(self.ctx.selected_clips):
            self.ctx.doc.split_clip(cid, beat)

    def keyPressEvent(self, e) -> None:
        k = e.key()
        if k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selection()
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.25)
        elif k == Qt.Key.Key_Minus and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(0.8)
        else:
            super().keyPressEvent(e)

    # ---- drag & drop files ------------------------------------------------------------------------
    def _drop_paths(self, e) -> list[str]:
        if not e.mimeData().hasUrls():
            return []
        out = []
        for u in e.mimeData().urls():
            if u.host():  # file://host/share/… is a network path: never opened (rule 9)
                continue
            path = u.toLocalFile()
            if path and os.path.splitext(path)[1].lower() in AUDIO_EXT + MIDI_EXT:
                out.append(path)
        return out

    def dragEnterEvent(self, e) -> None:
        if self._drop_paths(e):
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if self._drop_paths(e):
            e.acceptProposedAction()
            self._drag = {"mode": "drop", "x": max(HEADER_W, e.position().x())}
            self.viewport().update()

    def dragLeaveEvent(self, e) -> None:
        self._drag = None
        self.viewport().update()

    def dropEvent(self, e) -> None:
        paths = self._drop_paths(e)
        self._drag = None
        if not paths:
            return
        e.acceptProposedAction()
        pos = e.position()
        row = self.row_at(pos.y())
        beat = max(0.0, snap_floor(self.xb(max(HEADER_W, pos.x())), self.ctx.snap or 1.0))
        self.filesDropped.emit(paths, row.track.id if row and row.lane is None else "", beat)
        self.viewport().update()

