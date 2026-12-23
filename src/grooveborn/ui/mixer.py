"""Mixer: one channel strip per track plus the master strip."""

from itertools import pairwise

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from grooveborn.core.devices import EFFECT_KINDS, SPECS, ParamSpec, device_spec
from grooveborn.core.model import AUDIO, BUS, INSTRUMENT, MASTER, Track
from grooveborn.i18n import tr
from grooveborn.ui import theme
from grooveborn.ui.plugins_ui import add_plugin_effect, fill_plugin_menu
from grooveborn.ui.widgets import (
    Fader,
    Knob,
    bind_value,
    context_menu,
    discard,
    elided,
    no_mnemonic,
    plain_tip,
    take_focus,
)

PAN = ParamSpec("pan", "p.pan", -1.0, 1.0, 0.0)
SEND = ParamSpec("send", "p.send", 0.0, 1.0, 0.0, "%")
WIDTH, MARGIN, PADDING = 112, 4, 3  # pixels: of a strip, around its controls, around the text in its name
SEND_WIDTH = (WIDTH - 2 * MARGIN) // 2


def fill_effect_menu(m: QMenu, ctx, track_id: str) -> None:
    """The built-in effects, and the plug-ins in a submenu: a click adds one to the track."""
    for kind in EFFECT_KINDS:
        m.addAction(tr(SPECS[kind].label), lambda k=kind: ctx.doc.add_effect(track_id, k))
    m.addSeparator()
    fill_plugin_menu(m.addMenu(tr("menu.plugins")), ctx.plugins, False,
                     lambda info: add_plugin_effect(ctx, track_id, info))


