"""參考小窗：把一頁（公式表、題目）放在旁邊看，主視窗繼續翻頁。

兩種擺法（工具列「停靠／浮動」切換，閱讀器記住上次用哪種）：
- 浮動：獨立的小視窗，可以拖到任何地方、拉邊緣改大小。
- 停靠：固定在書頁下方（閱讀器的上下分割），拖中間的分隔線改高度。

工具列（窄的時候自動排成兩列）：
- ‹ 頁碼 › 目錄：在小窗裡換頁。頁碼框打課本上印的頁碼（237、xii，或 #37 = 檔案第 37 頁）按 Enter；
  PageUp／PageDown 也能翻。目錄選單照書的目錄分層。換頁時由閱讀器重新渲染（含當下的筆跡與文字方塊）。
- 停靠或浮動時，頁面在螢幕上的大小不變（只換視窗大小），直到自己再縮放。
- － 100% ＋ 符合寬度 整頁：縮放（25%～600%，以「符合寬度」為 100%）。拖動頁面平移；Ctrl＋滾輪以游標為中心縮放；
  Ctrl＋＝／－／0 也可以。
- 回到這頁（也可以雙擊頁面）：主視窗翻到小窗這一頁。

頁面怎麼來：小窗只發 pageRequested(閱讀順序第幾頁)，閱讀器渲染好再呼叫 set_page()。
小窗記著沒有劃記的底圖（base）：主視窗在同一頁寫字、擦掉、改紙色時，閱讀器把劃記重新疊上去呼叫 refresh()，
位置與縮放不動。
頁碼、目錄透過 nav（RefNav）問閱讀器，小窗本身不碰書與渲染。
"""

from __future__ import annotations

from typing import Protocol

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QImage, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMenu, QScrollArea, QToolButton, QToolTip,
                               QVBoxLayout, QWidget)

from ..i18n import tr
from . import style

RENDER_SCALE = 3.0  # 每 point 3 像素，放大到約 2 倍寬仍清楚
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.25, 6.0, 1.25
TOC_TITLE_MAX = 48  # 目錄選單一項最多幾個字

_TOOL = ("QToolButton { color: @text; background: transparent; border: none; border-radius: 6px;"
         " padding: 3px 8px; }"
         "QToolButton:hover { background: @hover; } QToolButton:pressed { background: @pressed; }"
         "QToolButton:checked { background: @accent_soft; color: @accent; }"
         "QToolButton:disabled { color: @text3; }"
         "QToolButton::menu-indicator { image: none; width: 0; }")
_EDIT = ("QLineEdit { background: @field; color: @text; border: 1px solid @line2; border-radius: 6px;"
         " padding: 2px 4px; }"
         "QLineEdit:focus { border-color: @accent; }")
_EDIT_BAD = _EDIT.replace("border: 1px solid @line2", "border: 1px solid @danger")


