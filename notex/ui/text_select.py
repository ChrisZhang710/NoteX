"""選取 PDF 裡的文字（選字工具）並翻譯。

- 字的位置一頁一頁向渲染行程要（client.words，閱讀順序，座標是看到的頁面 point），跟 links.py 同一套做法。
- 拖曳：從按下處最近的字選到放開處最近的字（照閱讀順序，跟一般 PDF 閱讀器一樣）。中文一個字一個字選、
  英文一個單字一個單字選（渲染行程的 text_units 已經切好）。雙擊：英文選那個單字，中文選到標點為止的那一串。
- 放開滑鼠就翻譯（TranslatePopup）；Ctrl＋C 複製選到的文字。換頁、換工具時清掉選取。
- 框選（圖片、圖表、掃描版的字選不到）：從字以外的地方（空白處、圖片上）開始拖就變成拉一個框，
  放開後閱讀器把那塊渲染成圖、用 Windows 的文字辨識認出字再翻譯（notex/ocr.py）。
  鉛筆盒選項「框選」＝一律拉框；沒有文字層的頁（掃描版）也一律拉框。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen

from ..i18n import tr
from .chrome import show_toast

if TYPE_CHECKING:
    from .reader import ReaderWindow

_CJK_END = re.compile(r"[\u3000-\u9fff\uff00-\uffef]$")
_CJK_START = re.compile(r"^[\u3000-\u9fff\uff00-\uffef]")
_CJK_CHAR = re.compile(r"[\u2e80-\u2fff\u3040-\u9fff\uac00-\ud7af\uf900-\ufaff]")  # 字（不含 \u3000–\u303f、全形標點）


def join_words(words: list) -> str:
    """選到的字接成文字：同一個詞裡直接接、同一行不同詞用空白（中文字之間不加），換行處用換行。"""
    out, prev = [], None
    for w in words:
        if prev is not None:
            same_line = (w[5], w[6]) == (prev[5], prev[6])
            if not same_line:
                out.append("\n")
            elif w[7] != prev[7] and not (_CJK_END.search(prev[4]) and _CJK_START.search(w[4])):
                out.append(" ")
        out.append(w[4])
        prev = w
    return "".join(out)


def word_span(words: list, i: int) -> tuple[int, int]:
    """雙擊選的範圍：英文是那個單字；中文是前後連著的字，碰到標點、空白、英文就停。"""
    if not _CJK_CHAR.fullmatch(words[i][4]):
        return i, i
    key = tuple(words[i][5:8])
    a = b = i
    while a > 0 and tuple(words[a - 1][5:8]) == key and _CJK_CHAR.fullmatch(words[a - 1][4]):
        a -= 1
    while b + 1 < len(words) and tuple(words[b + 1][5:8]) == key and _CJK_CHAR.fullmatch(words[b + 1][4]):
        b += 1
    return a, b


def near_text(words: list, x: float, y: float) -> bool:
    """(x, y) 是不是在字上或緊貼著字（同一行、左右三個字高以內）：是的話拖曳＝選字，不是＝拉框。"""
    for w in words:
        x0, y0, x1, y1 = w[:4]
        h = max(y1 - y0, 1.0)
        dx = max(x0 - x, 0.0, x - x1)
        dy = max(y0 - y, 0.0, y - y1)
        if dy <= 0.3 * h and dx <= 3 * h:
            return True
    return False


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
        self.area: QRectF | None = None             # 框選的範圍（頁面 point）；None＝不是框選
        self._area_start: tuple[float, float] | None = None
        self.area_text = ""                         # 框裡認出來的字（認好之後才有）
        self._words_ready.connect(self._got, Qt.ConnectionType.QueuedConnection)

    def reset(self) -> None:
        self._run += 1
        self._words = {}
        self.clear()

    def clear(self) -> None:
        if self.span is not None or self.anchor is not None or self.area is not None:
            self.span = self.anchor = None
            self.area, self._area_start, self.area_text = None, None, ""
            self.selectionChanged.emit()

    @property
    def force_area(self) -> bool:
        """鉛筆盒選項「框選」：一律拉框辨識（就算從字上開始拖）。"""
        return self.reader.pencil.options.get("select") == "area"

    @property
    def active(self) -> bool:
        """按下滑鼠還沒放開（選字或拉框中）。"""
        return self.anchor is not None or self._area_start is not None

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
    def cursor_at(self, pos: QPointF, origin: QPointF, zoom: float) -> Qt.CursorShape:
        words = self.words()
        if words is None:
            return Qt.CursorShape.IBeamCursor
        if self.force_area or not words or not near_text(words, *self._point(pos, origin, zoom)):
            return Qt.CursorShape.CrossCursor
        return Qt.CursorShape.IBeamCursor

    def _point(self, pos: QPointF, origin: QPointF, zoom: float) -> tuple[float, float]:
        return (pos.x() - origin.x()) / zoom, (pos.y() - origin.y()) / zoom

    def press(self, pos: QPointF, origin: QPointF, zoom: float) -> None:
        words = self.words()
        if words is None:
            self.page_changed()
            return
        self.clear()
        x, y = self._point(pos, origin, zoom)
        self._press_pos, self.dragged = QPointF(pos), False
        self.page_key = self.reader.page_key()
        if self.force_area or not words or not near_text(words, x, y):
            self._area_start = (x, y)
            self.area = QRectF(x, y, 0, 0)
            return
        i = nearest(words, x, y)
        self.anchor = i
        self.span = (i, i)
        self.page_key = self.reader.page_key()
        self.selectionChanged.emit()

    def move(self, pos: QPointF, origin: QPointF, zoom: float) -> None:
        if (pos - self._press_pos).manhattanLength() > 4 and self.active:
            self.dragged = True
        if self._area_start is not None:
            x, y = self._point(pos, origin, zoom)
            w, h = self.reader.page_size_pt()
            x, y = min(max(x, 0.0), w), min(max(y, 0.0), h)
            x0, y0 = self._area_start
            self.area = QRectF(QPointF(min(x0, x), min(y0, y)), QPointF(max(x0, x), max(y0, y)))
            self.selectionChanged.emit()
            return
        words = self.words()
        if self.anchor is None or not words:
            return
        i = nearest(words, *self._point(pos, origin, zoom))
        span = (min(self.anchor, i), max(self.anchor, i))
        if span != self.span:
            self.span = span
            self.selectionChanged.emit()

    def release(self) -> str:
        """放開滑鼠：回傳 "text"（選到字）、"area"（拉了一個框，要辨識）或 ""（什麼都沒選）。
        只點一下沒拖：清掉選取（雙擊才選一個字）。"""
        was_area = self._area_start is not None
        self.anchor, self._area_start = None, None
        if not self.dragged:
            self.clear()
            if was_area and not self.force_area and self.words() == []:
                show_toast(self.reader, tr("這一頁沒有文字層（可能是掃描版）：拖一個框，會先認出框裡的字再翻譯"), 3000)
            return ""
        if was_area:
            if self.area is None or self.area.width() < 4 or self.area.height() < 4:
                self.clear()
                return ""
            return "area"
        return "text" if self.text() else ""

    def select_word(self, pos: QPointF, origin: QPointF, zoom: float) -> str:
        """雙擊：英文選一個單字，中文選到標點為止的那一串。"""
        words = self.words()
        if not words:
            return ""
        x, y = self._point(pos, origin, zoom)
        i = nearest(words, x, y)
        x0, y0, x1, y1 = words[i][:4]
        if not (x0 - 4 <= x <= x1 + 4 and y0 - 4 <= y <= y1 + 4):
            return ""
        self.span, self.anchor, self.page_key = word_span(words, i), None, self.reader.page_key()
        self.area, self._area_start, self.area_text = None, None, ""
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
        if self.area is not None:
            return self.area_text if self.page_key == self.reader.page_key() else ""
        return join_words(self.selected())

    def set_area_text(self, text: str) -> None:
        if self.area is not None:
            self.area_text = text

    def rect(self) -> QRectF | None:
        """選取範圍的外框（頁面 point）。"""
        if self.area is not None:
            return QRectF(self.area) if self.page_key == self.reader.page_key() else None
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
        if self.area is not None and self.page_key == self.reader.page_key():
            a = self.area
            p.save()
            pen = QPen(QColor(10, 108, 245), 1.5, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(QColor(10, 108, 245, 30))
            p.drawRect(QRectF(origin.x() + a.x() * zoom, origin.y() + a.y() * zoom, a.width() * zoom, a.height() * zoom))
            p.restore()
            return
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
