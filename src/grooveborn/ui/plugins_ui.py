"""Plug-in UI: scanning, pick menus and native editor windows."""

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import QMenu, QWidget

from grooveborn.audio.plugins.base import PluginInfo, window_api
from grooveborn.audio.plugins.host import NOT_SCANNED, plugin_device
from grooveborn.i18n import tr
from grooveborn.ui.widgets import no_mnemonic


class ScanWorker(QThread):
    progressed = Signal(str)
    done = Signal(int)

    def __init__(self, registry, force: bool = False) -> None:
        super().__init__()
        self.registry, self.force = registry, force
        self.cancelled = False

    def run(self) -> None:
        def prog(i, n, path):
            self.progressed.emit(tr("status.scanning", i=i + 1, n=n, name=path.replace("\\", "/").rsplit("/", 1)[-1]))
            return not self.cancelled

        try:
            n = self.registry.scan(prog, force=self.force)
        except Exception:
            n = len(self.registry.plugins())
        self.done.emit(n)


def fill_plugin_menu(m: QMenu, registry, instruments: bool, on_pick) -> None:
    """Add plug-ins (grouped by vendor) to a menu; on_pick(PluginInfo)."""
    infos = [i for i in (registry.plugins() if registry else []) if i.instrument == instruments]
    if not infos:
        a = m.addAction(tr("label.no_plugins"))
        a.setEnabled(False)
        return
    vendors: dict[str, list[PluginInfo]] = {}
    for i in infos:
        vendors.setdefault(i.vendor or "—", []).append(i)
    flat = len(infos) <= 14
    for vendor in sorted(vendors, key=str.lower):
        sub = m if flat else m.addMenu(no_mnemonic(vendor))
        for info in vendors[vendor]:
            sub.addAction(no_mnemonic(f"{info.name}  ({info.format.upper()})"), lambda i=info: on_pick(i))


def add_plugin_effect(ctx, track_id: str, info: PluginInfo) -> None:
    d = plugin_device(info, "effect")
    ctx.doc.insert_device(track_id, d)
    report_plugin_error(ctx, d.id, info.name)


def plugin_error_text(err: str) -> str:
    """An engine plug-in error as the user reads it (the "not scanned" case is translated)."""
    return tr("msg.plugin_not_scanned") if err == NOT_SCANNED else err


def report_plugin_error(ctx, device_id: str, name: str) -> None:
    err = ctx.engine.plugin_errors.get(device_id)
    if err:
        ctx.status.emit(tr("msg.plugin_failed", name=name, err=plugin_error_text(err)[:160]))


class PluginEditor(QWidget):
    """Top-level window that hosts a plug-in's own editor (native child window)."""

    def __init__(self, wrapper, title: str, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.Tool)
        self.wrapper = wrapper
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.opened = False

    def open(self) -> bool:
        inst = self.wrapper.inst
        if inst is None or not inst.has_editor():
            return False
        self.resize(640, 400)
        self.show()
        size = None
        try:
            size = inst.open_editor(int(self.winId()), window_api())
        except Exception:
            size = None
        if not size:
            self.hide()
            return False
        self.opened = True
        inst.editor_resize = self._plugin_resized
        self.setFixedSize(*size)
        return True

    def _plugin_resized(self, w: int, h: int) -> None:
        self.setFixedSize(max(60, w), max(40, h))

    def closeEvent(self, e) -> None:
        inst = self.wrapper.inst
        if inst is not None and self.opened:
            inst.editor_resize = None
            try:
                inst.close_editor()
            except Exception:
                pass
        self.opened = False
        super().closeEvent(e)

