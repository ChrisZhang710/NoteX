"""書櫃畫面：木書架、立著的書、拖放匯入、編輯模式、右鍵選單。

結構：
    ShelfWindow（QWidget）
      ├─ MetalBar：左「編輯」、中間書架名稱、右「排序」「＋ 匯入」
      └─ QScrollArea → ShelfView（自己用 QPainter 畫全部內容，書不是子元件）

ShelfView 只負責畫與滑鼠命中判斷；要改資料時發 signal，由 ShelfWindow 經 Library 處理後再 reload()。
這樣畫面元件不直接碰資料庫（見 docs/ARCHITECTURE.md 的規則）。

外觀規格見 docs/UI_SPEC.md「書櫃畫面」。
"""

from __future__ import annotations

import html
import math
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (QFileDialog, QFrame, QInputDialog, QLineEdit, QMenu, QMessageBox, QScrollArea,
                               QStackedWidget, QToolTip, QVBoxLayout, QWidget)

from ..core import bundle
from ..core.importer import BookImporter
from ..core.library import DEFAULT_SHELF, Book, DuplicateBookError, Library, LibraryError
from . import skin
from .chrome import MetalBar, MetalButton, show_toast
from .export import PdfExporter, build_job
from .shelf_list import ShelfList

# 版面（邏輯像素）
BOOK_H = 196          # 書高
SLOT_W = 176          # 每本書佔的寬度（含左右間距）
SIDE_MARGIN = 40
ROW_TOP_GAP = 46      # 書頂到上一層層板底的距離
PLANK_TOP = 12        # 層板上表面（俯視看到的那一條）
PLANK_FRONT = 18      # 層板前緣厚度
ROW_H = ROW_TOP_GAP + BOOK_H + PLANK_TOP + PLANK_FRONT
TOP_PAD = 8
BADGE_R = 13          # 編輯模式刪除徽章半徑
EMPTY_HINT = "把 PDF 或 EPUB 拖到這裡，或按右上角「＋ 匯入」"
SORT_LABELS = {"recent": "最近閱讀", "title": "書名", "added": "加入時間"}


@dataclass
class _Slot:
    book: Book
    rect: QRectF      # 書本封面在 ShelfView 中的位置（未抖動、未抬起）


