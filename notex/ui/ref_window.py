"""釘選參考頁：把一頁（公式表、題目）浮在旁邊看，主視窗繼續翻頁。

內容是釘選當下的快照（含筆跡與文字方塊），之後再改那一頁不會跟著變。

上面一排工具：縮小／放大（25%～600%，以「符合寬度」為 100%）、符合寬度、整頁、回到這頁。
- 拖動頁面可以平移；滾輪捲動，Ctrl＋滾輪以游標為中心縮放；Ctrl＋＝／－／0 也可以。
- 雙擊頁面回到那一頁。拉視窗邊緣改大小時，維持目前的縮放比例。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QImage, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QToolButton, QVBoxLayout, QWidget

from ..i18n import tr
from . import style

RENDER_SCALE = 3.0  # 每 point 3 像素，放大到約 2 倍寬仍清楚
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.25, 6.0, 1.25

_TOOL = ("QToolButton { color: @text; background: transparent; border: none; border-radius: 6px;"
         " padding: 3px 8px; }"
         "QToolButton:hover { background: @hover; } QToolButton:pressed { background: @pressed; }"
         "QToolButton:checked { background: @accent_soft; color: @accent; }")


class _Page(QWidget):
    def __init__(self, image: QImage):
        super().__init__()
        self.image = image

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(self.rect(), self.image)


class _Scroll(QScrollArea):
    """可拖動平移、Ctrl＋滾輪縮放的捲動區。"""

    def __init__(self, owner: RefWindow):
        super().__init__(owner)
        self.owner = owner
        self._drag: QPoint | None = None
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)  # 出現又消失會讓「符合寬度」一直跳
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, ev) -> None:
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            steps = ev.angleDelta().y() / 120
            if steps:
                self.owner.set_zoom(self.owner.zoom * ZOOM_STEP ** steps, ev.position().toPoint())
            ev.accept()
            return
        super().wheelEvent(ev)

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag = ev.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:
        if self._drag is not None:
            pos = ev.position().toPoint()
            d = pos - self._drag
            self._drag = pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        if self._drag is not None:
            self._drag = None
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev) -> None:
        self.owner.goRequested.emit(self.owner.page_key)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.owner._layout_page()


class RefWindow(QWidget):
    goRequested = Signal(str)  # page_key

    def __init__(self, parent: QWidget, page_key: str, title: str, image: QImage):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.page_key = page_key
        self.zoom = 1.0          # 相對於「符合寬度」
        self.fit_page = False    # True：整頁放進視窗（跟著視窗大小變）
        self.setWindowTitle(tr("參考：{title}", title=title))
        style.sheet(self, "RefWindow { background: @desk; }")

        bar = QWidget(self)
        style.sheet(bar, "QWidget { background: @surface; border-bottom: 1px solid @line; }"
                         "QLabel { color: @text2; border: none; background: transparent; }")
        row = QHBoxLayout(bar)
        row.setContentsMargins(6, 3, 6, 3)
        row.setSpacing(2)
        self.btn_out = self._tool("−", tr("縮小（Ctrl＋－）"), lambda: self.step(-1))
        self.label = QLabel("100%")
        self.label.setMinimumWidth(44)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_in = self._tool("+", tr("放大（Ctrl＋＝）"), lambda: self.step(1))
        self.btn_width = self._tool(tr("符合寬度"), tr("頁寬剛好等於視窗寬（Ctrl＋0）"), self.fit_width)
        self.btn_whole = self._tool(tr("整頁"), tr("整頁放進視窗"), self.fit_whole)
        self.btn_go = self._tool(tr("回到這頁"), tr("主視窗翻到這一頁（也可以雙擊頁面）"),
                                 lambda: self.goRequested.emit(self.page_key))
        for w in (self.btn_out, self.label, self.btn_in, self.btn_width, self.btn_whole):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.btn_go)

        self.scroll = _Scroll(self)
        self.page = _Page(image)
        self.scroll.setWidget(self.page)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(bar)
        lay.addWidget(self.scroll, 1)
        for keys, fn in (("Ctrl+=", lambda: self.step(1)), ("Ctrl++", lambda: self.step(1)),
                         ("Ctrl+-", lambda: self.step(-1)), ("Ctrl+0", self.fit_width)):
            QShortcut(QKeySequence(keys), self, fn)
        self.setMinimumSize(280, 200)
        self.resize(440, 560)

    def _tool(self, text: str, tip: str, fn) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        style.sheet(b, _TOOL)
        b.clicked.connect(lambda _=False: fn())
        return b

    def viewport(self) -> QWidget:
        return self.scroll.viewport()

    # ---- 縮放 -----------------------------------------------------------
    def _fit_width_px(self) -> int:
        return max(1, self.scroll.viewport().width())

    def _page_size(self) -> QSize:
        img = self.page.image
        ratio = img.height() / max(1, img.width())
        if self.fit_page:
            vw, vh = self.scroll.viewport().width(), self.scroll.viewport().height()
            w = min(vw, vh / ratio)
            return QSize(max(1, round(w)), max(1, round(w * ratio)))
        w = self._fit_width_px() * self.zoom
        return QSize(max(1, round(w)), max(1, round(w * ratio)))

    def _layout_page(self) -> None:
        size = self._page_size()
        if size != self.page.size():
            self.page.resize(size)
        if self.fit_page:
            self.zoom = size.width() / self._fit_width_px()
        self.label.setText(f"{round(self.zoom * 100)}%")
        self.btn_whole.setCheckable(True)
        self.btn_whole.setChecked(self.fit_page)
        self.btn_out.setEnabled(self.zoom > ZOOM_MIN + 1e-6)
        self.btn_in.setEnabled(self.zoom < ZOOM_MAX - 1e-6)

    def set_zoom(self, zoom: float, anchor: QPoint | None = None) -> None:
        """改縮放；anchor（viewport 座標）底下那一點縮放後留在原處，沒給就用視窗中央。"""
        zoom = min(ZOOM_MAX, max(ZOOM_MIN, zoom))
        vp = self.scroll.viewport()
        anchor = anchor if anchor is not None else QPoint(vp.width() // 2, vp.height() // 2)
        hbar, vbar = self.scroll.horizontalScrollBar(), self.scroll.verticalScrollBar()
        old = self.page.size()
        # 錨點在頁面上的相對位置（頁面比視窗小、置中時 pos() 有位移）
        fx = (anchor.x() - self.page.x()) / max(1, old.width())
        fy = (anchor.y() - self.page.y()) / max(1, old.height())
        self.fit_page = False
        self.zoom = zoom
        self._layout_page()
        new = self.page.size()
        hbar.setValue(round(fx * new.width() - anchor.x()))
        vbar.setValue(round(fy * new.height() - anchor.y()))

    def step(self, direction: int) -> None:
        self.set_zoom(self.zoom * (ZOOM_STEP if direction > 0 else 1 / ZOOM_STEP))

    def fit_width(self) -> None:
        self.fit_page = False
        self.zoom = 1.0
        self._layout_page()

    def fit_whole(self) -> None:
        self.fit_page = True
        self._layout_page()
