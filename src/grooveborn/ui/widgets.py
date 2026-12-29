"""Custom painted widgets: Knob, Fader+meter, level meter, vector icons."""

import html
import math
from collections.abc import Callable, Iterable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTranslator, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QLayout, QMenu, QMessageBox, QSizePolicy, QWidget

from grooveborn import APP_NAME
from grooveborn.core.devices import ParamSpec, format_value
from grooveborn.i18n import tr
from grooveborn.ui import theme

# Text from files (track, sample, plug-in and parameter names; errors quoting them) is shown only through these.
# Qt renders text that looks like HTML in labels, tooltips and message boxes, and a crafted name such as
# `<img src="//host/x.png">` would make it load that picture from another computer (rule 9, ui.md).


def take_focus(owner: QWidget, widgets: Iterable[QWidget]) -> None:
    """Before `widgets` of a panel are hidden: if one of them has the focus, or gets it back when a dialog closes, the
    panel takes it. Hiding a focused widget passes the focus down the tab chain to the tempo box, where Space and the
    keyboard piano would type."""
    focused = owner.window().focusWidget()
    if focused is not None and any(w is focused or w.isAncestorOf(focused) for w in widgets):
        owner.setFocus(Qt.FocusReason.OtherFocusReason)


def discard(owner: QWidget, layout: QLayout, widgets: Iterable[QWidget]) -> None:
    """Take widgets (mixer strips, devices) out of a panel's layout for good. They are hidden, because deleteLater() waits
    for the event loop and until then they would still be drawn behind the new ones. They keep their parent until then:
    Qt would style all of their children anew without it."""
    widgets = list(widgets)
    take_focus(owner, widgets)
    for w in widgets:
        if (last := w.focusWidget()) is not None:
            last.clearFocus()  # else a panel that is shown again gives the focus back to it
        layout.removeWidget(w)
        w.hide()
        w.deleteLater()


def clear_layout(owner: QWidget, layout: QLayout) -> None:
    """Remove everything from a panel's row before it is filled again."""
    discard(owner, layout, [w for i in range(layout.count()) if (w := layout.itemAt(i).widget()) is not None])
    while layout.count():
        layout.takeAt(0)  # the stretch


def context_menu(parent: QWidget) -> QMenu:
    """A menu that is deleted when it closes. With a parent alone, every one that was ever opened stays in memory."""
    m = QMenu(parent)
    m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    return m


def elided(fm: QFontMetrics, text: str, width: float) -> str:
    """`text`, ending in "…" where it would pass `width` pixels. Only as much as could fit is measured (hardly a letter is
    narrower than 2 pixels): names come from files, and a long one can take milliseconds, for every clip of a repaint."""
    room = max(0, int(width)) // 2 + 8
    return fm.elidedText(text if len(text) <= room else text[:room] + "…", Qt.TextElideMode.ElideRight, int(width))


class ElidedLabel(QLabel):
    """A plain-text label that takes the room it gets: a long name ends in "…" (and is whole in the tooltip) instead of
    making the window as wide as itself."""

    def __init__(self) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._whole = ""

    def setText(self, text: str) -> None:
        self._whole = text
        self._fit()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def _fit(self) -> None:
        shown = elided(self.fontMetrics(), self._whole, self.width())
        super().setText(shown)
        self.setToolTip("" if shown == self._whole else plain_tip(self._whole))


def plain_label(text: str = "") -> QLabel:
    """A QLabel that always shows its text as written, never as HTML."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def plain_tip(text: str) -> str:
    """Tooltip text shown as written: escaped inside a paragraph that keeps line breaks and doesn't wrap."""
    return f"<p style='white-space:pre'>{html.escape(text)}</p>" if text else ""


def no_mnemonic(text: str) -> str:
    """Text of a button, checkbox or menu entry shown as written. Qt takes "&" for the mark of a shortcut key: a track
    "Drums & Bass" was shown without it, and Alt+Space clicked its button."""
    return text.replace("&", "&&")


