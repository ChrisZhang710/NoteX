"""共用的擬物化外框元件：金屬工具列、工具列按鈕、浮動提示（toast）。

MetalBar：高 44 px 的藍灰金屬列，左／中／右三區各是一個 QHBoxLayout（left、center、right 屬性）。
MetalButton：圓角內凹按鈕；kind="back" 時左側是箭頭形（iOS 的「‹ 返回」），kind="done" 是亮藍色（編輯中的「完成」）。
Toast：疊在任一元件上方的黑色半透明圓角提示，幾秒後自動淡出。
"""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import QPropertyAnimation, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QWidget

from . import skin

BAR_HEIGHT = 44


class MetalBar(QWidget):
    def __init__(self, title: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(BAR_HEIGHT)
        self.title = title
        outer = QHBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(8)
        self.left = QHBoxLayout()
        self.center = QHBoxLayout()
        self.right = QHBoxLayout()
        for lay in (self.left, self.center, self.right):
            lay.setSpacing(6)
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
        skin.paint_metal_bar(p, QRectF(self.rect()))
        if self.title and self.center.count() == 0:
            # 標題放在整條正中央（不受左右按鈕寬度影響），太長就截斷
            fm_rect = QRectF(self.width() * 0.25, 0, self.width() * 0.5, self.height())
            font = skin.ui_font(13, bold=True)
            p.setFont(font)
            text = p.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, int(fm_rect.width()))
            skin.draw_embossed_text(p, fm_rect, text, font, shadow=QColor(40, 55, 80, 200), dy=-1)


class MetalButton(QAbstractButton):
    def __init__(self, text: str, kind: str = "normal", parent: QWidget | None = None):
        super().__init__(parent)
        self.setText(text)
        self.kind = kind  # normal / back / done
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(skin.ui_font(10, bold=True))

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.update()

    def sizeHint(self) -> QSize:
        w = self.fontMetrics().horizontalAdvance(self.text()) + 22 + (10 if self.kind == "back" else 0)
        return QSize(max(w, 48), 30)

    def _shape(self, r: QRectF) -> QPainterPath:
        path = QPainterPath()
        if self.kind == "back":
            arrow = 11.0
            rad = 5.0
            path.moveTo(r.left(), r.center().y())
            path.lineTo(r.left() + arrow, r.top())
            path.lineTo(r.right() - rad, r.top())
            path.quadTo(r.right(), r.top(), r.right(), r.top() + rad)
            path.lineTo(r.right(), r.bottom() - rad)
            path.quadTo(r.right(), r.bottom(), r.right() - rad, r.bottom())
            path.lineTo(r.left() + arrow, r.bottom())
            path.closeSubpath()
        else:
            path.addRoundedRect(r, 5, 5)
        return path

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -1.5)
        shape = self._shape(r)
        # 底部 1 px 亮邊（按鈕嵌在金屬列裡的感覺）
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        p.drawPath(shape.translated(0, 1))
        if self.kind == "done":
            top, bottom = QColor("#6FA4F0"), QColor("#2D6AD6")
        else:
            top, bottom = QColor("#7F98BB"), QColor("#4C6A93")
        if self.isDown():
            top, bottom = bottom.darker(115), top.darker(115)
        elif self.underMouse() and self.isEnabled():
            top, bottom = top.lighter(108), bottom.lighter(108)
        if not self.isEnabled():
            # 停用：整顆變淡（iOS 的作法）。只把顏色調亮的話，光澤分界線會穿過淡色的字，看起來像刪除線
            p.setOpacity(0.45)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, top)
        g.setColorAt(0.5, top.darker(103))
        g.setColorAt(0.51, bottom.lighter(105))
        g.setColorAt(1, bottom)
        p.setBrush(g)
        p.setPen(QPen(QColor(35, 50, 75), 1))
        p.drawPath(shape)
        # 內陰影高光
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self._shape(r.adjusted(1, 1, -1, -1)))
        text_rect = r.adjusted(10 if self.kind == "back" else 0, 0, 0, 0)
        skin.draw_embossed_text(p, text_rect, self.text(), self.font(), color=QColor("white"),
                                shadow=QColor(30, 40, 60, 180), dy=-1)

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
        self.setFont(skin.ui_font(10.5))
        self.setStyleSheet("QLabel{background: rgba(24,20,14,215); color: #FFF8E8; border-radius: 12px;"
                           " border: 1px solid rgba(255,240,210,60); padding: 10px 18px;}")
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
