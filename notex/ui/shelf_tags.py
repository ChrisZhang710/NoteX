"""書本顏色標籤：五種顏色、書櫃上方的顏色篩選圓點、選單用的小圓點圖示。

資料庫存的是鍵（core.library.COLORS），顏色與名稱只在這裡。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QToolTip, QWidget

from ..core.library import COLORS
from ..i18n import is_english, tr
from . import style

# 淺色、深色背景上都看得清楚的五個顏色（順序照使用者說的：黃藍綠紅紫）
HEX = {"yellow": "#F2B705", "blue": "#3B82F6", "green": "#22A559", "red": "#E5484D", "purple": "#9B59D0"}


def name(key: str) -> str:
    return {"yellow": tr("黃色"), "blue": tr("藍色"), "green": tr("綠色"), "red": tr("紅色"),
            "purple": tr("紫色")}.get(key, tr("沒有顏色"))


def names(keys) -> str:
    return (", " if is_english() else "、").join(name(k) for k in COLORS if k in keys)


def color(key: str) -> QColor:
    return QColor(HEX[key])


def icon(key: str | None, size: int = 14) -> QIcon:
    """選單、清單用的小圓點；key 空字串是空心圈（沒有顏色），None 是同樣大小的透明圖。"""
    ratio = 2.0
    pm = QPixmap(int(size * ratio), int(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = QRectF(1.5, 1.5, size - 3, size - 3)
    if key:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color(key))
        p.drawEllipse(r)
    elif key is not None:
        p.setPen(QPen(style.c("text3"), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(r)
    p.end()
    return QIcon(pm)


def blank_icon(size: int = 14) -> QIcon:
    """清單沒有顏色的列：同樣大小、同樣倍率的透明圖，書名才會對齊。"""
    return icon(None, size)


class ColorFilter(QWidget):
    """一排五個圓點：點了只看那個顏色的書，可以同時選好幾個；再點一次取消。"""

    changed = Signal(object)  # set[str]

    CELL = 22
    DOT = 13

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.selected: set[str] = set()
        self._hover: str | None = None
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("顏色篩選：點圓點只看那個顏色的書"))

    def sizeHint(self) -> QSize:
        return QSize(self.CELL * len(COLORS) + 6, 32)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def set_selected(self, keys) -> None:
        keys = {k for k in keys if k in COLORS}
        if keys != self.selected:
            self.selected = keys
            self.update()
            self.changed.emit(set(keys))

    def _center(self, i: int) -> QPointF:
        return QPointF(3 + self.CELL * i + self.CELL / 2, self.height() / 2)

    def key_at(self, pos: QPointF) -> str | None:
        for i, key in enumerate(COLORS):
            c = self._center(i)
            if abs(pos.x() - c.x()) <= self.CELL / 2 and abs(pos.y() - c.y()) <= self.CELL / 2:
                return key
        return None

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, key in enumerate(COLORS):
            c = self._center(i)
            on = key in self.selected
            col = color(key)
            if self.selected and not on:
                col.setAlpha(80)
            if on:
                p.setPen(QPen(color(key), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, self.DOT / 2 + 3, self.DOT / 2 + 3)
            elif key == self._hover:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(style.c("hover"))
                p.drawEllipse(c, self.CELL / 2, self.CELL / 2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(c, self.DOT / 2, self.DOT / 2)

    def mouseMoveEvent(self, ev) -> None:
        key = self.key_at(ev.position())
        if key != self._hover:
            self._hover = key
            self.update()
            if key:
                tip = tr("只看{color}的書", color=name(key)) if key not in self.selected else tr("取消{color}篩選", color=name(key))
                QToolTip.showText(ev.globalPosition().toPoint(), tip, self)

    def leaveEvent(self, ev) -> None:
        self._hover = None
        self.update()

    def mouseReleaseEvent(self, ev) -> None:
        key = self.key_at(ev.position())
        if key is None or ev.button() != Qt.MouseButton.LeftButton:
            return
        self.set_selected(self.selected ^ {key})
