"""Device panel: the selected track's instrument and effect chain."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from grooveborn.audio.samples import AUDIO_EXTENSIONS
from grooveborn.core.devices import DRUM_PADS, PLUGIN, SPECS, automatable_params, device_spec
from grooveborn.core.model import Device, Track
from grooveborn.core.presets import SYNTH_PRESETS
from grooveborn.i18n import tr
from grooveborn.ui import theme
from grooveborn.ui.mixer import fill_effect_menu
from grooveborn.ui.plugins_ui import plugin_error_text
from grooveborn.ui.widgets import (
    ElidedLabel,
    Knob,
    bind_value,
    clear_layout,
    context_menu,
    no_mnemonic,
    plain_label,
    plain_tip,
)

SYNTH_GROUPS = (
    ("grp.osc", ("osc1_wave", "osc2_wave", "osc2_semi", "osc2_fine", "osc_mix")),
    ("grp.amp", ("amp_a", "amp_d", "amp_s", "amp_r")),
    ("grp.filter", ("flt_type", "cutoff", "reso", "flt_env")),
    ("grp.fenv", ("flt_a", "flt_d", "flt_s", "flt_r")),
    ("grp.out", ("gain",)),
)


def _box(title: str) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("box")
    f.setStyleSheet(f"QFrame#box {{ background: {theme.BG2}; border: 1px solid {theme.LINE}; border-radius: 8px; }}")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(8, 6, 8, 6)
    lay.setSpacing(4)
    if title:
        lab = plain_label(title)
        lab.setStyleSheet(f"color: {theme.TEXT_DIM}; font-weight: bold; background: transparent;")
        lay.addWidget(lab)
    return f, lay


class DevicePanel(QWidget):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.knobs: list[tuple[Knob, callable]] = []
        self.switches: list[tuple[QCheckBox, Device]] = []  # that bypass an effect
        self.inner = QWidget()
        self.row = QHBoxLayout(self.inner)
        self.row.setContentsMargins(8, 8, 8, 8)
        self.row.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.inner)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)
        ctx.changed.connect(self._on_changed)
        ctx.selectionChanged.connect(self._on_selection)
        self._built_for = None
        self.rebuild()

    def _on_selection(self) -> None:
        if self.ctx.selected_track != self._built_for:
            self.rebuild()

    def _on_changed(self, scopes) -> None:
        if "live" in scopes:
            return
        if scopes & {"all", "structure"}:
            self.rebuild()
        else:
            for k, getter in self.knobs:
                v = getter()
                if v is not None:
                    k.setValue(v)
            for box, d in self.switches:  # the mixer has them, too
                box.setChecked(d.enabled)

    def _clear(self) -> None:
        clear_layout(self, self.row)
        self.knobs.clear()
        self.switches.clear()

    def rebuild(self) -> None:
        self._clear()
        t = self.ctx.track()
        self._built_for = t.id if t else None
        if t is None:
            lab = QLabel(tr("hint.select_track"))
            lab.setObjectName("dim")
            self.row.addWidget(lab)
            self.row.addStretch()
            return
        if t.instrument is not None:
            kind = t.instrument.kind
            if kind == "synth":
                self.row.addWidget(self._synth(t, t.instrument))
            elif kind == "drums":
                self.row.addWidget(self._drums(t, t.instrument))
            elif kind == "sampler":
                self.row.addWidget(self._sampler(t, t.instrument))
            elif kind == PLUGIN:
                self.row.addWidget(self._plugin(t, t.instrument, effect=False))
        for d in t.effects:
            self.row.addWidget(self._plugin(t, d, effect=True) if d.kind == PLUGIN else self._effect(t, d))
        add = QPushButton("+ " + tr("btn.effect"))
        add.setFixedHeight(60)
        add.clicked.connect(lambda: self._add_menu(t, add))
        self.row.addWidget(add)
        self.row.addStretch()

    def _add_menu(self, t: Track, button: QPushButton) -> None:
        m = context_menu(self)
        fill_effect_menu(m, self.ctx, t.id)
        m.exec(button.mapToGlobal(button.rect().bottomLeft()))

    # ---- generic knob helper ----------------------------------------------------------
    def _knob(self, t: Track, d: Device, pid: str, label: str | None = None, diameter: int = 34) -> Knob:
        spec = device_spec(d).param(pid)
        k = Knob(spec, label or tr(spec.label), diameter=diameter)
        k.setValue(d.params.get(pid, spec.default))
        bind_value(self.ctx, k, lambda v: d.params.__setitem__(pid, v), tr("undo.param"))
        self.knobs.append((k, lambda: d.params.get(pid)))
        k.contextRequested.connect(lambda gpos: self._knob_menu(t, d, pid, gpos))
        return k

    def _knob_menu(self, t: Track, d: Device, pid: str, gpos) -> None:
        m = context_menu(self)
        m.addAction(tr("menu.automate"), lambda: self.ctx.automationRequested.emit(t.id, f"dev:{d.id}:{pid}"))
        m.exec(gpos)

    # ---- instruments ---------------------------------------------------------------------
    def _synth(self, t: Track, d: Device) -> QFrame:
        box, lay = _box(tr("dev.synth"))
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("label.preset")))
        presets = QComboBox()
        presets.addItem("—")
        for name in SYNTH_PRESETS:
            presets.addItem(name)
        presets.activated.connect(lambda i: self._apply_preset(d, presets.itemText(i)) if i > 0 else None)
        top.addWidget(presets)
        top.addStretch()
        lay.addLayout(top)
        groups = QHBoxLayout()
        for gkey, pids in SYNTH_GROUPS:
            gbox = QVBoxLayout()
            lab = QLabel(tr(gkey))
            lab.setObjectName("dim")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            gbox.addWidget(lab)
            grid = QGridLayout()
            grid.setSpacing(0)
            for i, pid in enumerate(pids):
                grid.addWidget(self._knob(t, d, pid), i // 3, i % 3)
            gbox.addLayout(grid)
            gbox.addStretch()
            groups.addLayout(gbox)
        lay.addLayout(groups)
        return box

    def _apply_preset(self, d: Device, name: str) -> None:
        with self.ctx.doc.edit(tr("label.preset"), "params", "structure"):
            d.params.update(SPECS["synth"].defaults())
            d.params.update(SYNTH_PRESETS[name])

    def _drums(self, t: Track, d: Device) -> QFrame:
        box, lay = _box(tr("dev.drums"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(4)
        samples = self.ctx.project.samples
        for i, (key, pitch) in enumerate(DRUM_PADS):
            col = QVBoxLayout()
            pad = QPushButton(tr(key))
            pad.setFixedHeight(30)
            pad.setStyleSheet(f"QPushButton {{ background: {theme.BG4}; font-weight: bold; }}")
            pad.pressed.connect(lambda p=pitch: self.ctx.engine.note(t.id, True, p, 0.9))
            col.addWidget(pad)
            sid = d.data.get(f"pad{i}")
            name = samples[sid].name if sid and sid in samples else tr("label.factory")
            lab = ElidedLabel()  # a long sample name is cut, the column's own text never
            lab.setObjectName("dim")
            lab.setFixedWidth(max(116, lab.fontMetrics().horizontalAdvance(tr("label.factory")) + 4))
            lab.setText(name)
            col.addWidget(lab)
            btns = QHBoxLayout()
            load = QPushButton(tr("btn.load"))
            load.clicked.connect(lambda _c=False, idx=i: self._load_pad(d, idx))
            reset = QPushButton("↺")
            reset.setToolTip(tr("tip.factory_sound"))
            reset.setFixedWidth(28)
            reset.clicked.connect(lambda _c=False, idx=i: self._reset_pad(d, idx))
            btns.addWidget(load)
            btns.addWidget(reset)
            col.addLayout(btns)
            kg = QGridLayout()
            kg.setSpacing(0)
            for j, pid in enumerate((f"vol{i}", f"pan{i}", f"tune{i}", f"decay{i}")):
                kg.addWidget(self._knob(t, d, pid, diameter=26), j // 2, j % 2)
            col.addLayout(kg)
            grid.addLayout(col, 0, i)
        lay.addLayout(grid)
        return box

    def _pick_audio(self) -> str:
        last = self.ctx.settings.value("dirs/samples", str(Path.home()))
        exts = " ".join(f"*{e}" for e in AUDIO_EXTENSIONS)
        path, _ = QFileDialog.getOpenFileName(self, tr("btn.load"), last, f"{tr('filter.audio')} ({exts})")
        if path:
            self.ctx.settings.setValue("dirs/samples", str(Path(path).parent))
        return path

    def _load_pad(self, d: Device, idx: int) -> None:
        path = self._pick_audio()
        if not path:
            return
        if self.ctx.store.load(path) is None:
            self.ctx.status.emit(tr("msg.cant_read", name=Path(path).name))
            return
        with self.ctx.doc.edit(tr("btn.load"), "structure"):
            s = self.ctx.doc.add_sample(path, Path(path).stem)
            d.data[f"pad{idx}"] = s.id

    def _reset_pad(self, d: Device, idx: int) -> None:
        if f"pad{idx}" in d.data:
            with self.ctx.doc.edit(tr("tip.factory_sound"), "structure"):
                d.data.pop(f"pad{idx}", None)

    def _sampler(self, t: Track, d: Device) -> QFrame:
        box, lay = _box(tr("dev.sampler"))
        sid = d.data.get("sample")
        samples = self.ctx.project.samples
        name = samples[sid].name if sid and sid in samples else tr("hint.no_sample")
        row = QHBoxLayout()
        lab = plain_label(name)
        lab.setMinimumWidth(160)
        row.addWidget(lab)
        load = QPushButton(tr("btn.load"))
        load.clicked.connect(lambda: self._load_sampler(d))
        row.addWidget(load)
        lay.addLayout(row)
        kr = QHBoxLayout()
        for pid in ("root", "tune", "attack", "release", "gain"):
            kr.addWidget(self._knob(t, d, pid))
        lay.addLayout(kr)
        return box

    def _load_sampler(self, d: Device) -> None:
        path = self._pick_audio()
        if not path:
            return
        if self.ctx.store.load(path) is None:
            self.ctx.status.emit(tr("msg.cant_read", name=Path(path).name))
            return
        with self.ctx.doc.edit(tr("btn.load"), "structure"):
            s = self.ctx.doc.add_sample(path, Path(path).stem)
            d.data["sample"] = s.id

    # ---- effects ----------------------------------------------------------------------------
    def _effect(self, t: Track, d: Device) -> QFrame:
        spec = device_spec(d)
        box, lay = _box("")
        head = QHBoxLayout()
        head.addWidget(self._switch(d, tr(spec.label)))
        head.addStretch()
        doc = self.ctx.doc
        for text, tip, fn in (("<", "menu.move_up", lambda: doc.move_effect(t.id, d.id, -1)),
                              (">", "menu.move_down", lambda: doc.move_effect(t.id, d.id, 1)),
                              ("×", "menu.remove", lambda: doc.remove_effect(t.id, d.id))):
            b = QPushButton(text)
            b.setFixedSize(24, 22)
            b.setStyleSheet("padding: 0;")
            b.setToolTip(tr(tip))
            b.clicked.connect(fn)
            head.addWidget(b)
        lay.addLayout(head)
        grid = QGridLayout()
        grid.setSpacing(0)
        cols = 4 if len(spec.params) > 4 else len(spec.params)
        for i, ps in enumerate(spec.params):
            grid.addWidget(self._knob(t, d, ps.id), i // cols, i % cols)
        lay.addLayout(grid)
        lay.addStretch()
        return box

    # ---- plug-ins ----------------------------------------------------------------------------
    def _plugin(self, t: Track, d: Device, effect: bool) -> QFrame:
        box, lay = _box("")
        name = d.data.get("name", "Plug-in")
        head = QHBoxLayout()
        title = f"{name}  ·  {d.data.get('format', '').upper()}"
        if effect:
            head.addWidget(self._switch(d, title))
        else:
            lab = plain_label(title)
            lab.setStyleSheet("font-weight: bold;")
            head.addWidget(lab)
        head.addStretch()
        wrapper = self.ctx.engine.plugin(d.id)
        ed = QPushButton(tr("btn.editor"))
        ed.setEnabled(wrapper is not None and wrapper.inst is not None and wrapper.inst.has_editor())
        ed.clicked.connect(lambda: self.ctx.pluginEditorRequested.emit(d.id))
        head.addWidget(ed)
        if effect:
            doc = self.ctx.doc
            for text, tip, fn in (("<", "menu.move_up", lambda: doc.move_effect(t.id, d.id, -1)),
                                  (">", "menu.move_down", lambda: doc.move_effect(t.id, d.id, 1)),
                                  ("×", "menu.remove", lambda: doc.remove_effect(t.id, d.id))):
                b = QPushButton(text)
                b.setFixedSize(24, 22)
                b.setStyleSheet("padding: 0;")
                b.setToolTip(tr(tip))
                b.clicked.connect(fn)
                head.addWidget(b)
        lay.addLayout(head)
        sub = plain_label(str(d.data.get("vendor", "")))
        sub.setObjectName("dim")
        lay.addWidget(sub)
        err = self.ctx.engine.plugin_errors.get(d.id)
        if err:
            msg = plain_label(tr("label.plugin_missing") + "\n" + plugin_error_text(err)[:200])
            msg.setWordWrap(True)
            msg.setMaximumWidth(320)
            msg.setStyleSheet(f"color: {theme.REC};")
            lay.addWidget(msg)
        params = [ps for ps in automatable_params(d)][:16]
        if params:
            grid = QGridLayout()
            grid.setSpacing(0)
            cols = 4 if len(params) > 4 else len(params)
            for i, ps in enumerate(params):
                label = ps.label if len(ps.label) <= 10 else ps.label[:9] + "…"
                k = self._knob(t, d, ps.id, label)
                k.setToolTip(plain_tip(ps.label))
                grid.addWidget(k, i // cols, i % cols)
            lay.addLayout(grid)
        more = len(automatable_params(d)) - len(params)
        if more > 0:
            hint = QLabel(tr("label.more_params", n=more))
            hint.setObjectName("dim")
            lay.addWidget(hint)
        lay.addStretch()
        return box

    def _switch(self, d: Device, title: str) -> QCheckBox:
        en = QCheckBox(no_mnemonic(title))
        en.setChecked(d.enabled)
        en.setStyleSheet("font-weight: bold;")
        en.toggled.connect(lambda on: self._set_enabled(d, on))
        self.switches.append((en, d))
        return en

    def _set_enabled(self, d: Device, on: bool) -> None:
        if d.enabled != on:
            with self.ctx.doc.edit(tr("undo.bypass"), "params"):
                d.enabled = on
