"""Application bootstrap."""

import os
import sys
import traceback
from pathlib import Path

lazy from PySide6.QtCore import QSettings

from grooveborn import APP_NAME, ORG_NAME, __version__

LOG_LIMIT = 1_000_000  # bytes: a larger errors.log becomes errors.old.log, so the log never grows without end


def enable_asio(settings: QSettings) -> None:
    """Let sounddevice load PortAudio with ASIO, if the user chose it and this build has it. Call it before the first import."""
    from grooveborn.audio.asio import asio_available

    if not asio_available():
        os.environ.pop("SD_ENABLE_ASIO", None)  # set for the whole computer it would ask for a library that isn't here
    elif str(settings.value("audio/asio", "false")).lower() in ("true", "1"):
        os.environ["SD_ENABLE_ASIO"] = "1"


def append_error_log(log_dir: Path, text: str) -> Path:
    """Add one error to `log_dir/errors.log` (kept on this computer only) and return the log's path."""
    log = log_dir / "errors.log"
    log_dir.mkdir(parents=True, exist_ok=True)
    if log.is_file() and log.stat().st_size > LOG_LIMIT:
        os.replace(log, log_dir / "errors.old.log")
    with open(log, "a", encoding="utf-8") as f:
        f.write(text + "\n")
    return log


def _install_excepthook(log_dir: Path) -> None:
    """Show unexpected errors instead of crashing silently; keep a log for bug reports."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            append_error_log(log_dir, text)
        except OSError:
            pass  # nowhere to log: the message box below still tells the user
        sys.__stderr__ and sys.__stderr__.write(text)
        if QApplication.instance() is not None:  # plain text: the error may quote a name from a file
            box = QMessageBox(QMessageBox.Icon.Critical, APP_NAME, f"{exc_type.__name__}: {exc}\n\n{log_dir / 'errors.log'}")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.exec()

    sys.excepthook = hook


def run(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("grooveborn")

    from grooveborn import i18n

    settings = QSettings()
    i18n.set_language(settings.value("ui/language", "") or i18n.system_language())
    enable_asio(settings)

    from grooveborn.ui import theme
    from grooveborn.ui.widgets import app_icon

    theme.apply(app)
    app.setWindowIcon(app_icon())
    data_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    _install_excepthook(data_dir / "logs")

    from grooveborn.audio.engine import Engine
    from grooveborn.audio.samples import SampleStore
    from grooveborn.core.document import Document
    from grooveborn.ui.context import Context
    from grooveborn.ui.main_window import MainWindow

    sr = int(settings.value("audio/sr", 48000))
    block = int(settings.value("audio/block", 512))
    store = SampleStore(sr)
    engine = Engine(store, sr, block)
    ctx = Context(Document(), engine, store, settings)
    open_path = next((a for a in argv[1:] if not a.startswith("-")), None)
    win = MainWindow(ctx, open_path)
    win.show()
    code = app.exec()
    engine.shutdown()  # release plug-ins on the UI thread
    return code
