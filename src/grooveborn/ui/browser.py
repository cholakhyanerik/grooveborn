"""Browser: audio/MIDI files (drag into the arrangement), built-in instruments and plug-ins."""

from pathlib import Path

from PySide6.QtCore import QDir, QStandardPaths, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFileSystemModel,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QTreeView,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from grooveborn.audio.samples import AUDIO_EXTENSIONS
from grooveborn.core.presets import SYNTH_PRESETS
from grooveborn.i18n import tr
from grooveborn.ui.widgets import plain_tip

MIDI_EXTENSIONS = (".mid", ".midi")


class Browser(QWidget):
    instrumentChosen = Signal(str, str)  # instrument kind, preset name
    fileActivated = Signal(str)
    pluginChosen = Signal(object)  # PluginInfo
    scanRequested = Signal()

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.tabs = tabs = QTabWidget()
        tabs.addTab(self._files_tab(), tr("browser.files"))
        tabs.addTab(self._instruments_tab(), tr("browser.instruments"))
        tabs.addTab(self._plugins_tab(), tr("browser.plugins"))
        # Armenian and Russian titles are longer than English ones: in a narrow panel the tabs elide
        # their text instead of hiding the last tab behind scroll arrows.
        tabs.setUsesScrollButtons(False)
        tabs.setElideMode(Qt.TextElideMode.ElideRight)
        for i in range(tabs.count()):
            tabs.setTabToolTip(i, tabs.tabText(i))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(tabs)

    def preferred_width(self) -> int:
        """The width at which every tab title shows in full, in the current language."""
        bar = self.tabs.tabBar()
        return sum(bar.tabSizeHint(i).width() for i in range(bar.count())) + 2

    def _files_tab(self) -> QWidget:
        w = QWidget()
        self.places = QComboBox()
        self._places: list[str] = []
        for loc, key in ((QStandardPaths.StandardLocation.MusicLocation, "place.music"),
                         (QStandardPaths.StandardLocation.DownloadLocation, "place.downloads"),
                         (QStandardPaths.StandardLocation.DesktopLocation, "place.desktop"),
                         (QStandardPaths.StandardLocation.DocumentsLocation, "place.documents"),
                         (QStandardPaths.StandardLocation.HomeLocation, "place.home")):
            path = QStandardPaths.writableLocation(loc)
            if path and Path(path).is_dir() and path not in self._places:
                self._places.append(path)
                self.places.addItem(tr(key), path)
        extra = self.ctx.settings.value("browser/folders", []) or []
        for path in extra if isinstance(extra, list) else [extra]:
            if Path(path).is_dir() and path not in self._places:
                self._places.append(path)
                self.places.addItem(Path(path).name, path)
        self.places.currentIndexChanged.connect(lambda i: self._set_root(self.places.itemData(i)))
        add = QPushButton("+")
        add.setFixedWidth(28)
        add.setToolTip(tr("tip.add_folder"))
        add.clicked.connect(self._add_folder)
        top = QHBoxLayout()
        top.setContentsMargins(4, 4, 4, 4)
        top.addWidget(self.places, 1)
        top.addWidget(add)
        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot)
        self.model.setNameFilters([f"*{e}" for e in AUDIO_EXTENSIONS + MIDI_EXTENSIONS])
        self.model.setNameFilterDisables(False)
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        for col in (1, 2, 3):
            self.tree.hideColumn(col)
        self.tree.setHeaderHidden(True)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QTreeView.DragDropMode.DragOnly)
        self.tree.clicked.connect(self._clicked)
        self.tree.doubleClicked.connect(self._double)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.tree)
        if self._places:
            self._set_root(self._places[0])
        return w

    def _set_root(self, path: str | None) -> None:
        if path:
            self.model.setRootPath(path)
            self.tree.setRootIndex(self.model.index(path))

    def _add_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("tip.add_folder"), str(Path.home()))
        if path and path not in self._places:
            self._places.append(path)
            self.places.addItem(Path(path).name, path)
            extra = self.ctx.settings.value("browser/folders", []) or []
            extra = extra if isinstance(extra, list) else [extra]
            self.ctx.settings.setValue("browser/folders", extra + [path])
            self.places.setCurrentIndex(self.places.count() - 1)

    def _clicked(self, index) -> None:
        path = self.model.filePath(index)
        if Path(path).suffix.lower() in AUDIO_EXTENSIONS and Path(path).stat().st_size < 60_000_000:
            sd = self.ctx.store.load(path)
            self.ctx.engine.preview(sd.frames if sd else None)
        else:
            self.ctx.engine.preview(None)

    def _double(self, index) -> None:
        path = self.model.filePath(index)
        if Path(path).is_file():
            self.fileActivated.emit(path)

    def _instruments_tab(self) -> QWidget:
        w = QWidget()
        lst = QListWidget()
        items = [("drums", "", tr("dev.drums")), ("sampler", "", tr("dev.sampler"))]
        items += [("synth", name, f"{tr('dev.synth')} · {name}") for name in SYNTH_PRESETS]
        for kind, preset, label in items:
            it = QListWidgetItem(label)
            it.setData(Qt.ItemDataRole.UserRole, (kind, preset))
            it.setToolTip(tr("tip.instrument_item"))
            lst.addItem(it)
        lst.itemDoubleClicked.connect(lambda it: self.instrumentChosen.emit(*it.data(Qt.ItemDataRole.UserRole)))
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(lst)
        return w

    # ---- plug-ins ---------------------------------------------------------------------------
    def _plugins_tab(self) -> QWidget:
        w = QWidget()
        self.plugin_filter = QLineEdit()
        self.plugin_filter.setPlaceholderText(tr("label.search"))
        self.plugin_filter.textChanged.connect(self.refresh_plugins)
        self.plugin_tree = QTreeWidget()
        self.plugin_tree.setHeaderHidden(True)
        self.plugin_tree.setToolTip(tr("tip.plugin_item"))
        self.plugin_tree.itemDoubleClicked.connect(self._plugin_double)
        scan = QPushButton(tr("btn.scan"))
        scan.setToolTip(tr("tip.scan"))
        scan.clicked.connect(self.scanRequested.emit)
        folder = QPushButton(tr("btn.plugin_folder"))
        folder.clicked.connect(self._add_plugin_folder)
        self.plugin_status = QLabel()
        self.plugin_status.setObjectName("dim")
        self.plugin_status.setWordWrap(True)
        top = QHBoxLayout()
        top.setContentsMargins(4, 4, 4, 0)
        top.addWidget(scan)
        top.addWidget(folder)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.plugin_filter)
        lay.addWidget(self.plugin_tree, 1)
        lay.addWidget(self.plugin_status)
        self.refresh_plugins()
        return w

    def refresh_plugins(self, *_a) -> None:
        reg = self.ctx.plugins
        self.plugin_tree.clear()
        infos = reg.plugins() if reg else []
        needle = self.plugin_filter.text().strip().lower()
        if needle:
            infos = [i for i in infos if needle in i.name.lower() or needle in i.vendor.lower()]
        for instruments, key in ((True, "browser.plugin_instruments"), (False, "browser.plugin_effects")):
            group = QTreeWidgetItem([tr(key)])
            group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            for info in (i for i in infos if i.instrument == instruments):
                it = QTreeWidgetItem([f"{info.name}  ·  {info.format.upper()}"])
                it.setToolTip(0, plain_tip(f"{info.vendor}  {info.version}\n{info.path}"))
                it.setData(0, Qt.ItemDataRole.UserRole, info)
                group.addChild(it)
            self.plugin_tree.addTopLevelItem(group)
            group.setExpanded(True)
        failed = len(reg.failed()) if reg else 0
        if reg is None or not reg.entries:
            self.plugin_status.setText(tr("hint.scan_plugins"))
        else:
            self.plugin_status.setText(tr("label.plugins_found", n=len(reg.plugins())) +
                                       (" · " + tr("label.plugins_failed", n=failed) if failed else ""))

    def _plugin_double(self, it, _col=0) -> None:
        info = it.data(0, Qt.ItemDataRole.UserRole)
        if info is not None:
            self.pluginChosen.emit(info)

    def _add_plugin_folder(self) -> None:
        reg = self.ctx.plugins
        path = QFileDialog.getExistingDirectory(self, tr("btn.plugin_folder"), str(Path.home()))
        if path and reg is not None and path not in reg.folders:
            reg.folders.append(path)
            reg.save()
            self.scanRequested.emit()
