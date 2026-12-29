"""Dark theme: palette, colours and a compact Qt stylesheet."""

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

BG = "#14161b"
BG2 = "#1b1e25"
BG3 = "#232731"
BG4 = "#2c313d"
LINE = "#343a47"
TEXT = "#dfe3ea"
TEXT_DIM = "#8a93a3"
ACCENT = "#ff7a3d"
ACCENT2 = "#ffb347"
REC = "#ff4757"
GREEN = "#3ddc84"
SOLO = "#ffd23f"
MUTE = "#5b6b8c"

QSS = f"""
* {{ outline: none; }}
QWidget {{ background: {BG}; color: {TEXT}; font-size: 9.5pt; }}
QMainWindow::separator {{ background: {LINE}; width: 1px; height: 1px; }}
QToolBar {{ background: {BG2}; border: none; border-bottom: 1px solid {LINE}; spacing: 4px; padding: 3px 6px; }}
QToolBar QLabel {{ background: transparent; }}
QToolButton {{ background: {BG3}; border: 1px solid {LINE}; border-radius: 5px; padding: 3px 7px; }}
QToolButton:hover {{ background: {BG4}; }}
QToolButton:checked {{ background: {ACCENT}; color: #111; border-color: {ACCENT}; }}
QToolButton[popupMode="1"] {{ padding-right: 17px; }}
QToolButton::menu-button {{ border: none; border-left: 1px solid {LINE}; width: 12px; }}
QToolButton#rec:checked {{ background: {REC}; border-color: {REC}; color: white; }}
QPushButton {{ background: {BG3}; border: 1px solid {LINE}; border-radius: 5px; padding: 4px 10px; }}
QPushButton:hover {{ background: {BG4}; }}
QPushButton:pressed, QPushButton:checked {{ background: {ACCENT}; color: #111; }}
QPushButton:disabled {{ color: {TEXT_DIM}; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {BG3}; border: 1px solid {LINE}; border-radius: 4px; padding: 2px 6px; min-height: 20px;
    selection-background-color: {ACCENT}; selection-color: #111; }}
QComboBox QAbstractItemView {{ background: {BG3}; border: 1px solid {LINE}; selection-background-color: {ACCENT}; selection-color: #111; }}
QComboBox::drop-down {{ border: none; width: 16px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QMenuBar {{ background: {BG2}; border-bottom: 1px solid {LINE}; }}
QMenuBar::item {{ padding: 4px 10px; background: transparent; }}
QMenuBar::item:selected {{ background: {BG4}; }}
QMenu {{ background: {BG3}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 5px 22px 5px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT}; color: #111; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 8px; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {LINE}; }}
QTabBar::tab {{ background: {BG2}; color: {TEXT_DIM}; padding: 6px 14px; border: none; }}
QTabBar::tab:selected {{ color: {TEXT}; background: {BG}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QDockWidget {{ titlebar-close-icon: none; }}
QDockWidget::title {{ background: {BG2}; padding: 5px 8px; border-bottom: 1px solid {LINE}; }}
QTreeView, QListWidget, QListView, QTableWidget {{ background: {BG2}; border: none; alternate-background-color: {BG3}; }}
QTreeView::item, QListWidget::item {{ padding: 3px 2px; }}
QTreeView::item:selected, QListWidget::item:selected {{ background: {BG4}; color: {TEXT}; }}
QHeaderView::section {{ background: {BG2}; color: {TEXT_DIM}; border: none; padding: 4px; }}
QScrollBar:horizontal {{ background: {BG}; height: 11px; margin: 0; }}
QScrollBar:vertical {{ background: {BG}; width: 11px; margin: 0; }}
QScrollBar::handle {{ background: {BG4}; border-radius: 4px; min-width: 24px; min-height: 24px; margin: 2px; }}
QScrollBar::handle:hover {{ background: #3b4252; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QSplitter::handle {{ background: {LINE}; }}
QStatusBar {{ background: {BG2}; border-top: 1px solid {LINE}; color: {TEXT_DIM}; }}
QStatusBar QLabel {{ background: transparent; color: {TEXT_DIM}; padding: 0 6px; }}
QGroupBox {{ border: 1px solid {LINE}; border-radius: 6px; margin-top: 14px; padding: 8px 6px 6px 6px; background: {BG2}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {TEXT_DIM}; background: transparent; }}
QCheckBox {{ background: transparent; spacing: 5px; }}
QCheckBox::indicator {{ width: 13px; height: 13px; border: 1px solid {LINE}; border-radius: 3px; background: {BG3}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QRadioButton {{ background: transparent; spacing: 5px; }}
QRadioButton::indicator {{ width: 13px; height: 13px; border: 1px solid {LINE}; border-radius: 7px; background: {BG3}; }}
QRadioButton::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QRadioButton::indicator:focus {{ border-color: {TEXT_DIM}; }}
QSlider::groove:horizontal {{ height: 4px; background: {BG4}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 12px; margin: -5px 0; background: {TEXT}; border-radius: 6px; }}
QProgressBar {{ background: {BG3}; border: 1px solid {LINE}; border-radius: 4px; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QToolTip {{ background: {BG4}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
QLabel#dim {{ color: {TEXT_DIM}; background: transparent; }}
QLabel#lcd {{ font-family: "Consolas", "Menlo", "DejaVu Sans Mono", monospace; font-size: 12pt;
    color: {ACCENT2}; background: {BG}; border: 1px solid {LINE}; border-radius: 4px; padding: 1px 8px; }}
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in (
        (QPalette.ColorRole.Window, BG), (QPalette.ColorRole.WindowText, TEXT),
        (QPalette.ColorRole.Base, BG2), (QPalette.ColorRole.AlternateBase, BG3),
        (QPalette.ColorRole.Text, TEXT), (QPalette.ColorRole.Button, BG3),
        (QPalette.ColorRole.ButtonText, TEXT), (QPalette.ColorRole.Highlight, ACCENT),
        (QPalette.ColorRole.HighlightedText, "#111111"), (QPalette.ColorRole.ToolTipBase, BG4),
        (QPalette.ColorRole.ToolTipText, TEXT), (QPalette.ColorRole.PlaceholderText, TEXT_DIM),
    ):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    f = QFont()
    f.setFamilies(["Segoe UI", "Inter", "Noto Sans", "Noto Sans Armenian", "Sylfaen", "Helvetica Neue", "Arial"])
    f.setPointSizeF(9.5)
    app.setFont(f)
    app.setStyleSheet(QSS)
