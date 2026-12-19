"""一鍵截圖的拖框遮罩：蓋在閱讀器檢視區上，畫面變暗、十字游標，拖框放開就回報範圍。

Esc 或右鍵取消。框太小（< 8 px）視為取消，避免誤點。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from . import skin


def add_caption(image: QImage, text: str, scale: float) -> QImage:
    """在截圖下方加一條白底小字（書名與頁碼），貼給別人或 AI 時知道出處。scale = 每 point 幾像素。"""
    font = skin.ui_font(9)
    font.setPixelSize(max(12, round(9 * scale)))
    fm = QFontMetricsF(font)
    pad = fm.height() * 0.4
    bar = int(fm.height() + 2 * pad)
    out = QImage(image.width(), image.height() + bar, QImage.Format.Format_RGB32)
    out.fill(QColor("white"))
    p = QPainter(out)
    p.drawImage(0, 0, image)
    p.setPen(QColor("#D0D0D0"))
    p.drawLine(0, image.height(), image.width(), image.height())
    p.setFont(font)
    p.setPen(QColor("#666666"))
    line = fm.elidedText(text, Qt.TextElideMode.ElideMiddle, image.width() - 2 * pad)
    p.drawText(QRectF(pad, image.height(), image.width() - 2 * pad, bar), Qt.AlignmentFlag.AlignVCenter, line)
    p.end()
    return out


class SnipOverlay(QWidget):
    selected = Signal(QRect)
    cancelled = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setGeometry(parent.rect())
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self._start: QPointF | None = None
        self._end: QPointF | None = None
        self.show()
        self.raise_()
        self.setFocus()

    def _rect(self) -> QRectF | None:
        if self._start is None or self._end is None:
            return None
        return QRectF(self._start, self._end).normalized()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        r = self._rect()
        if r is not None:
            hole = QPainterPath()
            hole.addRect(r)
            shade = shade.subtracted(hole)
        p.fillPath(shade, QColor(0, 0, 0, 110))
        if r is not None:
            p.setPen(QPen(QColor("white"), 1.5, Qt.PenStyle.DashLine))
            p.drawRect(r)
            p.setFont(skin.ui_font(9))
            p.drawText(r.bottomRight() + QPointF(-70, 16), f"{int(r.width())} × {int(r.height())}")
        else:
            p.setPen(QColor("white"))
            p.setFont(skin.ui_font(12, bold=True))
            p.drawText(QRectF(self.rect()).adjusted(0, 20, 0, 0), Qt.AlignmentFlag.AlignHCenter,
                       tr("拖曳框選要截圖的範圍（Esc 取消）"))

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        self._start = self._end = ev.position()
        self.update()

    def mouseMoveEvent(self, ev) -> None:
        if self._start is not None:
            self._end = ev.position()
            self.update()

    def mouseReleaseEvent(self, ev) -> None:
        r = self._rect()
        if ev.button() != Qt.MouseButton.LeftButton or r is None:
            return
        self.hide()
        self.deleteLater()
        if r.width() < 8 or r.height() < 8:
            self.cancelled.emit()
        else:
            self.selected.emit(r.toRect())

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape:
            self._cancel()

    def _cancel(self) -> None:
        self.hide()
        self.deleteLater()
        self.cancelled.emit()