class RefNav(Protocol):
    """小窗問閱讀器的事（ReaderWindow 裡的 _RefNav 實作）。頁都是閱讀順序的索引。"""

    def count(self) -> int: ...
    def key(self, index: int) -> str: ...
    def title(self, index: int) -> str: ...      # 「第 237 頁」「方格紙（第 237 頁後）」
    def label(self, index: int) -> str: ...      # 頁碼框顯示的：「237」
    def last_label(self) -> str: ...             # 頁碼框後面的「/ 812」
    def resolve(self, text: str) -> int | None: ...
    def toc(self) -> list[tuple[int, str, int | None]]: ...  # [(層級, 標題, 第幾頁)]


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
    goRequested = Signal(str)     # page_key：主視窗翻到這頁
    pageRequested = Signal(int)   # 小窗要看閱讀順序第幾頁（閱讀器渲染好呼叫 set_page）
    dockRequested = Signal(bool)  # True：停靠到書頁下方；False：變回浮動小窗
    closed = Signal()             # 關掉了（停靠時閱讀器要把高度還給書頁）

    def __init__(self, parent: QWidget, nav: RefNav, index: int, image: QImage):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.nav = nav
        self.index = index               # 閱讀順序第幾頁
        self.page_key = nav.key(index)
        self.base = QImage()     # 沒有劃記、沒有紙色的頁面圖（閱讀器重疊劃記用）
        self.zoom = 1.0          # 相對於「符合寬度」
        self.fit_page = False    # True：整頁放進視窗（跟著視窗大小變）
        self.docked = False
        self._keep_px: int | None = None  # 停靠／浮動之後要維持的頁寬（像素）；自己縮放就取消
        style.sheet(self, "RefWindow { background: @desk; }")

        self.bar = QWidget(self)
        self.bar.setObjectName("refbar")
        style.sheet(self.bar, "#refbar { background: @surface; border-bottom: 1px solid @line; }"
                              "QLabel { color: @text2; border: none; background: transparent; }")
        # 換頁
        self.btn_prev = self._tool("‹", tr("上一頁（PageUp）"), lambda: self.go(self.index - 1))
        self.page_edit = QLineEdit()
        self.page_edit.setFixedWidth(52)
        self.page_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_edit.setToolTip(tr("輸入課本上印的頁碼按 Enter（例如 237、xii，或 #37 表示檔案第 37 頁）"))
        style.sheet(self.page_edit, _EDIT)
        self.page_edit.returnPressed.connect(self._typed)
        self.page_edit.textEdited.connect(lambda _t: style.sheet(self.page_edit, _EDIT))
        self.total = QLabel("/ " + nav.last_label())
        self.btn_next = self._tool("›", tr("下一頁（PageDown）"), lambda: self.go(self.index + 1))
        self.btn_toc = self._tool(tr("目錄") + " ▾", tr("照書的目錄跳到某一章、某一節"), self.show_toc)
        # 縮放
        self.btn_out = self._tool("−", tr("縮小（Ctrl＋－）"), lambda: self.step(-1))
        self.label = QLabel("100%")
        self.label.setMinimumWidth(44)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_in = self._tool("+", tr("放大（Ctrl＋＝）"), lambda: self.step(1))
        self.btn_width = self._tool(tr("符合寬度"), tr("頁寬剛好等於視窗寬（Ctrl＋0）"), self.fit_width)
        self.btn_whole = self._tool(tr("整頁"), tr("整頁放進視窗"), self.fit_whole)
        self.btn_whole.setCheckable(True)
        # 其他
        self.btn_go = self._tool(tr("回到這頁"), tr("主視窗翻到這一頁（也可以雙擊頁面）"),
                                 lambda: self.goRequested.emit(self.page_key))
        self.btn_dock = self._tool("", "", lambda: self.dockRequested.emit(not self.docked))
        self.btn_close = self._tool("✕", tr("關閉參考小窗"), self.close)
        self.groups = [self._group(self.btn_prev, self.page_edit, self.total, self.btn_next, self.btn_toc),
                       self._group(self.btn_out, self.label, self.btn_in, self.btn_width, self.btn_whole),
                       self._group(self.btn_go, self.btn_dock, self.btn_close)]
        self.rows = QVBoxLayout(self.bar)
        self.rows.setContentsMargins(6, 3, 6, 3)
        self.rows.setSpacing(0)
        self.row1, self.row2 = QHBoxLayout(), QHBoxLayout()
        for row in (self.row1, self.row2):
            row.setSpacing(6)
            self.rows.addLayout(row)
        self._two_rows: bool | None = None

        self.scroll = _Scroll(self)
        self.page = _Page(image)
        self.scroll.setWidget(self.page)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        lay.addWidget(self.scroll, 1)
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        for keys, fn in (("Ctrl+=", lambda: self.step(1)), ("Ctrl++", lambda: self.step(1)),
                         ("Ctrl+-", lambda: self.step(-1)), ("Ctrl+0", self.fit_width),
                         ("PgUp", lambda: self.go(self.index - 1)), ("PgDown", lambda: self.go(self.index + 1))):
            QShortcut(QKeySequence(keys), self, fn, context=ctx)
        self.setMinimumSize(300, 200)
        self.resize(460, 580)
        self.set_docked(False)
        self._show_index()

    def _tool(self, text: str, tip: str, fn) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        style.sheet(b, _TOOL)
        b.clicked.connect(lambda _=False: fn())
        return b

    @staticmethod
    def _group(*widgets: QWidget) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        for w in widgets:
            row.addWidget(w)
        return box

    def viewport(self) -> QWidget:
        return self.scroll.viewport()

    # ---- 工具列排版：放得下排一列，放不下把縮放那組移到第二列 ----------------
    def _arrange(self) -> None:
        nav, zoom, acts = self.groups
        need = sum(g.sizeHint().width() for g in self.groups) + 2 * 16 + 12
        two = self.width() < need
        if two == self._two_rows:
            return
        self._two_rows = two
        for row in (self.row1, self.row2):
            while row.count():
                row.takeAt(0)
        if two:
            self.row1.addWidget(nav)
            self.row1.addStretch(1)
            self.row1.addWidget(acts)
            self.row2.addWidget(zoom)
            self.row2.addStretch(1)
        else:
            self.row1.addWidget(nav)
            self.row1.addSpacing(16)
            self.row1.addWidget(zoom)
            self.row1.addStretch(1)
            self.row1.addWidget(acts)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._arrange()

    def closeEvent(self, ev) -> None:
        super().closeEvent(ev)
        self.docked = False
        self.closed.emit()

    # ---- 停靠／浮動 ---------------------------------------------------------
    def hold_size(self) -> None:
        """閱讀器搬動小窗（停靠／浮動）之前呼叫：頁面維持現在在螢幕上的寬度，直到自己再縮放。"""
        if not self.fit_page and self.page.width() > 1:
            self._keep_px = self.page.width()

    def set_docked(self, on: bool) -> None:
        """只改外觀（按鈕文字、關閉鈕）；真正搬到哪裡由閱讀器做。"""
        self.docked = on
        if on:
            self.btn_dock.setText("⇱ " + tr("浮動"))
            self.btn_dock.setToolTip(tr("變回可以拖到任何地方的浮動小窗"))
        else:
            self.btn_dock.setText("⇲ " + tr("停靠"))
            self.btn_dock.setToolTip(tr("固定在書頁下方"))
        self.btn_close.setVisible(on)  # 浮動時用視窗標題列的關閉
        self.groups[2].adjustSize()
        self._two_rows = None
        self._arrange()

    # ---- 換頁 -----------------------------------------------------------
    def _show_index(self) -> None:
        n = self.nav.count()
        self.page_edit.setText(self.nav.label(self.index))
        self.page_edit.setToolTip(tr("{title}（檔案第 {i} / {n} 頁）", title=self.nav.title(self.index),
                                     i=self.index + 1, n=n) + "\n" +
                                  tr("輸入課本上印的頁碼按 Enter（例如 237、xii，或 #37 表示檔案第 37 頁）"))
        self.btn_prev.setEnabled(self.index > 0)
        self.btn_next.setEnabled(self.index + 1 < n)
        self.setWindowTitle(tr("參考：{title}", title=self.nav.title(self.index)))

    def go(self, index: int) -> None:
        """換到閱讀順序第 index 頁：頁碼先換，圖等閱讀器渲染好（set_page）再換。"""
        index = max(0, min(self.nav.count() - 1, index))
        if index == self.index:
            self._show_index()
            return
        self.index = index
        self.page_key = self.nav.key(index)
        self._show_index()
        self.pageRequested.emit(index)

    def _typed(self) -> None:
        text = self.page_edit.text().strip()
        index = self.nav.resolve(text) if text else None
        if index is None:
            style.sheet(self.page_edit, _EDIT_BAD)
            QToolTip.showText(self.page_edit.mapToGlobal(QPoint(0, self.page_edit.height())),
                              tr("找不到第「{page}」頁", page=text), self.page_edit)
            return
        style.sheet(self.page_edit, _EDIT)
        self.go(index)
        self.scroll.setFocus()

    def set_page(self, index: int, image: QImage, base: QImage | None = None) -> None:
        """閱讀器渲染好的頁（base：沒有劃記的底圖）。不是目前要看的那頁（翻太快，舊的才到）就不理。"""
        if index != self.index:
            return
        if base is not None:
            self.base = base
        self.page.image = image
        self.page.update()
        self._layout_page()
        self.scroll.verticalScrollBar().setValue(0)
        self.scroll.horizontalScrollBar().setValue(0)

    def refresh(self, image: QImage) -> None:
        """同一頁的劃記或紙色變了：換圖，捲動位置與縮放不動。"""
        if image.size() != self.page.image.size():
            self.page.image = image
            self._layout_page()
        else:
            self.page.image = image
        self.page.update()

    def build_toc_menu(self) -> QMenu:
        """書的目錄：有子項目的章變成子選單（第一項是那一章本身）。"""
        menu = QMenu(self)
        entries = self.nav.toc()
        if not entries:
            menu.addAction(tr("這本書沒有目錄")).setEnabled(False)
            return menu
        stack: list[tuple[int, QMenu]] = [(0, menu)]

        def short(text: str) -> str:
            text = " ".join(text.split())
            return text if len(text) <= TOC_TITLE_MAX else text[:TOC_TITLE_MAX - 1] + "…"

        for n, (level, title, index) in enumerate(entries):
            while len(stack) > 1 and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1]
            label = self.nav.label(index) if index is not None else ""
            has_children = n + 1 < len(entries) and entries[n + 1][0] > level
            if has_children:
                sub = parent.addMenu(short(title))
                a = sub.addAction(short(title) + (f"\t{label}" if label else ""))
                sub.addSeparator()
                stack.append((level, sub))
            else:
                a = parent.addAction(short(title) + (f"\t{label}" if label else ""))
            a.setEnabled(index is not None)
            if index is not None:
                a.triggered.connect(lambda _=False, i=index: self.go(i))
        return menu

    def show_toc(self) -> None:
        self.build_toc_menu().exec(self.btn_toc.mapToGlobal(self.btn_toc.rect().bottomLeft()))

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
        if self._keep_px and not self.fit_page:
            self.zoom = min(ZOOM_MAX, max(ZOOM_MIN, self._keep_px / self._fit_width_px()))
        size = self._page_size()
        if size != self.page.size():
            self.page.resize(size)
        if self.fit_page:
            self.zoom = size.width() / self._fit_width_px()
        self.label.setText(f"{round(self.zoom * 100)}%")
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
        self._keep_px = None
        self.zoom = zoom
        self._layout_page()
        new = self.page.size()
        hbar.setValue(round(fx * new.width() - anchor.x()))
        vbar.setValue(round(fy * new.height() - anchor.y()))

    def step(self, direction: int) -> None:
        self.set_zoom(self.zoom * (ZOOM_STEP if direction > 0 else 1 / ZOOM_STEP))

    def fit_width(self) -> None:
        self.fit_page = False
        self._keep_px = None
        self.zoom = 1.0
        self._layout_page()

    def fit_whole(self) -> None:
        self.fit_page = True
        self._keep_px = None
        self._layout_page()

