"""整個程式共用的外觀：調色盤＋對話框、選單、輸入框、捲軸、提示的樣式表（現代風，淺色／深色跟著 Windows）。

顏色都來自 style.py 的 token；apply_theme(app) 啟動時呼叫一次（之後 Windows 切換模式會自動重套）。
自繪的元件（書櫃、工具列、鉛筆盒、便利貼）在 paintEvent 裡自己向 style 取顏色。
"""

from __future__ import annotations

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from . import style

_STYLE = """
QDialog, QMessageBox, QInputDialog { background: @bg; }
QDialog QLabel, QMessageBox QLabel { color: @text; background: transparent; }
QDialog QGroupBox { color: @text2; border: 1px solid @line; border-radius: 10px; margin-top: 14px; padding: 8px; }
QDialog QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QDialog QCheckBox, QDialog QRadioButton { color: @text; spacing: 7px; }

QPushButton { color: @text; border: 1px solid @line2; border-radius: 7px; padding: 5px 16px; min-height: 18px;
    background: @surface; }
QPushButton:hover { background: @hover; }
QPushButton:pressed { background: @pressed; }
QPushButton:disabled { color: @text3; border-color: @line; }
QPushButton:default { color: @on_accent; border: 1px solid @accent; background: @accent; font-weight: 600; }
QPushButton:default:hover { background: @accent_hover; border-color: @accent_hover; }

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListView, QTreeView, QListWidget {
    background: @field; color: @text; border: 1px solid @line2; border-radius: 7px; padding: 4px 6px;
    selection-background-color: @accent; selection-color: @on_accent; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border: 1px solid @accent; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: @surface; color: @text; border: 1px solid @line2;
    selection-background-color: @accent_soft; selection-color: @text; outline: none; }

QMenu { background: @surface; color: @text; border: 1px solid @line2; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 6px 26px 6px 14px; border-radius: 6px; }
QMenu::item:selected { background: @accent; color: @on_accent; }
QMenu::item:disabled { color: @text3; }
QMenu::separator { height: 1px; background: @line; margin: 5px 8px; }
QMenu::indicator { width: 14px; height: 14px; margin-left: 4px; }

QToolTip { background: @tooltip; color: @on_tooltip; border: none; border-radius: 6px; padding: 5px 8px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle { background: @scroll; border-radius: 3px; margin: 2px; }
QScrollBar::handle:vertical { min-height: 36px; }
QScrollBar::handle:horizontal { min-width: 36px; }
QScrollBar::handle:hover { background: @text2; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QSplitter::handle { background: @line; }
QTabBar::tab { color: @text2; padding: 6px 12px; border: none; }
QTabBar::tab:selected { color: @text; border-bottom: 2px solid @accent; }
"""

_installed = False


def apply_theme(app: QApplication) -> None:
    """啟動時呼叫：決定淺色或深色、套調色盤與樣式表、開始監聽 Windows 的切換。"""
    global _installed
    if not _installed:
        _installed = True
        style.install(app)      # 會回頭呼叫 _apply
    else:
        _apply(app)


def _apply(app: QApplication) -> None:
    app.setStyle("Fusion")  # 各版本 Windows 長相一致，樣式表也最可靠
    pal = QPalette()
    for role, name in [
        (QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.WindowText, "text"),
        (QPalette.ColorRole.Base, "field"), (QPalette.ColorRole.AlternateBase, "surface2"),
        (QPalette.ColorRole.Text, "text"), (QPalette.ColorRole.Button, "surface"),
        (QPalette.ColorRole.ButtonText, "text"), (QPalette.ColorRole.Highlight, "accent"),
        (QPalette.ColorRole.HighlightedText, "on_accent"), (QPalette.ColorRole.ToolTipBase, "tooltip"),
        (QPalette.ColorRole.ToolTipText, "on_tooltip"), (QPalette.ColorRole.PlaceholderText, "text3"),
        (QPalette.ColorRole.Link, "accent"), (QPalette.ColorRole.Mid, "line2"),
    ]:
        pal.setColor(role, style.c(name))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, style.c("text3"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, style.c("text3"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, style.c("text3"))
    app.setPalette(pal)
    app.setFont(style.font(9.5))
    app.setStyleSheet(style.fill(_STYLE))
    # 注意：不要呼叫 styleHints().setColorScheme()，設了之後 Qt 就不再回報 Windows 的淺色／深色切換