class ButtonTexts(QTranslator):
    """The buttons that Qt names itself (`StandardButton`, in dialogs and message boxes) in the app's language: Qt has no
    Armenian, and its Russian would follow the system, not the app."""

    def translate(self, context: str, text: str, disambiguation: str | None = None, n: int = -1) -> str | None:
        if context != "QPlatformTheme":
            return None
        texts = {"OK": tr("btn.ok"), "Cancel": tr("btn.cancel"), "&Yes": tr("btn.yes"), "&No": tr("btn.no"),
                 "Save": tr("btn.save"), "Discard": tr("btn.discard"), "Close": tr("btn.close")}
        return texts.get(text)

    def isEmpty(self) -> bool:
        return False


def show_message(parent: QWidget | None, icon: QMessageBox.Icon, text: str) -> None:
    """A message box that shows `text` as written (the static QMessageBox helpers guess HTML)."""
    box = QMessageBox(icon, APP_NAME, text, QMessageBox.StandardButton.Ok, parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.exec()

# ---- icons ------------------------------------------------------------------------

def icon(name: str, color: str = theme.TEXT, size: int = 32) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = QColor(color)
    s = size / 32.0
    p.scale(s, s)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    if name == "play":
        path = QPainterPath(QPointF(10, 7))
        path.lineTo(25, 16)
        path.lineTo(10, 25)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "pause":
        p.drawRoundedRect(QRectF(9, 7, 5, 18), 1, 1)
        p.drawRoundedRect(QRectF(18, 7, 5, 18), 1, 1)
    elif name == "stop":
        p.drawRoundedRect(QRectF(9, 9, 14, 14), 2, 2)
    elif name == "record":
        p.drawEllipse(QPointF(16, 16), 7.5, 7.5)
    elif name == "start":
        p.drawRect(QRectF(8, 8, 3, 16))
        path = QPainterPath(QPointF(24, 8))
        path.lineTo(12, 16)
        path.lineTo(24, 24)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "loop":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(6, 9, 20, 14), 30 * 16, 300 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        path = QPainterPath(QPointF(22, 6))
        path.lineTo(28, 11)
        path.lineTo(21, 14)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "punch":  # a take between two brackets
        p.drawEllipse(QPointF(16, 16), 5, 5)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 2.4))
        p.drawPolyline([QPointF(10, 7), QPointF(6, 7), QPointF(6, 25), QPointF(10, 25)])
        p.drawPolyline([QPointF(22, 7), QPointF(26, 7), QPointF(26, 25), QPointF(22, 25)])
    elif name == "metronome":
        path = QPainterPath(QPointF(12, 6))
        path.lineTo(20, 6)
        path.lineTo(25, 26)
        path.lineTo(7, 26)
        path.closeSubpath()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 2.2))
        p.drawPath(path)
        p.drawLine(QPointF(16, 22), QPointF(23, 9))
    elif name == "keyboard":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 2))
        p.drawRoundedRect(QRectF(4, 9, 24, 15), 2, 2)
        for x in (10, 16, 22):
            p.drawLine(QPointF(x, 9), QPointF(x, 24))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        for x in (8, 14, 20):
            p.drawRect(QRectF(x, 9, 3.5, 8))
    elif name == "plus":
        p.drawRect(QRectF(14, 7, 4, 18))
        p.drawRect(QRectF(7, 14, 18, 4))
    elif name == "logo":
        draw_logo(p, 32)
    p.end()
    return QIcon(pm)


