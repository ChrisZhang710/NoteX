"""選取 PDF 裡的文字（選字工具）並翻譯。

- 字的位置一頁一頁向渲染行程要（client.words，閱讀順序，座標是看到的頁面 point），跟 links.py 同一套做法。
- 拖曳：從按下處最近的字選到放開處最近的字（照閱讀順序，跟一般 PDF 閱讀器一樣）；雙擊選一個字。
- 放開滑鼠就翻譯（TranslatePopup）；Ctrl＋C 複製選到的文字。換頁、換工具時清掉選取。
- 掃描版 PDF 沒有文字層，選不到字：提示使用者。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter

from ..i18n import tr
from .chrome import show_toast

if TYPE_CHECKING:
    from .reader import ReaderWindow

_CJK_END = re.compile(r"[\u3000-\u9fff\uff00-\uffef]$")
_CJK_START = re.compile(r"^[\u3000-\u9fff\uff00-\uffef]")


def join_words(words: list) -> str:
    """選到的字接成文字：同一行用空白（中文字之間不加），換行處用換行。"""
    out, prev = [], None
    for w in words:
        if prev is not None:
            same_line = (w[5], w[6]) == (prev[5], prev[6])
            if not same_line:
                out.append("\n")
            elif not (_CJK_END.search(prev[4]) and _CJK_START.search(w[4])):
                out.append(" ")
        out.append(w[4])
        prev = w
    return "".join(out)


def nearest(words: list, x: float, y: float) -> int | None:
    """(x, y) 底下的字；不在任何字上時取最近的（同一行優先）。"""
    if not words:
        return None
    best, best_d = None, None
    for i, w in enumerate(words):
        x0, y0, x1, y1 = w[:4]
        if x0 <= x <= x1 and y0 <= y <= y1:
            return i
        dx = max(x0 - x, 0.0, x - x1)
        dy = max(y0 - y, 0.0, y - y1)
        d = dy * 4 + dx      # 垂直距離加重：先找到那一行
        if best_d is None or d < best_d:
            best, best_d = i, d
    return best


class TextSelection(QObject):
    selectionChanged = Signal()
    _words_ready = Signal(int, int, object)

    def __init__(self, reader: "ReaderWindow"):
        super().__init__(reader)
        self.reader = reader
        self._run = 0
        self._words: dict[int, list | None] = {}   # PDF 頁序 → 字；None = 已經在問
        self.page_key = ""
        self.anchor: int | None = None
        self.span: tuple[int, int] | None = None   # 選到的字（含頭尾的索引）
        self._press_pos = QPointF()
        self.dragged = False                        # 按下之後有沒有真的拖（只點一下不算選取）
        self._words_ready.connect(self._got, Qt.ConnectionType.QueuedConnection)

    def reset(self) -> None:
        self._run += 1
        self._words = {}
        self.clear()

    def clear(self) -> None:
        if self.span is not None or self.anchor is not None:
            self.span = self.anchor = None
            self.selectionChanged.emit()

    # ---- 資料 -----------------------------------------------------------
    def _source(self) -> int | None:
        r = self.reader
        if not r.doc or r.is_grid():
            return None
        return r.pages[r.page].source_page

    def page_changed(self) -> None:
        self.clear()
        src = self._source()
        if src is not None and src not in self._words:
            self._words[src] = None
            fut = self.reader.client.words(self.reader.doc["doc"], src)
            run = self._run

            def done(f) -> None:
                result = None if f.cancelled() or f.exception() else f.result()
                try:
                    self._words_ready.emit(run, src, result)
                except RuntimeError:
                    pass
            fut.add_done_callback(done)

    def _got(self, run: int, src: int, words) -> None:
        if run == self._run:
            self._words[src] = words or []

    def words(self) -> list | None:
        """目前頁的字；還在讀取時回傳 None。"""
        src = self._source()
        return None if src is None else self._words.get(src)

    # ---- 滑鼠 -----------------------------------------------------------
    def _point(self, pos: QPointF, origin: QPointF, zoom: float) -> tuple[float, float]:
        return (pos.x() - origin.x()) / zoom, (pos.y() - origin.y()) / zoom

    def press(self, pos: QPointF, origin: QPointF, zoom: float) -> None:
        words = self.words()
        if words is None:
            self.page_changed()
            return
        if not words:
            show_toast(self.reader, tr("這一頁沒有文字層（可能是掃描版），選不到字"), 3000)
            return
        i = nearest(words, *self._point(pos, origin, zoom))
        self._press_pos, self.dragged = QPointF(pos), False
        self.anchor = i
        self.span = (i, i)
        self.page_key = self.reader.page_key()
        self.selectionChanged.emit()

    def move(self, pos: QPointF, origin: QPointF, zoom: float) -> None:
        words = self.words()
        if self.anchor is None or not words:
            return
        if (pos - self._press_pos).manhattanLength() > 4:
            self.dragged = True
        i = nearest(words, *self._point(pos, origin, zoom))
        span = (min(self.anchor, i), max(self.anchor, i))
        if span != self.span:
            self.span = span
            self.selectionChanged.emit()

    def release(self) -> str:
        """放開滑鼠：回傳選到的文字（沒有就空字串）。只點一下沒拖：清掉選取（雙擊才選一個字）。"""
        self.anchor = None
        if not self.dragged:
            self.clear()
            return ""
        return self.text()

    def select_word(self, pos: QPointF, origin: QPointF, zoom: float) -> str:
        """雙擊：選一個字。"""
        words = self.words()
        if not words:
            return ""
        x, y = self._point(pos, origin, zoom)
        i = nearest(words, x, y)
        x0, y0, x1, y1 = words[i][:4]
        if not (x0 - 4 <= x <= x1 + 4 and y0 - 4 <= y <= y1 + 4):
            return ""
        self.span, self.anchor, self.page_key = (i, i), None, self.reader.page_key()
        self.selectionChanged.emit()
        return self.text()

    # ---- 結果 -----------------------------------------------------------
    def selected(self) -> list:
        words = self.words()
        if self.span is None or not words or self.page_key != self.reader.page_key():
            return []
        a, b = self.span
        return words[a:b + 1]

    def text(self) -> str:
        return join_words(self.selected())

    def rect(self) -> QRectF | None:
        """選取範圍的外框（頁面 point）。"""
        sel = self.selected()
        if not sel:
            return None
        return QRectF(QPointF(min(w[0] for w in sel), min(w[1] for w in sel)),
                      QPointF(max(w[2] for w in sel), max(w[3] for w in sel)))

    def copy(self) -> bool:
        text = self.text()
        if text:
            QGuiApplication.clipboard().setText(text)
        return bool(text)

    def paint(self, p: QPainter, origin: QPointF, zoom: float) -> None:
        sel = self.selected()
        if not sel:
            return
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(10, 108, 245, 70))
        for w in sel:
            p.drawRect(QRectF(origin.x() + w[0] * zoom, origin.y() + w[1] * zoom,
                              (w[2] - w[0]) * zoom, (w[3] - w[1]) * zoom))
        p.restore()
