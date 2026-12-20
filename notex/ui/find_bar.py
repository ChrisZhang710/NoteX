"""在此頁搜尋（Ctrl+F）：浮在書頁右上角的搜尋列，找這一頁的內文、手寫（手寫索引）與文字方塊。

- 打字停一下就找；Enter／▼ 下一個、Shift+Enter／▲ 上一個（到底了繞回來），目前這個標得比較深。
- 換頁時用同一個字在新的一頁再找一次；Esc 或 ✕ 收起來並清掉標記。
- 「整本書」或在搜尋列裡再按一次 Ctrl+F：把字帶到側欄的全書搜尋。
- 內文經渲染行程找（主行程不碰 PyMuPDF），結果經 signal 回主執行緒；舊的結果用序號丟掉。
- 手寫還沒認完的頁：先叫手寫索引馬上認，認好後再補上（計數旁邊顯示「…」）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLineEdit, QToolButton, QWidget

from ..i18n import tr
from . import ink, ink_index, style

if TYPE_CHECKING:
    from .reader import ReaderWindow

DELAY_MS = 180
MARGIN = 12

_SHEET = ("FindBar { background: @surface; border: 1px solid @line2; border-radius: 10px; }"
          "QLabel { color: @text2; background: transparent; border: none; }"
          "QLineEdit { background: @field; color: @text; border: 1px solid @line2; border-radius: 6px;"
          " padding: 3px 6px; }"
          "QLineEdit:focus { border-color: @accent; }"
          "QToolButton { color: @text; background: transparent; border: none; border-radius: 6px; padding: 3px 6px; }"
          "QToolButton:hover { background: @hover; }"
          "QToolButton:disabled { color: @text3; }"
          "QToolButton#book { color: @accent; }")


def order(box) -> tuple:
    """由上而下、同一行由左而右。"""
    return round(box[1] / 6), box[0]


class FindBar(QFrame):
    queryChanged = Signal(str)   # 打字停一下後
    step = Signal(int)           # +1 下一個、-1 上一個
    wholeBook = Signal(str)      # 改成找整本書
    closed = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("FindBar")
        style.sheet(self, _SHEET)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 3)
        shadow.setColor(style.c("shadow"))
        self.setGraphicsEffect(shadow)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(tr("在這頁搜尋"))
        self.edit.setClearButtonEnabled(True)
        self.edit.setMinimumWidth(170)
        self.edit.installEventFilter(self)
        self.count = QLabel()
        self.count.setMinimumWidth(44)
        self.count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.prev = self._button("▲", tr("上一個（Shift+Enter）"), lambda: self.step.emit(-1))
        self.next = self._button("▼", tr("下一個（Enter）"), lambda: self.step.emit(1))
        self.book = self._button(tr("整本書"), tr("改成搜尋整本書（Ctrl+F）"), self._whole_book)
        self.book.setObjectName("book")
        close = self._button("✕", tr("關閉（Esc）"), self.close_bar)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 6, 6)
        lay.setSpacing(2)
        for w in (self.edit, self.count, self.prev, self.next, self.book, close):
            lay.addWidget(w)
        self._timer = QTimer(self, singleShot=True, interval=DELAY_MS)
        self._timer.timeout.connect(lambda: self.queryChanged.emit(self.text()))
        self.edit.textChanged.connect(lambda _t: self._timer.start())
        parent.installEventFilter(self)
        self.hide()

    def _button(self, text: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(slot)
        return b

    def text(self) -> str:
        return self.edit.text().strip()

    def open(self, text: str | None = None) -> None:
        if text is not None and text != self.edit.text():
            self.edit.setText(text)
        self.show()
        self.raise_()
        self._place()
        self.edit.setFocus()
        self.edit.selectAll()
        if self.text():
            self._timer.stop()
            self.queryChanged.emit(self.text())

    def close_bar(self) -> None:
        if self.isVisible():
            self._timer.stop()
            self.hide()
            self.closed.emit()

    def set_count(self, current: int, total: int, pending: bool = False) -> None:
        if not self.text():
            label = ""
        elif total:
            label = f"{current + 1}/{total}"
        else:
            label = "…" if pending else tr("這頁沒有")
        if pending and total:
            label += "…"
        self.count.setText(label)
        self.count.setToolTip(tr("手寫還在辨識，認好會再補上") if pending else "")
        self.prev.setEnabled(total > 1)
        self.next.setEnabled(total > 1)

    def flush(self) -> None:
        """還在等打字停頓的話現在就找。"""
        if self._timer.isActive():
            self._timer.stop()
            self.queryChanged.emit(self.text())

    def _whole_book(self) -> None:
        self.wholeBook.emit(self.text())

    def _place(self) -> None:
        p = self.parentWidget()
        self.adjustSize()
        self.move(max(MARGIN, p.width() - self.width() - MARGIN), MARGIN)

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.parentWidget() and ev.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        elif obj is self.edit and ev.type() == QEvent.Type.KeyPress:
            key = ev.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.flush()
                self.step.emit(-1 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
                return True
            if key == Qt.Key.Key_Escape:
                self.close_bar()
                return True
            if ev.matches(QKeySequence.StandardKey.Find):
                self._whole_book()
                return True
        return super().eventFilter(obj, ev)


class PageFinder(QObject):
    """在此頁搜尋的邏輯：找這一頁的內文、手寫、文字方塊，記住結果與目前是第幾個。"""

    _reply = Signal(int, object)  # 序號、渲染行程的結果

    def __init__(self, reader: "ReaderWindow"):
        super().__init__(reader)
        self.reader = reader
        self.bar = FindBar(reader.views)
        self.bar.queryChanged.connect(lambda _t: self.search())
        self.bar.step.connect(self.step)
        self.bar.wholeBook.connect(self._whole_book)
        self.bar.closed.connect(self.clear)
        self.key: str | None = None       # 結果屬於哪一頁
        self.hits: list[list[float]] = []  # 頁面 point 的外框，由上而下
        self.current = -1
        self.pending = False               # 手寫還沒認完
        self.moved = False                 # 使用者按過上一個／下一個：結果補上時停在原本那個
        self._run = 0
        self._parts: dict[str, list] = {}
        self._reply.connect(self._got_pdf, Qt.ConnectionType.QueuedConnection)

    # ---- 開關 -----------------------------------------------------------
    def open(self) -> None:
        """Ctrl+F：打開；已經在打字了再按一次就改找整本書。"""
        if self.bar.isVisible() and self.bar.edit.hasFocus():
            self._whole_book(self.bar.text())
            return
        selected = self.reader.textsel.text().strip()
        self.bar.open(selected if selected and "\n" not in selected and len(selected) <= 60 else None)

    def active(self) -> bool:
        return self.bar.isVisible() and bool(self.bar.text())

    def clear(self) -> None:
        self._run += 1
        had = bool(self.hits)
        self.key, self.hits, self.current, self.pending, self._parts = None, [], -1, False, {}
        self.bar.set_count(-1, 0)
        if had:
            self.reader._refresh_page()

    def _whole_book(self, text: str) -> None:
        self.bar.close_bar()
        self.reader.search_book(text)

    # ---- 找 -------------------------------------------------------------
    def search(self, keep: bool = False) -> None:
        """在目前頁找 bar 裡的字。keep：保留目前是第幾個（同一頁補上新結果時）。"""
        r = self.reader
        q = self.bar.text()
        before = self.hits[self.current] if keep and 0 <= self.current < len(self.hits) else None
        if not keep:
            self.moved = False
        self._run += 1
        if not q or not r.doc or r.annot is None:
            self.clear()
            return
        key = r.page_key()
        if key != self.key:
            before = None
        self.key = key
        index = r.annot.ink_index
        self.pending = index.page_pending(key)
        if self.pending:
            index.flush()
        handwriting = [b for b, _ in index.find(key, q)] if ink_index.enabled() else []
        parts = {"ink": handwriting, "text": self._textboxes(key, q),
                 "pdf": self._parts.get("pdf", []) if keep else []}
        self._parts = parts
        pdf_page = r.pages[r.page].source_page if 0 <= r.page < len(r.pages) else None
        if pdf_page is not None:
            run = self._run

            def done(fut) -> None:
                result = None if fut.cancelled() or fut.exception() else fut.result()
                try:
                    self._reply.emit(run, result)
                except RuntimeError:
                    pass  # 視窗已經關掉

            r.client.search(r.doc["doc"], pdf_page, q).add_done_callback(done)
        else:
            parts["pdf"] = []
        self._combine(before)

    def _textboxes(self, key: str, q: str) -> list[list[float]]:
        out = []
        for n in self.reader.annot.store.notes(key, images=False):
            if n.kind == "textbox" and q.casefold() in n.body.casefold():
                rect = ink.textbox_rect(n, QPointF(0, 0), 1.0)
                out.append([rect.left(), rect.top(), rect.right(), rect.bottom()])
        return out

    def _got_pdf(self, run: int, result) -> None:
        if run != self._run:
            return
        self._parts["pdf"] = list(result["rects"]) if result else []
        before = self.hits[self.current] if 0 <= self.current < len(self.hits) else None
        self._combine(before)

    def _combine(self, before) -> None:
        hits = [list(map(float, b)) for part in ("pdf", "ink", "text") for b in self._parts.get(part, [])]
        hits.sort(key=order)
        self.hits = hits
        self.current = hits.index(before) if self.moved and before in hits else (0 if hits else -1)
        self.bar.set_count(self.current, len(hits), self.pending)
        self._reveal()
        self.reader._refresh_page()

    def step(self, delta: int) -> None:
        if not self.hits:
            return
        self.current = (self.current + delta) % len(self.hits)
        self.moved = True
        self.bar.set_count(self.current, len(self.hits), self.pending)
        self._reveal()
        self.reader._refresh_page()

    def _reveal(self) -> None:
        """放大檢視時捲到目前這個（捲頁檢視整頁都看得到）。"""
        r = self.reader
        if r.mode != "canvas" or not (0 <= self.current < len(self.hits)):
            return
        x0, y0, x1, y1 = self.hits[self.current]
        page = r.canvas.page_rect()
        cx = page.left() + (x0 + x1) / 2 * r.zoom
        cy = page.top() + (y0 + y1) / 2 * r.zoom
        r.scroll.ensureVisible(int(cx), int(cy), int((x1 - x0) * r.zoom / 2 + 60), int((y1 - y0) * r.zoom / 2 + 80))

    # ---- 閱讀器通知 ---------------------------------------------------------
    def page_changed(self) -> None:
        if self.active():
            self.search()
        elif self.hits:
            self.clear()

    def ink_updated(self, keys: list) -> None:
        if self.active() and (self.key in keys or not keys):
            self.search(keep=True)

    def annotations_changed(self, key: str) -> None:
        """文字方塊改了：重找（手寫等索引認好再補）。"""
        if self.active() and key == self.key:
            self.search(keep=True)

    # ---- 畫 -------------------------------------------------------------
    def rects(self, key: str) -> list:
        return self.hits if key == self.key else []

    def current_rect(self, key: str):
        return self.hits[self.current] if key == self.key and 0 <= self.current < len(self.hits) else None
