"""Mixer: one channel strip per track plus the master strip."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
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
from grooveborn.ui.widgets import Fader, Knob, bind_value, clear_layout, plain_tip

PAN = ParamSpec("pan", "p.pan", -1.0, 1.0, 0.0)
SEND = ParamSpec("send", "p.send", 0.0, 1.0, 0.0, "%")


def effect_menu(parent, on_pick, ctx=None, track_id: str = "") -> QMenu:
    m = QMenu(parent)
    for kind in EFFECT_KINDS:
        m.addAction(tr(SPECS[kind].label), lambda k=kind: on_pick(k))
    if ctx is not None and track_id:
        from grooveborn.ui.plugins_ui import add_plugin_effect, fill_plugin_menu

        m.addSeparator()
        sub = m.addMenu(tr("menu.plugins"))
        fill_plugin_menu(sub, ctx.plugins, False, lambda info: add_plugin_effect(ctx, track_id, info))
    return m


class Strip(QFrame):
    def __init__(self, ctx, track: Track, mixer) -> None:
        super().__init__()
        self.ctx, self.track, self.mixer = ctx, track, mixer
        self.setFixedWidth(108)
        self.setObjectName("strip")
        self.light(ctx.selected_track == track.id)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(3)
        name = QPushButton(track.name)
        name.setToolTip(plain_tip(track.name))
        name.setStyleSheet(f"QPushButton {{ background: {QColor(track.color).name()}; color: #111; font-weight: bold; "
                           f"border: none; padding: 3px; }}")
        name.clicked.connect(lambda: ctx.select_track(track.id))
        lay.addWidget(name)
        self.inserts = QListWidget()
        self.inserts.setFixedHeight(52)
        self.inserts.setToolTip(tr("menu.add_effect"))
        self.inserts.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.inserts.customContextMenuRequested.connect(self._insert_menu)
        self.inserts.itemChanged.connect(self._toggle_enabled)
        self.inserts.itemDoubleClicked.connect(lambda _i: (ctx.select_track(track.id), mixer.showDevices()))
        for d in track.effects:
            ds = device_spec(d)
            it = QListWidgetItem(tr(ds.label) if ds else d.kind)
            it.setData(Qt.ItemDataRole.UserRole, d.id)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if d.enabled else Qt.CheckState.Unchecked)
            self.inserts.addItem(it)
        lay.addWidget(self.inserts)
        add = QPushButton("+ " + tr("btn.effect"))
        add.setFixedHeight(22)
        add.clicked.connect(lambda: effect_menu(self, lambda k: ctx.doc.add_effect(track.id, k), ctx, track.id).exec(
            add.mapToGlobal(add.rect().bottomLeft())))
        lay.addWidget(add)
        self.send_knobs: dict[str, Knob] = {}
        if track.kind != MASTER:
            buses = [b for b in ctx.project.buses() if b.id != track.id]
            row = None
            for i, b in enumerate(buses):
                if i % 2 == 0:
                    row = QHBoxLayout()
                    row.setSpacing(0)
                    lay.addLayout(row)
                k = Knob(SEND, b.name, diameter=20)
                k.setFixedWidth(48)
                k.setValue(track.sends.get(b.id, 0.0))
                bind_value(ctx, k, lambda v, bid=b.id: track.sends.__setitem__(bid, v), tr("undo.send"))
                row.addWidget(k)
                self.send_knobs[b.id] = k
            if row is not None and len(buses) % 2:
                row.addStretch()
        bottom = QHBoxLayout()
        bottom.setSpacing(2)
        self.fader = Fader()
        self.fader.setMinimumHeight(96)
        self.fader.setValue(track.volume_db)
        bind_value(ctx, self.fader, lambda v: setattr(track, "volume_db", v), tr("p.volume"))
        self.fader.valueChanged.connect(self._db_label)
        bottom.addWidget(self.fader)
        side = QVBoxLayout()
        side.setSpacing(3)
        self.pan = Knob(PAN, tr("p.pan"), diameter=22)
        self.pan.setValue(track.pan)
        bind_value(ctx, self.pan, lambda v: setattr(track, "pan", v), tr("p.pan"))
        side.addWidget(self.pan)
        self.btns = {}
        keys = [("M", theme.MUTE), ("S", theme.SOLO)] if track.kind != MASTER else []
        if track.kind in (AUDIO, INSTRUMENT):
            keys.append(("R", theme.REC))
        for key, color in keys:
            b = QPushButton("●" if key == "R" else key)
            b.setCheckable(True)
            b.setFixedSize(40, 20)
            b.setStyleSheet(f"QPushButton {{ padding: 0; }} QPushButton:checked {{ background: {color}; "
                            f"color: #111; border-color: {color}; }}")
            b.clicked.connect(lambda checked, kk=key: self._toggle(kk, checked))
            side.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            self.btns[key] = b
        side.addStretch()
        self.db = QLabel()
        self.db.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.db.setObjectName("dim")
        side.addWidget(self.db)
        bottom.addLayout(side)
        lay.addLayout(bottom, 1)
        self.sync()

    def light(self, on: bool) -> None:
        self.setStyleSheet(f"QFrame#strip {{ background: {theme.BG3 if on else theme.BG2}; border-radius: 6px; }}")

    def _db_label(self, v: float) -> None:
        self.db.setText(f"{v:+.1f} dB" if v > -59.9 else "-∞ dB")

    def sync(self) -> None:
        t = self.track
        self.fader.setValue(t.volume_db)
        self._db_label(t.volume_db)
        self.pan.setValue(t.pan)
        for bid, k in self.send_knobs.items():
            k.setValue(t.sends.get(bid, 0.0))
        for key, b in self.btns.items():
            b.blockSignals(True)
            b.setChecked({"M": t.mute, "S": t.solo, "R": t.arm}[key])
            b.blockSignals(False)

    def _toggle(self, key: str, checked: bool) -> None:
        with self.ctx.doc.edit(tr("undo.track_state"), "params"):
            setattr(self.track, {"M": "mute", "S": "solo", "R": "arm"}[key], checked)

    def _toggle_enabled(self, item: QListWidgetItem) -> None:
        did = item.data(Qt.ItemDataRole.UserRole)
        d = self.track.device(did)
        on = item.checkState() == Qt.CheckState.Checked
        if d and d.enabled != on:
            with self.ctx.doc.edit(tr("undo.bypass"), "params"):
                d.enabled = on

    def _insert_menu(self, pos) -> None:
        item = self.inserts.itemAt(pos)
        m = QMenu(self)
        doc, tid = self.ctx.doc, self.track.id
        if item:
            did = item.data(Qt.ItemDataRole.UserRole)
            if self.ctx.engine.plugin(did) is not None:
                m.addAction(tr("btn.editor"), lambda: self.ctx.pluginEditorRequested.emit(did))
            m.addAction(tr("menu.move_up"), lambda: doc.move_effect(tid, did, -1))
            m.addAction(tr("menu.move_down"), lambda: doc.move_effect(tid, did, 1))
            m.addAction(tr("menu.remove"), lambda: doc.remove_effect(tid, did))
            m.addSeparator()
        sub = effect_menu(m, lambda k: doc.add_effect(tid, k), self.ctx, tid)
        sub.setTitle(tr("menu.add_effect"))
        m.addMenu(sub)
        m.exec(self.inserts.mapToGlobal(pos))

    def feed(self, levels: tuple[float, float]) -> None:
        self.fader.feed(*levels)


class MixerPanel(QWidget):
    def __init__(self, ctx, show_devices, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.showDevices = show_devices
        self.strips: dict[str, Strip] = {}
        self._lit = ""  # the track whose strip is highlighted
        self.inner = QWidget()
        self.row = QHBoxLayout(self.inner)
        self.row.setContentsMargins(6, 6, 6, 6)
        self.row.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.inner)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)
        ctx.changed.connect(self._on_changed)
        ctx.selectionChanged.connect(self._highlight)
        self.rebuild()

    def _highlight(self) -> None:
        """Only the strips that change: Qt goes through all widgets of a strip whose style is set."""
        sel = self.ctx.selected_track
        for tid in {self._lit, sel} if self._lit != sel else ():
            if tid in self.strips:
                self.strips[tid].light(tid == sel)
        self._lit = sel

    def _on_changed(self, scopes) -> None:
        if "live" in scopes:
            return
        if scopes & {"all", "structure"}:
            self.rebuild()
        else:
            for s in self.strips.values():
                s.sync()

    def rebuild(self) -> None:
        clear_layout(self, self.row)
        self.strips.clear()
        self._lit = self.ctx.selected_track
        p = self.ctx.project
        for t in [x for x in p.tracks if x.kind != BUS] + p.buses():
            s = Strip(self.ctx, t, self)
            self.strips[t.id] = s
            self.row.addWidget(s)
        self.row.addStretch(1)
        sep = QFrame()
        sep.setFixedWidth(1)
        sep.setStyleSheet(f"background: {theme.LINE};")
        sep.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.row.addWidget(sep)
        m = Strip(self.ctx, p.master, self)
        self.strips["master"] = m
        self.row.addWidget(m)

    def feed(self, levels: dict) -> None:
        if not self.isVisible():
            return
        for tid, s in self.strips.items():
            lv = levels.get(tid)
            if lv:
                s.feed(lv)

