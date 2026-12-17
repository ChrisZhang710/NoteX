"""釘選參考頁：把一頁（公式表、題目）浮在旁邊看，主視窗繼續翻頁。

內容是釘選當下的快照（含筆跡與文字方塊），之後再改那一頁不會跟著變。拉視窗邊緣改大小，雙擊回到那一頁。
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QScrollArea, QWidget

RENDER_SCALE = 3.0  # 每 point 3 像素，放大到約 2 倍寬仍清楚


class _Page(QWidget):
    def __init__(self, image: QImage):
        super().__init__()
        self.image = image

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(self.rect(), self.image)


class RefWindow(QScrollArea):
    goRequested = Signal(str)  # page_key

    def __init__(self, parent: QWidget, page_key: str, title: str, image: QImage):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.page_key = page_key
        self.setWindowTitle(f"參考：{title}（雙擊回到這頁）")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)  # 出現又消失會讓寬度一直跳
        self.page = _Page(image)
        self.setWidget(self.page)
        self.setMinimumSize(220, 160)
        self.resize(420, 520)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        w, img = self.viewport().width(), self.page.image
        self.page.resize(QSize(w, max(1, round(w * img.height() / max(1, img.width())))))

    def mouseDoubleClickEvent(self, ev) -> None:
        self.goRequested.emit(self.page_key)