def draw_logo(p: QPainter, size: float) -> None:
    """Grooveborn mark: warm gradient tile with a "G" whose crossbar is a sound wave."""
    k = size / 256.0
    p.save()
    p.scale(k, k)
    g = QLinearGradient(0, 0, 256, 256)
    g.setColorAt(0, QColor("#ffa53d"))
    g.setColorAt(0.55, QColor("#ff5a5f"))
    g.setColorAt(1, QColor("#c2257a"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)
    pen = QPen(QColor("#ffffff"), 22, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    r = 74
    p.drawArc(QRectF(128 - r, 128 - r, 2 * r, 2 * r), 40 * 16, 285 * 16)
    end_x = 128 + r * math.cos(math.radians(325))
    end_y = 128 - r * math.sin(math.radians(325))
    path = QPainterPath(QPointF(112, 128))
    for i in range(1, 41):  # the crossbar: one cycle of a sound wave, then the G's spur
        x = 112 + i * (end_x - 112) / 40
        path.lineTo(QPointF(x, 128 - 12 * math.sin(i / 40 * 2 * math.pi)))
    path.lineTo(QPointF(end_x, end_y))
    p.drawPath(path)
    p.restore()


def app_icon() -> QIcon:
    ic = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_logo(p, sz)
        p.end()
        ic.addPixmap(pm)
    return ic


# ---- knob --------------------------------------------------------------------------

class Knob(QWidget):
    valueChanged = Signal(float)
    pressed = Signal()
    released = Signal()
    contextRequested = Signal(object)

    def __init__(self, spec: ParamSpec, label: str = "", parent=None, diameter: int = 34) -> None:
        super().__init__(parent)
        self.spec = spec
        self.label = label or tr(spec.label)
        self.d = diameter
        self._value = spec.default
        self._drag = None
        self.color = QColor(theme.ACCENT)
        self.setFixedSize(max(60, diameter + 24), diameter + 32)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.contextRequested.emit(self.mapToGlobal(pos)))
        self._update_tip()

    def value(self) -> float:
        return self._value

    def setValue(self, v: float) -> None:
        v = self.spec.clamp(v)
        if v != self._value:
            self._value = v
            self._update_tip()
            self.update()

    def setLabel(self, label: str) -> None:
        if (label := label or tr(self.spec.label)) != self.label:
            self.label = label
            self._update_tip()
            self.update()

    def let_go(self) -> None:
        """End a drag without a release: another project took the place of the one it was changing."""
        self._drag = None

    def _update_tip(self) -> None:
        self.setToolTip(plain_tip(f"{self.label}: {format_value(self.spec, self._value, tr)}"))

    def _emit(self, v: float) -> None:
        v = self.spec.clamp(v)
        if v != self._value:
            self._value = v
            self._update_tip()
            self.update()
            self.valueChanged.emit(v)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = (e.position().y(), self.spec.to_norm(self._value))
            self.pressed.emit()

    def mouseMoveEvent(self, e) -> None:
        if self._drag is None:
            return
        y0, n0 = self._drag
        sens = 800.0 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 160.0
        if self.spec.scale == "choice":
            sens = 30.0 * (self.spec.hi - self.spec.lo + 1)
        self._emit(self.spec.from_norm(n0 + (y0 - e.position().y()) / sens))

    def mouseReleaseEvent(self, e) -> None:
        if self._drag is not None:
            self._drag = None
            self.released.emit()

    def mouseDoubleClickEvent(self, e) -> None:
        self.pressed.emit()
        self._emit(self.spec.default)
        self.released.emit()

    def wheelEvent(self, e) -> None:
        steps = e.angleDelta().y() / 120.0
        if not steps:
            return
        self.pressed.emit()
        if self.spec.scale in ("choice", "int"):
            self._emit(self._value + (1 if steps > 0 else -1))
        else:
            self._emit(self.spec.from_norm(self.spec.to_norm(self._value) + steps * 0.02))
        self.released.emit()
        e.accept()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        r = QRectF((w - self.d) / 2, 3, self.d, self.d)
        start, span = 225.0, -270.0
        p.setPen(QPen(QColor(theme.BG4), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(r.adjusted(2, 2, -2, -2), int(start * 16), int(span * 16))
        n = self.spec.to_norm(self._value)
        bipolar = self.spec.lo < 0 < self.spec.hi and self.spec.scale != "choice"
        n0 = self.spec.to_norm(0.0) if bipolar else 0.0
        p.setPen(QPen(self.color, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(r.adjusted(2, 2, -2, -2), int((start + span * n0) * 16), int(span * (n - n0) * 16))
        ang = math.radians(start + span * n)
        c = r.center()
        p.setPen(QPen(QColor(theme.TEXT), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(c.x() + math.cos(ang) * self.d * 0.12, c.y() - math.sin(ang) * self.d * 0.12),
                   QPointF(c.x() + math.cos(ang) * self.d * 0.36, c.y() - math.sin(ang) * self.d * 0.36))
        p.setPen(QColor(theme.TEXT_DIM))
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        p.drawText(QRectF(0, self.d + 3, w, 13), Qt.AlignmentFlag.AlignCenter, elided(p.fontMetrics(), self.label, w))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(0, self.d + 15, w, 13), Qt.AlignmentFlag.AlignCenter,
                   format_value(self.spec, self._value, tr))


# ---- meters & fader --------------------------------------------------------------------

def _db(v: float) -> float:
    return 20 * math.log10(v) if v > 1e-6 else -120.0


class _MeterState:
    def __init__(self) -> None:
        self.l = self.r = -120.0

    def feed(self, l: float, r: float, dt: float = 0.033) -> None:
        fall = 28.0 * dt
        self.l = max(_db(l), self.l - fall)
        self.r = max(_db(r), self.r - fall)


def _meter_brush(rect: QRectF, vertical: bool) -> QLinearGradient:
    g = QLinearGradient(rect.bottomLeft(), rect.topLeft()) if vertical else QLinearGradient(rect.topLeft(), rect.topRight())
    g.setColorAt(0.0, QColor("#2fbf71"))
    g.setColorAt(0.72, QColor("#a7e04b"))
    g.setColorAt(0.88, QColor("#ffd23f"))
    g.setColorAt(1.0, QColor("#ff4757"))
    return g


class LevelMeter(QWidget):
    """Horizontal stereo meter (-60..+6 dB)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = _MeterState()
        self.setFixedSize(68, 16)

    def feed(self, l: float, r: float) -> None:
        old = (self.state.l, self.state.r)
        self.state.feed(l, r)
        if (self.state.l, self.state.r) != old:
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0, 1, 0, -1)
        p.fillRect(r, QColor(theme.BG3))
        brush = _meter_brush(r, False)
        h = (r.height() - 2) / 2
        for i, v in enumerate((self.state.l, self.state.r)):
            n = max(0.0, min(1.0, (v + 60) / 66))
            p.fillRect(QRectF(r.left(), r.top() + 1 + i * (h + 1), r.width() * n, h - 0.5), brush)
        p.setPen(QColor(theme.BG))
        x0 = r.left() + r.width() * 60 / 66
        p.drawLine(QPointF(x0, r.top()), QPointF(x0, r.bottom()))


class Fader(QWidget):
    """Vertical volume fader (-60..+6 dB) with a built-in stereo peak meter."""

    valueChanged = Signal(float)
    pressed = Signal()
    released = Signal()
    MIN_DB, MAX_DB = -60.0, 6.0

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._db = 0.0
        self.meter = _MeterState()
        self._drag = None
        self.setMinimumHeight(120)
        self.setFixedWidth(42)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setToolTip(tr("tip.fader"))

    def value(self) -> float:
        return self._db

    def setValue(self, db: float) -> None:
        db = max(self.MIN_DB, min(self.MAX_DB, db))
        if db != self._db:
            self._db = db
            self.update()

    def let_go(self) -> None:
        """End a drag without a release: another project took the place of the one it was changing."""
        self._drag = None

    def feed(self, l: float, r: float) -> None:
        old = (self.meter.l, self.meter.r)
        self.meter.feed(l, r)
        if (self.meter.l, self.meter.r) != old:
            self.update()

    def _track(self) -> QRectF:
        return QRectF(8, 8, 10, self.height() - 16)

    def _norm(self, db: float) -> float:
        return ((db - self.MIN_DB) / (self.MAX_DB - self.MIN_DB)) ** 1.6

    def _from_norm(self, n: float) -> float:
        n = max(0.0, min(1.0, n))
        return self.MIN_DB + n ** (1 / 1.6) * (self.MAX_DB - self.MIN_DB)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = (e.position().y(), self._norm(self._db))
            self.pressed.emit()

    def mouseMoveEvent(self, e) -> None:
        if self._drag is None:
            return
        y0, n0 = self._drag
        sens = 4.0 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
        n = n0 + (y0 - e.position().y()) / (self._track().height() * sens)
        db = round(self._from_norm(n), 1)
        if db != self._db:
            self._db = db
            self.update()
            self.valueChanged.emit(db)

    def mouseReleaseEvent(self, _e) -> None:
        if self._drag is not None:
            self._drag = None
            self.released.emit()

    def mouseDoubleClickEvent(self, _e) -> None:
        self.pressed.emit()
        self._db = 0.0
        self.update()
        self.valueChanged.emit(0.0)
        self.released.emit()

    def wheelEvent(self, e) -> None:
        d = e.angleDelta().y() / 120.0
        if d:
            self.pressed.emit()
            self._db = max(self.MIN_DB, min(self.MAX_DB, round(self._db + d * 0.5, 1)))
            self.update()
            self.valueChanged.emit(self._db)
            self.released.emit()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        tr_ = self._track()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.BG4))  # not BG3: the strip of the selected track is painted with it
        p.drawRoundedRect(tr_, 3, 3)
        # meter
        mr = QRectF(26, 8, 14, self.height() - 16)
        p.fillRect(mr, QColor(theme.BG4))
        brush = _meter_brush(mr, True)
        for i, v in enumerate((self.meter.l, self.meter.r)):
            n = self._norm(max(self.MIN_DB, min(self.MAX_DB, v)))
            h = mr.height() * n if v > self.MIN_DB else 0
            p.fillRect(QRectF(mr.left() + i * 7.5, mr.bottom() - h, 6.5, h), brush)
        # 0 dB mark
        y0 = tr_.bottom() - tr_.height() * self._norm(0.0)
        p.setPen(QPen(QColor(theme.TEXT_DIM), 1))
        p.drawLine(QPointF(2, y0), QPointF(22, y0))
        # handle
        y = tr_.bottom() - tr_.height() * self._norm(self._db)
        p.setPen(QPen(QColor(theme.BG), 1))
        p.setBrush(QColor(theme.TEXT))
        p.drawRoundedRect(QRectF(2, y - 6, 22, 12), 3, 3)
        p.setPen(QPen(QColor(theme.ACCENT), 2))
        p.drawLine(QPointF(5, y), QPointF(21, y))


class ColorStrip(QWidget):
    def __init__(self, color: str, parent=None) -> None:
        super().__init__(parent)
        self.color = QColor(color)
        self.setFixedHeight(4)

    def paintEvent(self, _e) -> None:
        QPainter(self).fillRect(self.rect(), self.color)


def bind_value(ctx, widget, apply: Callable[[float], None], label: str, scope: str = "params") -> None:
    """Connect a Knob/Fader to the document with one undo step per gesture."""

    def on_press():
        ctx.doc.begin(label)

    def on_change(v: float):
        apply(v)
        if ctx.doc.in_transaction:
            ctx.live_update(scope)
        else:
            ctx.doc.begin(label)
            ctx.doc.commit(scope)

    def on_release():
        if ctx.doc.in_transaction:
            ctx.doc.commit(scope)

    widget.pressed.connect(on_press)
    widget.valueChanged.connect(on_change)
    widget.released.connect(on_release)


def size_hint(w: int, h: int) -> QSize:
    return QSize(w, h)