class ShelfView(QWidget):
    openRequested = Signal(str)
    deleteRequested = Signal(str)
    contextRequested = Signal(str, QPointF)  # book_id, 全域座標

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Esc 離開編輯模式需要鍵盤焦點
        self.books: list[Book] = []
        self.slots: list[_Slot] = []
        self.editing = False
        self.empty_hint = EMPTY_HINT
        self._hover: str | None = None
        self._flash: dict[str, float] = {}       # book_id → 開始閃爍的時間（重複匯入時提示是哪本）
        self._covers: dict[tuple, QPixmap] = {}  # (id, rev, w, h, dpr) → 縮好的封面
        self._wood = None
        self._plank = None
        self._t0 = time.monotonic()
        self._anim = QTimer(self)
        self._anim.setInterval(33)
        self._anim.timeout.connect(self._tick)

    # ---- 資料 -----------------------------------------------------------
    def set_books(self, books: list[Book]) -> None:
        self.books = books
        alive = {(b.id, b.cover_rev) for b in books}
        self._covers = {k: v for k, v in self._covers.items() if (k[0], k[1]) in alive}
        self._layout()
        self._update_anim()

    def set_editing(self, on: bool) -> None:
        self.editing = on
        self._update_anim()
        self.update()

    def flash(self, book_id: str) -> None:
        self._flash[book_id] = time.monotonic()
        self._update_anim()
        slot = self._slot(book_id)
        if slot is not None:
            parent = self.parent()
            while parent is not None and not isinstance(parent, QScrollArea):
                parent = parent.parent()
            if parent is not None:
                parent.ensureVisible(int(slot.rect.center().x()), int(slot.rect.center().y()), 50, 150)

    def _update_anim(self) -> None:
        need = self.editing or bool(self._flash) or any(b.status == "importing" for b in self.books)
        if need and not self._anim.isActive():
            self._anim.start()
        elif not need:
            self._anim.stop()

    def _tick(self) -> None:
        now = time.monotonic()
        self._flash = {k: t for k, t in self._flash.items() if now - t < 1.6}
        self._update_anim()
        self.update()

    # ---- 版面 -----------------------------------------------------------
    def per_row(self) -> int:
        return max(1, int((self.width() - 2 * SIDE_MARGIN) // SLOT_W))

    def _rows_needed(self) -> int:
        """放得下所有書要幾層（決定可捲動的高度）。"""
        return math.ceil(len(self.books) / self.per_row()) if self.books else 1

    def _rows_painted(self) -> int:
        """實際要畫幾層：書不多時也把層板畫滿整個畫面（最下面一層可以被切掉一半）。"""
        return max(self._rows_needed(), math.ceil((self.height() - TOP_PAD) / ROW_H))

    def sizeHint(self) -> QSize:
        return QSize(SLOT_W * 4 + 2 * SIDE_MARGIN, TOP_PAD + self._rows_needed() * ROW_H)

    def _layout(self) -> None:
        n = self.per_row()
        left = (self.width() - n * SLOT_W) / 2
        self.slots = []
        for i, book in enumerate(self.books):
            row, col = divmod(i, n)
            aspect = self._aspect(book)
            w = BOOK_H * aspect
            x = left + col * SLOT_W + (SLOT_W - w) / 2
            y = TOP_PAD + row * ROW_H + ROW_TOP_GAP
            self.slots.append(_Slot(book, QRectF(x, y, w, BOOK_H)))
        self.setMinimumHeight(TOP_PAD + self._rows_needed() * ROW_H)
        self.update()

    def _aspect(self, book: Book) -> float:
        img = self._source_cover(book)
        if img is None or img.isNull() or img.height() == 0:
            return 0.72
        return max(0.6, min(0.85, img.width() / img.height()))

    def resizeEvent(self, ev) -> None:
        self._layout()
        super().resizeEvent(ev)

    # ---- 封面快取 ---------------------------------------------------------
    _source: dict[tuple, QImage] = {}

    def _source_cover(self, book: Book) -> QImage | None:
        if book.status != "ready" or not book.cover_path.exists():
            return None
        key = (book.id, book.cover_rev)
        img = ShelfView._source.get(key)
        if img is None:
            img = QImage(str(book.cover_path))
            ShelfView._source = {k: v for k, v in ShelfView._source.items() if k[0] != book.id}
            ShelfView._source[key] = img
        return img

    def _cover_pixmap(self, book: Book, rect: QRectF) -> QPixmap | None:
        dpr = self.devicePixelRatioF()
        key = (book.id, book.cover_rev, int(rect.width()), int(rect.height()), dpr)
        pm = self._covers.get(key)
        if pm is None:
            img = self._source_cover(book)
            if img is None or img.isNull():
                return None
            scaled = img.scaled(int(rect.width() * dpr), int(rect.height() * dpr),
                                Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            pm = QPixmap.fromImage(scaled)
            pm.setDevicePixelRatio(dpr)
            self._covers[key] = pm
        return pm

    # ---- 繪製 -----------------------------------------------------------
    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._wood is None:
            self._wood = skin.brush("wood")
            self._plank = skin.brush("plank")
        w = self.width()
        p.fillRect(self.rect(), self._wood)
        p.fillRect(self.rect(), QColor(20, 10, 0, 70))  # 背板比層板暗一點，有深度
        rows = self._rows_painted()
        for r in range(rows):
            top = TOP_PAD + r * ROW_H
            self._paint_row_back(p, top, w)
        for slot in self.slots:
            self._paint_book(p, slot)
        for r in range(rows):
            self._paint_plank(p, TOP_PAD + r * ROW_H + ROW_TOP_GAP + BOOK_H, w)
        if not self.books:
            self._paint_empty(p)

    def _paint_row_back(self, p: QPainter, top: float, w: float) -> None:
        # 上一層層板投在背板上的陰影
        g = QLinearGradient(0, top, 0, top + 40)
        g.setColorAt(0, QColor(0, 0, 0, 150))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, top, w, 40), g)
        # 左右側板的陰影
        for x0, x1 in ((0, 26), (w, w - 26)):
            sg = QLinearGradient(x0, 0, x1, 0)
            sg.setColorAt(0, QColor(0, 0, 0, 110))
            sg.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(min(x0, x1), top, 26, ROW_H), sg)

    def _paint_plank(self, p: QPainter, y: float, w: float) -> None:
        top_face = QRectF(0, y, w, PLANK_TOP)
        front = QRectF(0, y + PLANK_TOP, w, PLANK_FRONT)
        p.save()
        p.setBrushOrigin(0, y)
        p.fillRect(top_face, self._plank)
        p.fillRect(top_face, QColor(255, 235, 200, 40))  # 上表面受光較亮
        g = QLinearGradient(0, y, 0, y + PLANK_TOP)       # 越往後越暗（透視）
        g.setColorAt(0, QColor(0, 0, 0, 90))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(top_face, g)
        p.setBrushOrigin(37, y + PLANK_TOP)
        p.fillRect(front, self._plank)
        fg = QLinearGradient(0, front.top(), 0, front.bottom())
        fg.setColorAt(0, QColor(255, 255, 255, 70))
        fg.setColorAt(0.12, QColor(255, 255, 255, 0))
        fg.setColorAt(1, QColor(0, 0, 0, 80))
        p.fillRect(front, fg)
        p.setPen(QPen(QColor(255, 240, 210, 90), 1))
        p.drawLine(QPointF(0, front.top() + 0.5), QPointF(w, front.top() + 0.5))
        # 層板下方陰影
        sg = QLinearGradient(0, front.bottom(), 0, front.bottom() + 14)
        sg.setColorAt(0, QColor(0, 0, 0, 160))
        sg.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, front.bottom(), w, 14), sg)
        p.restore()

    def _book_transform(self, slot: _Slot, index: int) -> QTransform:
        t = QTransform()
        c = slot.rect.center()
        lift = 0.0
        if slot.book.id == self._hover and not self.editing:
            lift = -4.0
        t.translate(c.x(), slot.rect.bottom() + lift)
        if self.editing:
            phase = (time.monotonic() - self._t0) * 2 * math.pi * 3.2 + index * 1.7
            t.rotate(1.3 * math.sin(phase))
        t.translate(-c.x(), -slot.rect.bottom())
        return t

    def _paint_book(self, p: QPainter, slot: _Slot) -> None:
        book = slot.book
        r = slot.rect
        index = self.slots.index(slot)
        p.save()
        p.setTransform(self._book_transform(slot, index), combine=True)
        hovered = book.id == self._hover and not self.editing
        # 投影：往右後方，抬起時更大更淡
        for i, alpha in enumerate((60, 40, 24, 12)):
            grow = i * 2 + (3 if hovered else 0)
            p.fillRect(r.adjusted(4 - grow / 2, 2 - grow / 2, 4 + grow, 1 + grow / 3), QColor(0, 0, 0, alpha))
        pm = self._cover_pixmap(book, r)
        if pm is not None:
            p.drawPixmap(r.topLeft(), pm)
        else:
            self._paint_placeholder(p, r, book)
        # 書脊：左側亮線 + 壓痕，看起來是一本有厚度的書
        sg = QLinearGradient(r.left(), 0, r.left() + r.width() * 0.08, 0)
        sg.setColorAt(0, QColor(0, 0, 0, 90))
        sg.setColorAt(0.35, QColor(255, 255, 255, 70))
        sg.setColorAt(0.6, QColor(0, 0, 0, 40))
        sg.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(r.left(), r.top(), r.width() * 0.08, r.height()), sg)
        # 封面光澤
        gloss = QLinearGradient(r.topLeft(), r.bottomRight())
        gloss.setColorAt(0, QColor(255, 255, 255, 38))
        gloss.setColorAt(0.45, QColor(255, 255, 255, 0))
        p.fillRect(r, gloss)
        p.setPen(QPen(QColor(0, 0, 0, 90), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        # 閱讀進度：封面底部一條金色細線
        if book.status == "ready" and book.progress > 0:
            bar = QRectF(r.left(), r.bottom() - 4, r.width(), 4)
            p.fillRect(bar, QColor(0, 0, 0, 120))
            p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * book.progress, bar.height()), QColor("#E2B84C"))
        if book.is_new and book.status == "ready":
            self._paint_new_ribbon(p, r)
        # 重複匯入時閃兩下
        if book.id in self._flash:
            t = time.monotonic() - self._flash[book.id]
            a = int(140 * abs(math.sin(t * math.pi * 2.5)))
            p.setPen(QPen(QColor(255, 220, 120, a), 5))
            p.drawRect(r.adjusted(-3, -3, 3, 3))
        if self.editing:
            self._paint_badge(p, r)
        p.restore()

    def _paint_placeholder(self, p: QPainter, r: QRectF, book: Book) -> None:
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor("#FAF7F0"))
        g.setColorAt(1, QColor("#E8E2D4"))
        p.fillRect(r, g)
        p.setPen(QColor(90, 80, 70))
        p.setFont(skin.ui_font(10, bold=True))
        p.drawText(r.adjusted(10, 16, -10, -60), int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap),
                   book.title)
        if book.status == "importing":
            dots = "." * (1 + int(time.monotonic() * 3) % 3)
            text, color = f"匯入中{dots}", QColor(110, 100, 90)
        else:
            text, color = "無法開啟", QColor(170, 40, 40)
        p.setPen(color)
        p.setFont(skin.ui_font(9))
        p.drawText(r.adjusted(6, 0, -6, -18), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom),
                   text)

    def _paint_new_ribbon(self, p: QPainter, r: QRectF) -> None:
        """右上角斜放的「新」緞帶。"""
        p.save()
        p.setClipRect(r)
        size = 46
        p.translate(r.right() - size * 0.5, r.top() + size * 0.5)
        p.rotate(45)
        band = QRectF(-size, -9, size * 2, 18)
        g = QLinearGradient(band.topLeft(), band.bottomLeft())
        g.setColorAt(0, QColor("#4F8EE8"))
        g.setColorAt(1, QColor("#2A5FB8"))
        p.fillRect(band, g)
        p.setPen(QPen(QColor(255, 255, 255, 120), 1))
        p.drawLine(band.topLeft() + QPointF(0, 1.5), band.topRight() + QPointF(0, 1.5))
        skin.draw_embossed_text(p, band, "新", skin.ui_font(8.5, bold=True), shadow=QColor(0, 0, 0, 120), dy=-1)
        p.restore()

    def _badge_center(self, r: QRectF) -> QPointF:
        return QPointF(r.left() + 3, r.top() + 3)

    def _paint_badge(self, p: QPainter, r: QRectF) -> None:
        c = self._badge_center(r)
        p.setPen(QPen(QColor("white"), 2))
        g = QLinearGradient(c.x(), c.y() - BADGE_R, c.x(), c.y() + BADGE_R)
        g.setColorAt(0, QColor(80, 80, 80))
        g.setColorAt(1, QColor(10, 10, 10))
        p.setBrush(g)
        p.drawEllipse(c, BADGE_R, BADGE_R)
        pen = QPen(QColor("white"), 2.4)  # PySide6 的 QPen 不接受 cap= 關鍵字
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        d = BADGE_R * 0.38
        p.drawLine(c + QPointF(-d, -d), c + QPointF(d, d))
        p.drawLine(c + QPointF(-d, d), c + QPointF(d, -d))

    def _paint_empty(self, p: QPainter) -> None:
        """空書櫃：在第一層的背板上刻一行字。"""
        r = QRectF(SIDE_MARGIN, TOP_PAD + ROW_TOP_GAP, self.width() - 2 * SIDE_MARGIN, BOOK_H)
        skin.draw_embossed_text(p, r, self.empty_hint, skin.ui_font(14, bold=True),
                                color=QColor(40, 22, 8, 200), shadow=QColor(255, 225, 180, 70), dy=1)

    # ---- 滑鼠 -----------------------------------------------------------
    def _slot(self, book_id: str) -> _Slot | None:
        return next((s for s in self.slots if s.book.id == book_id), None)

    def cover_rect(self, book_id: str) -> QRectF | None:
        """書本封面在 ShelfView 中的位置（開書動畫的起點）；不在畫面上時回傳 None。"""
        slot = self._slot(book_id)
        if slot is None:
            return None
        visible = self.visibleRegion().boundingRect()
        return slot.rect if visible.intersects(slot.rect.toRect()) else None

    def book_at(self, pos: QPointF) -> Book | None:
        for slot in reversed(self.slots):
            if slot.rect.adjusted(-4, -6, 4, 2).contains(pos):
                return slot.book
        return None

    def _badge_hit(self, pos: QPointF) -> Book | None:
        if not self.editing:
            return None
        for slot in self.slots:
            c = self._badge_center(slot.rect)
            if (pos - c).manhattanLength() <= BADGE_R * 1.6:
                return slot.book
        return None

    def mouseMoveEvent(self, ev) -> None:
        book = self.book_at(ev.position())
        bid = book.id if book else None
        if bid != self._hover:
            self._hover = bid
            self.setCursor(Qt.CursorShape.PointingHandCursor if book else Qt.CursorShape.ArrowCursor)
            if book is not None:
                QToolTip.showText(ev.globalPosition().toPoint(), _tooltip(book), self)
            else:
                QToolTip.hideText()
            self.update()

    def leaveEvent(self, ev) -> None:
        self._hover = None
        self.update()

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        pos = ev.position()
        target = self._badge_hit(pos)
        if target is not None:
            self.deleteRequested.emit(target.id)
            return
        book = self.book_at(pos)
        if book is not None and not self.editing:
            self.openRequested.emit(book.id)

    def contextMenuEvent(self, ev) -> None:
        book = self.book_at(QPointF(ev.pos()))
        if book is not None:
            self.contextRequested.emit(book.id, QPointF(ev.globalPos()))

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape and self.editing:
            self.parent_window().set_editing(False)
        else:
            super().keyPressEvent(ev)

    def parent_window(self) -> "ShelfWindow":
        w = self.parent()
        while w is not None and not isinstance(w, ShelfWindow):
            w = w.parent()
        return w