class Strip(QFrame):
    """One channel. It is built once and stays as long as its track; `show_track()` brings it up to date. Qt takes
    milliseconds to style a strip's widgets: building all of them anew froze a song with 100 tracks at every edit."""

    def __init__(self, ctx, track: Track, mixer) -> None:
        super().__init__(mixer.inner)
        self.ctx, self.mixer = ctx, mixer
        self.track, self.kind = track, track.kind
        self._head = self._effects = self._buses = None  # what the strip shows: `show_track()` compares
        self.setFixedWidth(WIDTH)
        self.setObjectName("strip")
        self.light(ctx.selected_track == track.id)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        lay.setSpacing(3)
        self.name = QPushButton(self)
        self.name.clicked.connect(lambda: ctx.select_track(self.track.id))
        lay.addWidget(self.name)
        self.inserts = QListWidget(self)
        self.inserts.setFixedHeight(52)
        self.inserts.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inserts.setToolTip(tr("menu.add_effect"))
        self.inserts.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.inserts.customContextMenuRequested.connect(self._insert_menu)
        self.inserts.itemChanged.connect(self._toggle_enabled)
        self.inserts.itemDoubleClicked.connect(lambda _i: (ctx.select_track(self.track.id), mixer.showDevices()))
        self._items: list[QListWidgetItem] = []  # one per effect
        lay.addWidget(self.inserts)
        self.add = QPushButton("+ " + tr("btn.effect"), self)
        self.add.setFixedHeight(22)
        self.add.clicked.connect(self._add_menu)
        lay.addWidget(self.add)
        self.send_knobs: dict[str, Knob] = {}  # by bus
        self.sends = QGridLayout()  # two to a row; one alone stays on the left, under those of the other strips
        self.sends.setHorizontalSpacing(0)
        self.sends.setVerticalSpacing(3)
        self.sends.setColumnMinimumWidth(1, SEND_WIDTH)
        lay.addLayout(self.sends)
        bottom = QHBoxLayout()
        bottom.setSpacing(2)
        self.fader = Fader(self)
        self.fader.setMinimumHeight(96)
        bind_value(ctx, self.fader, lambda v: setattr(self.track, "volume_db", v), tr("p.volume"))
        self.fader.valueChanged.connect(self._db_label)
        bottom.addWidget(self.fader)
        side = QVBoxLayout()
        side.setSpacing(3)
        self.pan = Knob(PAN, tr("p.pan"), self, 22)
        bind_value(ctx, self.pan, lambda v: setattr(self.track, "pan", v), tr("p.pan"))
        side.addWidget(self.pan)
        self.btns: dict[str, QPushButton] = {}
        keys = [("M", theme.MUTE), ("S", theme.SOLO)] if track.kind != MASTER else []
        if track.kind in (AUDIO, INSTRUMENT):
            keys.append(("R", theme.REC))
        for key, color in keys:
            b = QPushButton("●" if key == "R" else key, self)
            b.setCheckable(True)
            b.setFixedSize(40, 20)
            b.setStyleSheet(f"QPushButton {{ padding: 0; }} QPushButton:checked {{ background: {color}; "
                            f"color: #111; border-color: {color}; }}")
            b.clicked.connect(lambda checked, kk=key: self._toggle(kk, checked))
            side.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            self.btns[key] = b
        side.addStretch()
        self.db = QLabel(self)
        self.db.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.db.setObjectName("dim")
        side.addWidget(self.db)
        bottom.addLayout(side)
        lay.addLayout(bottom, 1)

    def light(self, on: bool) -> None:
        self.setStyleSheet(f"QFrame#strip {{ background: {theme.BG3 if on else theme.BG2}; border-radius: 6px; }}")

    # ---- what the strip shows ---------------------------------------------------------------
    def show_track(self, track: Track, buses: list[Track]) -> None:
        """Show `track` as it is now, with a send knob for each of the other `buses`. After Undo, or when a project
        opens, it is another object: the controls write to the one that was shown last."""
        self.track = track
        self._end_drags()  # this is only called between edits: one that still goes on was meant for another project
        if (head := (track.name, track.color)) != self._head:
            self._head = head
            self._show_name()
        effects = [(d.id, tr(spec.label) if (spec := device_spec(d)) else d.kind) for d in track.effects]
        if effects != self._effects:
            self._effects = effects
            self._show_effects()
        if (names := [(b.id, b.name) for b in buses if b is not track]) != self._buses:
            self._buses = names
            self._show_sends()
        self.sync()

    def let_go(self) -> None:
        """Forget the track while the strip is hidden: it may be one of a project that was closed, and nothing else keeps
        that in memory. An empty one takes its place, for a button that is still held (Alt+1 hid the mixer)."""
        self.track = Track(self.track.id, "", self.kind)
        self._end_drags()

    def _end_drags(self) -> None:
        for control in (self.fader, self.pan, *self.send_knobs.values()):
            control.let_go()

    def _show_name(self) -> None:
        name, color = self._head
        self.name.setStyleSheet(f"QPushButton {{ background: {QColor(color).name()}; color: #111; font-weight: bold; "
                                f"border: none; padding: {PADDING}px; }}")
        self.name.ensurePolished()  # its bold font is wider
        self.name.setText(no_mnemonic(elided(self.name.fontMetrics(), name, WIDTH - 2 * (MARGIN + PADDING))))
        self.name.setToolTip(plain_tip(name))
        self.name.setAccessibleName(name)  # screen readers get the whole of it

    def _show_effects(self) -> None:
        self.inserts.blockSignals(True)  # itemChanged means a click on the checkbox: it would switch the effects
        self.inserts.clear()
        self._items = [QListWidgetItem(label) for _id, label in self._effects]
        for it in self._items:
            it.setToolTip(plain_tip(it.text()))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            self.inserts.addItem(it)
        height = self.inserts.sizeHintForRow(0)
        for it in self._items:  # a row that asks for no width gets the list's, and ends in "…" where it is too long
            it.setSizeHint(QSize(1, height))
        self.inserts.blockSignals(False)

    def _show_sends(self) -> None:
        wanted, before = dict(self._buses), list(self.send_knobs)
        discard(self, self.sends, [k for bus, k in self.send_knobs.items() if bus not in wanted])
        self.send_knobs = {bus: self.send_knobs[bus] if bus in before else self._send_knob(bus) for bus in wanted}
        for i, (bus, k) in enumerate(self.send_knobs.items()):
            k.setLabel(wanted[bus])
            if before[i:i + 1] != [bus]:  # new, or in another place than before
                self.sends.addWidget(k, i // 2, i % 2)

    def _send_knob(self, bus: str) -> Knob:
        k = Knob(SEND, parent=self, diameter=20)
        k.setFixedWidth(SEND_WIDTH)
        bind_value(self.ctx, k, lambda v: self.track.sends.__setitem__(bus, v), tr("undo.send"))
        return k

    def _db_label(self, v: float) -> None:
        self.db.setText(f"{v:+.1f} dB" if v > -59.9 else "-∞ dB")

    def sync(self) -> None:
        """Only the values: volume, pan, sends, the switches."""
        t = self.track
        self.fader.setValue(t.volume_db)
        self._db_label(t.volume_db)
        self.pan.setValue(t.pan)
        for bid, k in self.send_knobs.items():
            k.setValue(t.sends.get(bid, 0.0))
        for item, d in zip(self._items, t.effects):
            item.setCheckState(Qt.CheckState.Checked if d.enabled else Qt.CheckState.Unchecked)
        for key, b in self.btns.items():
            b.blockSignals(True)
            b.setChecked({"M": t.mute, "S": t.solo, "R": t.arm}[key])
            b.blockSignals(False)

    # ---- what the user does with it ---------------------------------------------------------
    def _toggle(self, key: str, checked: bool) -> None:
        with self.ctx.doc.edit(tr("undo.track_state"), "params"):
            setattr(self.track, {"M": "mute", "S": "solo", "R": "arm"}[key], checked)

    def _device_at(self, item: QListWidgetItem | None):
        row = self.inserts.row(item) if item is not None else -1
        return self.track.device(self._effects[row][0]) if row >= 0 else None

    def _toggle_enabled(self, item: QListWidgetItem) -> None:
        d = self._device_at(item)
        on = item.checkState() == Qt.CheckState.Checked
        if d and d.enabled != on:
            with self.ctx.doc.edit(tr("undo.bypass"), "params"):
                d.enabled = on

    def _add_menu(self) -> None:
        m = context_menu(self)
        fill_effect_menu(m, self.ctx, self.track.id)
        m.exec(self.add.mapToGlobal(self.add.rect().bottomLeft()))

    def _insert_menu(self, pos) -> None:
        m = context_menu(self)
        doc, tid = self.ctx.doc, self.track.id
        if (d := self._device_at(self.inserts.itemAt(pos))) is not None:
            did = d.id
            if self.ctx.engine.plugin(did) is not None:
                m.addAction(tr("btn.editor"), lambda: self.ctx.pluginEditorRequested.emit(did))
            m.addAction(tr("menu.move_up"), lambda: doc.move_effect(tid, did, -1))
            m.addAction(tr("menu.move_down"), lambda: doc.move_effect(tid, did, 1))
            m.addAction(tr("menu.remove"), lambda: doc.remove_effect(tid, did))
            m.addSeparator()
        fill_effect_menu(m.addMenu(tr("menu.add_effect")), self.ctx, tid)
        m.exec(self.inserts.mapToGlobal(pos))

    def feed(self, levels: tuple[float, float]) -> None:
        self.fader.feed(*levels)


class MixerPanel(QWidget):
    def __init__(self, ctx, show_devices, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.showDevices = show_devices
        self.inner = QWidget()
        whole = QHBoxLayout(self.inner)
        whole.setContentsMargins(6, 6, 6, 6)
        whole.setSpacing(6)
        self.row = QHBoxLayout()  # the strips of the tracks, then those of the buses
        self.row.setSpacing(6)
        whole.addLayout(self.row)
        whole.addStretch(1)
        sep = QFrame()
        sep.setFixedWidth(1)
        sep.setStyleSheet(f"background: {theme.LINE};")
        sep.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        whole.addWidget(sep)
        self.master = Strip(ctx, ctx.project.master, self)
        whole.addWidget(self.master)
        self.strips: dict[str, Strip] = {MASTER: self.master}  # by track, as they stand
        self._lit = ctx.selected_track  # the track whose strip is highlighted
        self._behind = False  # something changed while the mixer wasn't shown
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.inner)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)
        ctx.changed.connect(self._on_changed)
        ctx.selectionChanged.connect(self._on_selection)
        self.rebuild()

    def _highlight(self) -> None:
        """Only the strips that change: Qt goes through all widgets of a strip whose style is set."""
        sel = self.ctx.selected_track
        for tid in {self._lit, sel} if self._lit != sel else ():
            if tid in self.strips:
                self.strips[tid].light(tid == sel)
        self._lit = sel

    def _on_selection(self) -> None:
        if self.isVisible():
            self._highlight()
        else:
            self._behind = True

    def _on_changed(self, scopes) -> None:
        if "live" in scopes:
            return
        if not self.isVisible():
            self._behind = True  # nobody sees it: the strips of a song that opens are built when they are first shown
            if "all" in scopes:
                for s in self.strips.values():
                    s.let_go()
        elif scopes & {"all", "structure"}:
            self.rebuild()
        else:
            for s in self.strips.values():
                s.sync()

    def showEvent(self, e) -> None:
        if self._behind:
            self.rebuild()
        super().showEvent(e)

    def rebuild(self) -> None:
        """Bring the mixer up to date with the project. A track keeps its strip; only a new one gets a new strip."""
        self._behind = False
        p = self.ctx.project
        buses = p.buses()
        tracks = [t for t in p.tracks if t.kind != BUS] + buses
        kept = {t.id: s for t in tracks if (s := self.strips.get(t.id)) is not None and s.kind == t.kind}
        discard(self, self.row, [s for tid, s in self.strips.items() if tid not in kept and s is not self.master])
        if not kept:  # a song opens. Its strips would appear one by one, first all squeezed into the window
            take_focus(self, [self.inner])
            self.inner.hide()
        self.strips = {t.id: kept[t.id] if t.id in kept else Strip(self.ctx, t, self) for t in tracks}
        self.strips[MASTER] = self.master
        reordered = False
        for i, t in enumerate(tracks):
            s = self.strips[t.id]
            s.show_track(t, buses)
            if self.row.indexOf(s) != i:
                self.row.insertWidget(i, s)  # out of its old place, if it had one
                reordered = True
        self.master.show_track(p.master, [])
        if reordered:
            self._order_tab_key()
        self._highlight()
        self.inner.show()

    def _order_tab_key(self) -> None:
        """The Tab key goes through the strips as they stand: Qt puts a new widget last, and leaves a moved one where it
        was."""
        fields = [w for s in self.strips.values() for w in (s.name, s.inserts, s.add, *s.btns.values())]
        for before, after in pairwise(fields):
            QWidget.setTabOrder(before, after)

    def feed(self, levels: dict) -> None:
        if not self.isVisible():
            return
        for tid, s in self.strips.items():
            lv = levels.get(tid)
            if lv:
                s.feed(lv)
