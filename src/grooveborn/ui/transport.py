"""Transport toolbar: play/stop/record, loop, metronome, tempo, position, snap, tools."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QMenu,
    QSizePolicy,
    QSpinBox,
    QToolBar,
    QToolButton,
    QWidget,
)

from grooveborn.core.tempo import MAX_BPM
from grooveborn.core.timeline import format_position, format_time
from grooveborn.i18n import tr
from grooveborn.ui import theme
from grooveborn.ui.context import SNAP_LABELS, SNAP_VALUES
from grooveborn.ui.widgets import LevelMeter, icon

TEMPOS, NUMERATORS = (20.0, 300.0), (1, 16)  # what the boxes offer


class TransportBar(QToolBar):
    def __init__(self, ctx, actions: dict, count_menu: QMenu, parent=None) -> None:
        super().__init__(tr("toolbar.transport"), parent)
        self.ctx = ctx
        self.setMovable(False)
        self.setIconSize(QSize(18, 18))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        for key in ("to_start", "play", "stop", "record"):
            self.addAction(actions[key])
        rec_btn = self.widgetForAction(actions["record"])
        if rec_btn:
            rec_btn.setObjectName("rec")
        self.addSeparator()
        for key in ("loop", "punch", "metronome", "keyboard"):
            self.addAction(actions[key])
        self.widgetForAction(actions["punch"]).setObjectName("rec")  # red when it is on, like the record button
        click = self.widgetForAction(actions["metronome"])  # its arrow opens the count-in
        click.setMenu(count_menu)
        click.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.addSeparator()
        self.bpm = QDoubleSpinBox()
        self.bpm.setRange(*TEMPOS)
        self.bpm.setDecimals(2)
        self.bpm.setSuffix(" BPM")
        self.bpm.setMaximumWidth(96)  # the whole bar has to fit on a screen 1366 pixels wide, in every language
        self.bpm.setKeyboardTracking(False)
        self.bpm.setToolTip(tr("tip.tempo"))
        self.bpm.valueChanged.connect(self._set_bpm)
        self.addWidget(self.bpm)
        self.num = QSpinBox()
        self.num.setRange(*NUMERATORS)
        self.num.setToolTip(tr("tip.signature"))
        self.den = QComboBox()
        for d in (2, 4, 8, 16):
            self.den.addItem(str(d), d)
        self.num.valueChanged.connect(self._set_sig)
        self.den.currentIndexChanged.connect(self._set_sig)
        self.addWidget(self.num)
        slash = QLabel("/")
        self.addWidget(slash)
        self.addWidget(self.den)
        self.addSeparator()
        self.pos_label = QLabel("1.1.000")
        self.pos_label.setObjectName("lcd")
        self.pos_label.setMinimumWidth(88)
        self.pos_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.time_label = QLabel("0:00.000")
        self.time_label.setObjectName("lcd")
        self.time_label.setMinimumWidth(84)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.addWidget(self.pos_label)
        self.addWidget(self.time_label)
        self.addSeparator()
        lab = QLabel(tr("label.snap"))
        self.addWidget(lab)
        self.snap = QComboBox()
        for v, key in zip(SNAP_VALUES, SNAP_LABELS):
            self.snap.addItem(tr(key), v)
        self.snap.setCurrentIndex(SNAP_VALUES.index(1.0))
        self.snap.currentIndexChanged.connect(lambda i: setattr(ctx, "snap", self.snap.itemData(i)))
        self.addWidget(self.snap)
        self.addSeparator()
        self.tools = QButtonGroup(self)
        for tool, key, sc in (("select", "tool.select", "V"), ("draw", "tool.draw", "B"),
                              ("erase", "tool.erase", "E"), ("split", "tool.split", "C")):
            b = QToolButton()
            b.setText(tr(key))
            b.setCheckable(True)
            b.setToolTip(f"{tr(key)} ({sc})")
            b.setChecked(tool == "select")
            b.clicked.connect(lambda _c=False, t=tool: ctx.set_tool(t))
            self.tools.addButton(b)
            b.setProperty("tool", tool)
            self.addWidget(b)
        ctx.toolChanged.connect(self._tool_changed)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        spacer.setStyleSheet("background: transparent;")
        self.addWidget(spacer)
        self.cpu = QLabel("CPU 0%")
        self.cpu.setObjectName("dim")
        self.cpu.setToolTip(tr("tip.cpu"))
        self.addWidget(self.cpu)
        self.meter = LevelMeter()
        self.meter.setToolTip(tr("tip.master_meter"))
        self.addWidget(self.meter)
        ctx.changed.connect(self.sync)
        self.sync({"all"})

    def _tool_changed(self, tool: str) -> None:
        for b in self.tools.buttons():
            b.setChecked(b.property("tool") == tool)

    def sync(self, scopes) -> None:
        if "live" in scopes and "transport" not in scopes:
            return
        p = self.ctx.project
        automated = bool(p.tempo_points)
        self.bpm.setReadOnly(automated)
        self.bpm.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons if automated
                                  else QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        self.bpm.setToolTip(tr("tip.tempo_automated") if automated else tr("tip.tempo"))
        bpm = self.ctx.engine.tempo_now() if automated else p.bpm
        # An imported song may be outside what the boxes offer: they widen, and never show (or set) another value.
        for box, v, lo, hi in ((self.bpm, bpm, TEMPOS[0], MAX_BPM if automated else TEMPOS[1]),
                               (self.num, p.numerator, *NUMERATORS)):
            if "all" in scopes or not box.hasFocus():  # another project's tempo shows even while this one is typed
                box.blockSignals(True)
                box.setRange(min(lo, v), max(hi, v))
                box.setValue(v)
                box.blockSignals(False)
        self.den.blockSignals(True)
        if self.den.findData(p.denominator) < 0:
            self.den.addItem(str(p.denominator), p.denominator)
        self.den.setCurrentIndex(self.den.findData(p.denominator))
        self.den.blockSignals(False)

    def _set_bpm(self, v: float) -> None:
        p = self.ctx.project
        if p.tempo_points:  # the tempo lane owns the tempo
            return
        if abs(p.bpm - v) > 1e-6:
            with self.ctx.doc.edit(tr("tip.tempo"), "transport"):
                p.bpm = v  # the engine keeps the musical position

    def _set_sig(self, *_a) -> None:
        p = self.ctx.project
        num, den = self.num.value(), self.den.currentData()
        if (num, den) != (p.numerator, p.denominator):
            with self.ctx.doc.edit(tr("tip.signature"), "transport"):
                p.numerator, p.denominator = num, den

    def tick(self, master_levels) -> None:
        eng = self.ctx.engine
        p = self.ctx.project
        left = eng.count_beats
        self.pos_label.setText(f"– {left}" if left else format_position(eng.beat(), p.beats_per_bar(), p.denominator))
        self.time_label.setText(format_time(eng.seconds()))
        load = eng.cpu * 100
        self.cpu.setText(f"CPU {load:.0f}%")
        self.cpu.setStyleSheet(f"color: {theme.REC if load > 80 else theme.TEXT_DIM}; background: transparent;")
        if master_levels:
            self.meter.feed(*master_levels)
        if p.tempo_points and not self.bpm.hasFocus():
            self.bpm.blockSignals(True)
            self.bpm.setValue(eng.tempo_now())
            self.bpm.blockSignals(False)

    def set_playing(self, playing: bool, play_action) -> None:
        play_action.setIcon(icon("pause" if playing else "play"))
