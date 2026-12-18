"""共用的外框元件（現代風）：頂部工具列、工具列按鈕、浮動提示（toast）。

MetalBar：高 48 px 的工具列（半透明白／深灰＋底部細線），左／中／右三區各是一個 QHBoxLayout
（left、center、right 屬性）。名稱沿用擬物化時代，免得到處改。
MetalButton：扁平的工具列按鈕，滑過才出現淡底色；kind="back" 是藍色「‹ 返回」，kind="done" 是開著的狀態
（淡藍底＋藍字，例如開著的面板、編輯中的「完成」），kind="primary" 是實心藍（主要動作）。
Toast：疊在任一元件上方的深色圓角提示，幾秒後自動淡出。
顏色都向 style 取，Windows 切換淺色／深色時自動跟著變。
"""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QWidget

from . import style

BAR_HEIGHT = 48


class MetalBar(QWidget):
    def __init__(self, title: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(BAR_HEIGHT)
        self.title = title
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(8)
        self.left = QHBoxLayout()
        self.center = QHBoxLayout()
        self.right = QHBoxLayout()
        for lay in (self.left, self.center, self.right):
            lay.setSpacing(4)
        outer.addLayout(self.left, 1)
        outer.addLayout(self.center, 0)
        outer.addLayout(self.right, 1)
        self.left.addStretch(1)  # 左區靠左：伸縮放最後，所以先記住，addLeft 會插在前面
        self.right.insertStretch(0, 1)

    def add_left(self, w: QWidget) -> None:
        self.left.insertWidget(self.left.count() - 1, w)

    def add_right(self, w: QWidget) -> None:
        self.right.addWidget(w)

    def set_title(self, title: str) -> None:
        self.title = title
        self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        r = QRectF(self.rect())
        p.fillRect(r, style.c("bg"))
        p.fillRect(r, style.c("glass"))
        p.setPen(QPen(style.c("line"), 1))
        p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))
        if self.title and self.center.count() == 0:
            # 標題放在整條正中央（不受左右按鈕寬度影響），太長就截斷
            rect = QRectF(self.width() * 0.25, 0, self.width() * 0.5, self.height())
            p.setFont(style.font(11, "bold"))
            text = p.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, int(rect.width()))
            p.setPen(style.c("text"))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class MetalButton(QAbstractButton):
    def __init__(self, text: str, kind: str = "normal", parent: QWidget | None = None):
        super().__init__(parent)
        self.setText(text)
        self.kind = kind  # normal / back / done / primary
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(style.font(9.5, "medium"))

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.update()

    def sizeHint(self) -> QSize:
        w = self.fontMetrics().horizontalAdvance(self.text()) + 24 + (12 if self.kind == "back" else 0)
        return QSize(max(w, 34), 32)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.35)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, style.RADIUS_SMALL + 1, style.RADIUS_SMALL + 1)
        down, hover = self.isDown(), self.underMouse() and self.isEnabled()
        text_color = style.c("text")
        if self.kind == "primary":
            p.fillPath(path, style.c("accent_hover" if hover else "accent"))
            if down:
                p.fillPath(path, style.c("pressed"))
            text_color = style.c("on_accent")
        elif self.kind == "done":
            p.fillPath(path, style.c("accent_soft"))
            if down or hover:
                p.fillPath(path, style.c("pressed" if down else "hover"))
            text_color = style.c("accent")
        else:
            if down or hover:
                p.fillPath(path, style.c("pressed" if down else "hover"))
            if self.kind == "back":
                text_color = style.c("accent")
        text_rect = r
        if self.kind == "back":   # 「‹」畫成細線箭頭
            cy, x = r.center().y(), r.left() + 9
            pen = QPen(text_color, 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            chevron = QPainterPath(QPointF(x + 5, cy - 6.5))
            chevron.lineTo(QPointF(x, cy))
            chevron.lineTo(QPointF(x + 5, cy + 6.5))
            p.drawPath(chevron)
            text_rect = r.adjusted(14, 0, 0, 0)
        p.setPen(text_color)
        p.setFont(self.font())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self.text())

    def enterEvent(self, ev) -> None:
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev) -> None:
        self.update()
        super().leaveEvent(ev)


class Toast(QLabel):
    """在 host 底部中央顯示一段提示，duration 毫秒後淡出。同時只顯示一個，新的會取代舊的。"""

    _current: "Toast | None" = None

    def __init__(self, host: QWidget, text: str, duration: int = 2600):
        super().__init__(text, host)
        # 上一個提示可能已隨它的 host 一起被刪掉（C++ 物件不在了），先確認還活著
        if Toast._current is not None and shiboken6.isValid(Toast._current):
            Toast._current.deleteLater()
        Toast._current = self
        self.setWordWrap(True)
        self.setFont(style.font(10))
        style.sheet(self, "QLabel{background: @tooltip; color: @on_tooltip; border-radius: 12px; padding: 10px 18px;}")
        # 先依文字算寬度再固定，否則 wordWrap 的 QLabel 會縮成很窄
        text_w = self.fontMetrics().horizontalAdvance(text) + 56  # 左右 padding 18 + 邊框 + 餘裕（差幾 px 就會折行）
        self.setFixedWidth(max(120, min(text_w, 560, host.width() - 40)))
        self.adjustSize()
        self.move((host.width() - self.width()) // 2, host.height() - self.height() - 64)  # 不壓到底部工具列
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self.show()
        self.raise_()
        QTimer.singleShot(duration, self, self._fade)  # 以 self 為 context：toast 被刪除時計時器自動作廢

    def _fade(self) -> None:
        anim = QPropertyAnimation(self._fx, b"opacity", self)
        anim.setDuration(400)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.finished.connect(self.deleteLater)
        anim.start()

    def deleteLater(self) -> None:
        if Toast._current is self:
            Toast._current = None
        super().deleteLater()


def show_toast(host: QWidget, text: str, duration: int = 2600) -> Toast:
    return Toast(host, text, duration)