def _tooltip(book: Book) -> str:
    lines = [f"<b>{html.escape(book.title)}</b>"]  # 書名可能含 < & 等字元
    if book.author:
        lines.append(html.escape(book.author))
    if book.status == "ready":
        extra = f"{book.page_count} 頁"
        if book.progress > 0:
            extra += f"・讀到 {round(book.progress * 100)}%"
        lines.append(extra)
    elif book.status == "error":
        lines.append(f"<span style='color:#b33'>無法開啟：{html.escape(book.error)}</span>")
    return "<br>".join(lines)


class ShelfWindow(QWidget):
    """書櫃畫面。openBook(book_id) 由主視窗接去開閱讀器。"""

    openBook = Signal(str)
    _bundled = Signal(str)  # 打包執行緒 → 主執行緒：要顯示的訊息

    def __init__(self, library: Library, importer: BookImporter, render_client, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.importer = importer
        self.render_client = render_client
        self.shelf = DEFAULT_SHELF
        self.order = "recent"
        self.setAcceptDrops(True)

        self.bar = MetalBar(self.shelf, self)
        self.btn_edit = MetalButton("編輯")
        self.btn_edit.clicked.connect(lambda: self.set_editing(not self.view.editing))
        self.bar.add_left(self.btn_edit)
        self.btn_shelf = MetalButton("書架 ▾")
        self.btn_shelf.clicked.connect(self._shelf_menu)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜尋書名或作者")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(180)
        self.search.setStyleSheet("QLineEdit { background: rgba(255,255,255,225); color: #26303F; border-radius: 13px;"
                                  " border: 1px solid #44587A; padding: 4px 12px; }"
                                  "QLineEdit:focus { background: white; border-color: #24508F; }")
        self.search.textChanged.connect(lambda _t: self.reload())
        self.bar.add_right(self.search)
        self.bar.add_right(self.btn_shelf)
        self.btn_import = MetalButton("＋ 匯入")
        self.btn_import.clicked.connect(self.choose_files)
        self.bar.add_right(self.btn_import)

        self.view = ShelfView()
        self.scroll = QScrollArea(self)
        self.scroll.setWidget(self.view)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:#3a2410;}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        self.list = ShelfList()
        self.pages = QStackedWidget()
        self.pages.addWidget(self.scroll)
        self.pages.addWidget(self.list)
        lay.addWidget(self.pages)
        self.list.openRequested.connect(self._open)
        self.list.contextRequested.connect(self._context_menu)
        self._bundled.connect(lambda msg: show_toast(self.window(), msg, 5000))
        self.set_list_view(bool(library.setting("shelf_list", False)))

        self.view.openRequested.connect(self._open)
        self.view.deleteRequested.connect(self.confirm_delete)
        self.view.contextRequested.connect(self._context_menu)
        importer.started.connect(lambda _id: self.reload())
        importer.finished.connect(self._import_finished)
        importer.failed.connect(lambda _p, msg: show_toast(self, msg, 4000))
        importer.duplicate.connect(self._duplicate)
        self.exporter = PdfExporter(self)
        self.exporter.finished.connect(lambda dest: show_toast(self.window(), f"已匯出到 {dest}", 5000))
        self.exporter.failed.connect(lambda msg: show_toast(self.window(), f"匯出失敗：{msg}", 5000))
        self.reload()

    def set_list_view(self, on: bool) -> None:
        """木書架 ↔ 清單。清單沒有編輯模式（用右鍵移除）。"""
        if on and self.view.editing:
            self.set_editing(False)
        self.pages.setCurrentWidget(self.list if on else self.scroll)
        self.btn_edit.setVisible(not on)

    def _toggle_list(self, on: bool) -> None:
        self.library.set_setting("shelf_list", bool(on))
        self.set_list_view(bool(on))

    # ---- 資料 -----------------------------------------------------------
    def reload(self) -> None:
        """有搜尋字時找全部書架，否則只列目前書架。"""
        query = self.search.text().strip().lower()
        books = self.library.books(shelf=None if query else self.shelf, order=self.order)
        if query:
            books = [b for b in books if query in b.title.lower() or query in b.author.lower()]
        self.view.empty_hint = f"找不到「{self.search.text().strip()}」" if query else EMPTY_HINT
        self.view.set_books(books)
        self.list.empty_hint = self.view.empty_hint
        self.list.set_books(books)
        self.bar.set_title("搜尋全部書架" if query else self.shelf)

    def _duplicate(self, _path: str, book_id: str) -> None:
        """重複匯入：切到那本書所在的書架再閃，不然看不到是哪一本。"""
        self.search.clear()
        self._switch_shelf(self.library.get(book_id).shelf)
        self.view.flash(book_id)

    def _import_finished(self, book_id: str) -> None:
        self.reload()
        book = self.library.get(book_id)
        show_toast(self, f"已加入「{book.title}」（{book.page_count} 頁）")

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.view._layout()

    # ---- 匯入 -----------------------------------------------------------
    def choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "匯入電子書", str(Path.home() / "Downloads"),
                                                "電子書 (*.pdf *.epub *.notex);;PDF (*.pdf);;EPUB (*.epub);;NoteX 打包檔 (*.notex)")
        if paths:
            self.import_paths(paths)

    def import_paths(self, paths) -> None:
        n = self.importer.import_files(paths, shelf=self.shelf)
        skipped = len(paths) - n
        if n:
            show_toast(self, f"正在匯入 {n} 本書…" + (f"（略過 {skipped} 個不支援的檔案）" if skipped else ""))
        elif skipped:
            show_toast(self, "只支援 PDF、EPUB 與 NoteX 打包檔")

    def dragEnterEvent(self, ev) -> None:
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev) -> None:
        paths = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        files = []
        for p in paths:
            if os.path.isdir(p):  # 拖整個資料夾進來：收裡面的 PDF／EPUB（不含子資料夾）
                files += [str(x) for x in Path(p).iterdir() if x.suffix.lower() in (".pdf", ".epub", ".notex")]
            else:
                files.append(p)
        if files:
            self.import_paths(files)
            ev.acceptProposedAction()

    # ---- 編輯 -----------------------------------------------------------
    def set_editing(self, on: bool) -> None:
        self.view.set_editing(on)
        self.btn_edit.setText("完成" if on else "編輯")
        self.btn_edit.set_kind("done" if on else "normal")
        self.btn_edit.updateGeometry()
        if on:
            self.view.setFocus()

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape and self.view.editing:
            self.set_editing(False)
        else:
            super().keyPressEvent(ev)

    def confirm_delete(self, book_id: str) -> None:
        book = self.library.get(book_id)
        if book.status == "importing":
            show_toast(self, "這本書還在匯入中，完成後才能移除")
            return
        box = QMessageBox(QMessageBox.Icon.Question, "刪除書本",
                          f"要從書櫃移除「{book.title}」嗎？\n\n"
                          f"之後可以從「書架」選單的「還原移除的書」整本救回，劃記與計算紙也會一起回來。",
                          QMessageBox.StandardButton.Cancel, self)
        delete_btn = box.addButton("移除", QMessageBox.ButtonRole.DestructiveRole)
        box.exec()
        if box.clickedButton() is delete_btn:
            self.library.delete(book_id)
            self.reload()
            show_toast(self, f"已移除「{book.title}」")

    def _open(self, book_id: str) -> None:
        book = self.library.get(book_id)
        if book.status == "ready":
            self.openBook.emit(book_id)
        elif book.status == "importing":
            show_toast(self, "這本書還在匯入中")
        else:
            show_toast(self, f"無法開啟：{book.error}", 4000)

    # ---- 選單 -----------------------------------------------------------
    def _context_menu(self, book_id: str, global_pos: QPointF) -> None:
        book = self.library.get(book_id)
        menu = QMenu(self)
        ready = book.status == "ready"
        act = menu.addAction("打開")
        act.setEnabled(ready)
        act.triggered.connect(lambda: self._open(book_id))
        menu.addSeparator()
        act = menu.addAction("更換封面…")
        act.setEnabled(ready)
        act.triggered.connect(lambda: self.edit_cover(book_id))
        menu.addAction("重新命名…").triggered.connect(lambda: self._rename(book_id))
        move = menu.addMenu("移到書架")
        for name in self.library.shelves():
            a = move.addAction(name)
            a.setEnabled(name != book.shelf)
            a.triggered.connect(lambda _=False, n=name: self._move(book_id, n))
        move.addSeparator()
        move.addAction("新書架…").triggered.connect(lambda: self._move_new(book_id))
        act = menu.addAction("設定印刷頁碼…")
        act.setEnabled(ready)
        act.triggered.connect(lambda: self._page_offset(book_id))
        act = menu.addAction("匯出含劃記的 PDF…")
        act.setEnabled(ready)
        act.triggered.connect(lambda: self.export_pdf(book_id))
        act = menu.addAction("打包成一個檔（含筆記）…")
        act.setEnabled(ready)
        act.triggered.connect(lambda: self.export_bundle(book_id))
        menu.addAction("在檔案總管中顯示").triggered.connect(lambda: _reveal(book.file_path))
        menu.addSeparator()
        menu.addAction("移除…").triggered.connect(lambda: self.confirm_delete(book_id))
        menu.exec(global_pos.toPoint())

    def edit_cover(self, book_id: str) -> None:
        from .cover_editor import CoverEditor

        dlg = CoverEditor(self.library, self.library.get(book_id), self.render_client, self)
        if dlg.exec():
            self.reload()

    def _ask_save(self, book: Book, caption: str, suffix: str, kind: str) -> Path | None:
        """問存檔位置；取消或選在書庫裡（會蓋掉原檔）回傳 None。"""
        name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", book.title).strip(" .") or "未命名"
        dest, _ = QFileDialog.getSaveFileName(self.window(), caption, str(Path.home() / "Documents" / f"{name}{suffix}"), kind)
        if not dest:
            return None
        if self.library.root.resolve() in Path(dest).resolve().parents:
            show_toast(self.window(), "不能存在書庫的資料夾裡，請換個位置", 3500)
            return None
        return Path(dest)

    def export_bundle(self, book_id: str) -> None:
        """打包成 .notex（原檔＋劃記＋計算紙＋錯題本）；拖回書櫃就能匯入。大檔要幾秒，在背景做。"""
        book = self.library.get(book_id)
        dest = self._ask_save(book, "打包成一個檔", bundle.SUFFIX, "NoteX 打包檔 (*.notex)")
        if dest is None:
            return

        def work() -> None:
            try:
                bundle.export_bundle(self.library, book_id, dest)
                msg = f"已打包到 {dest}"
            except Exception as exc:  # noqa: BLE001 - 執行緒裡的例外要讓使用者看到
                msg = f"打包失敗：{exc}"
            try:
                self._bundled.emit(msg)
            except RuntimeError:
                pass  # 視窗已經關掉

        show_toast(self.window(), f"正在打包「{book.title}」…", 2500)
        self._bundle_thread = threading.Thread(target=work, name="notex-bundle")  # 不是 daemon：關程式時等它寫完
        self._bundle_thread.start()

    def export_pdf(self, book_id: str) -> None:
        """選位置後在背景匯出（閱讀器的右鍵選單也會叫這個，所以提示與對話框掛在主視窗上）。"""
        win = self.window()
        if self.exporter.is_busy():
            show_toast(win, "上一次匯出還在進行")
            return
        book = self.library.get(book_id)
        dest = self._ask_save(book, "匯出含劃記的 PDF", "（劃記）.pdf", "PDF (*.pdf)")
        if dest is None:
            return
        try:
            info = self.render_client.open(book.file_path).result(timeout=120)
            self.render_client.close_doc(info["doc"])
            self.exporter.start(build_job(self.library, book, info, dest))
        except Exception as exc:  # noqa: BLE001 - 檔案損毀、磁碟拔掉等，都要讓使用者看到
            show_toast(win, f"匯出失敗：{str(exc).splitlines()[0] if str(exc) else type(exc).__name__}", 5000)
            return
        show_toast(win, f"正在匯出「{book.title}」…", 2500)

    def _rename(self, book_id: str) -> None:
        book = self.library.get(book_id)
        title, ok = QInputDialog.getText(self, "重新命名", "書名：", text=book.title)
        if ok and title.strip():
            self.library.rename(book_id, title)
            self.reload()

    def _move(self, book_id: str, shelf: str) -> None:
        self.library.move_to_shelf(book_id, shelf)
        self.reload()
        show_toast(self, f"已移到「{shelf}」")

    def _move_new(self, book_id: str) -> None:
        name, ok = QInputDialog.getText(self, "新書架", "書架名稱（例如：大二上）：")
        if ok and name.strip():
            self._move(book_id, name.strip())

    def _page_offset(self, book_id: str) -> None:
        book = self.library.get(book_id)
        value, ok = QInputDialog.getInt(
            self, "設定印刷頁碼",
            "如果 PDF 本身沒有頁碼資訊，課本第 1 頁是檔案的第幾頁？\n"
            "（例如前面有 12 頁封面與目錄，就填 13；PDF 有內建頁碼時會優先用內建的）",
            book.page_offset + 1, 1, max(1, book.page_count))
        if ok:
            self.library.set_page_offset(book_id, value - 1)
            show_toast(self, f"已設定：檔案第 {value} 頁是課本第 1 頁")

    def _shelf_menu(self) -> None:
        menu = QMenu(self)
        for name in self.library.shelves():
            a = menu.addAction(name)
            a.setCheckable(True)
            a.setChecked(name == self.shelf)
            a.triggered.connect(lambda _=False, n=name: self._switch_shelf(n))
        menu.addSeparator()
        sort = menu.addMenu("排序")
        for key, label in SORT_LABELS.items():
            a = sort.addAction(label)
            a.setCheckable(True)
            a.setChecked(key == self.order)
            a.triggered.connect(lambda _=False, k=key: self._set_order(k))
        a = menu.addAction("清單檢視")
        a.setCheckable(True)
        a.setChecked(self.pages.currentWidget() is self.list)
        a.triggered.connect(self._toggle_list)
        trash = menu.addMenu("還原移除的書")
        items = self.library.trashed()[:20]
        trash.setEnabled(bool(items))
        for folder, title in items:
            trash.addAction(title).triggered.connect(lambda _=False, f=folder: self._restore(f))
        menu.exec(self.btn_shelf.mapToGlobal(self.btn_shelf.rect().bottomLeft()))

    def _restore(self, folder: Path) -> None:
        try:
            book = self.library.restore(folder)
        except DuplicateBookError as exc:
            show_toast(self, f"{exc}，不用還原", 3000)
            return
        except (LibraryError, OSError, ValueError, KeyError) as exc:
            show_toast(self, f"還原失敗：{exc}", 4000)
            return
        self._switch_shelf(book.shelf)
        show_toast(self, f"已還原「{book.title}」")

    def _switch_shelf(self, name: str) -> None:
        self.shelf = name
        self.reload()

    def _set_order(self, key: str) -> None:
        self.order = key
        self.reload()


def _reveal(path: Path) -> None:
    """在檔案總管中選取該檔案。"""
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:  # pragma: no cover
        subprocess.Popen(["xdg-open", str(path.parent)])
