"""整個程式共用的外觀：固定的暖色淺底調色盤＋對話框、選單、捲軸、提示的樣式表。

為什麼固定：不指定的話對話框會跟著 Windows 深色模式變黑，和木頭、紙張的畫面格格不入，
而且我們自己寫死的深色文字會看不見。

自繪的元件（書櫃、工具列、鉛筆盒、便利貼）不受影響；自己有 setStyleSheet 的元件以自己的為準。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from . import skin

PAPER = "#F7F1E3"
INK = "#33291B"

_STYLE = """
QDialog, QMessageBox, QInputDialog { background: #F2EADA; }
QDialog QLabel, QMessageBox QLabel { color: #33291B; background: transparent; }

QDialog QPushButton { color: #3A2E1C; border: 1px solid #A8936B; border-radius: 6px; padding: 5px 16px;
    min-height: 18px;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFCF4, stop:0.5 #F3E9D2, stop:1 #E3D4B3); }
QDialog QPushButton:hover { border-color: #7D673D;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:1 #EFE2C4); }
QDialog QPushButton:pressed { background: #DCCBA4; }
QDialog QPushButton:disabled { color: #A89C84; border-color: #CFC2A4; }
QDialog QPushButton:default { color: white; border-color: #24508F; font-weight: bold;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #6FA0E6, stop:0.5 #4C82D2, stop:1 #2F66B8); }
QDialog QPushButton:default:pressed { background: #2F66B8; }

QDialog QLineEdit, QDialog QPlainTextEdit, QDialog QTextEdit, QDialog QSpinBox, QDialog QComboBox,
QDialog QListView, QDialog QTreeView {
    background: #FFFDF8; color: #2A2217; border: 1px solid #B9A87F; border-radius: 5px; padding: 4px;
    selection-background-color: #9CC2F0; selection-color: #101010; }
QDialog QLineEdit:focus, QDialog QPlainTextEdit:focus, QDialog QSpinBox:focus, QDialog QComboBox:focus {
    border: 1px solid #4C82D2; }

QMenu { background: #FBF6EA; color: #33291B; border: 1px solid #A8936B; padding: 5px 0; }
QMenu::item { padding: 6px 28px 6px 22px; }
QMenu::item:selected { background: #4C82D2; color: white; }
QMenu::item:disabled { color: #A89C84; }
QMenu::separator { height: 1px; background: #DDCFAF; margin: 5px 10px; }

QToolTip { background: #FFF6D2; color: #3A2E1C; border: 1px solid #B79E5C; padding: 4px 7px; }

QScrollBar:vertical { background: transparent; width: 11px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 0; }
QScrollBar::handle { background: rgba(120, 100, 70, 130); border-radius: 4px; margin: 2px; }
QScrollBar::handle:vertical { min-height: 36px; }
QScrollBar::handle:horizontal { min-width: 36px; }
QScrollBar::handle:hover { background: rgba(120, 100, 70, 210); }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")  # 各版本 Windows 長相一致，樣式表也最可靠
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    pal = QPalette()
    for role, color in [
        (QPalette.ColorRole.Window, "#F2EADA"), (QPalette.ColorRole.WindowText, INK),
        (QPalette.ColorRole.Base, "#FFFDF8"), (QPalette.ColorRole.AlternateBase, PAPER),
        (QPalette.ColorRole.Text, INK), (QPalette.ColorRole.Button, "#EFE4CB"),
        (QPalette.ColorRole.ButtonText, INK), (QPalette.ColorRole.Highlight, "#4C82D2"),
        (QPalette.ColorRole.HighlightedText, "#FFFFFF"), (QPalette.ColorRole.ToolTipBase, "#FFF6D2"),
        (QPalette.ColorRole.ToolTipText, INK), (QPalette.ColorRole.PlaceholderText, "#9C907A"),
    ]:
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setFont(skin.ui_font(9.5))
    app.setStyleSheet(_STYLE)
