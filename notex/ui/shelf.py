"""書櫃畫面：封面格狀排列（現代風；擬物化時代是木書架）、拖放匯入、編輯模式、右鍵選單。

結構：
    ShelfWindow（QWidget）
      ├─ MetalBar：左「編輯」＋顏色篩選圓點、中間書櫃名稱（點了下拉切換／新增書櫃）、
      │            右 搜尋、「檢視」（排序、升降冪、顏色篩選、清單）、「＋ 匯入」、設定
      └─ QScrollArea → ShelfView（自己用 QPainter 畫全部內容，書不是子元件）

書櫃（shelf）：self.shelf 是名稱，None = 全部書櫃。顏色標籤見 shelf_tags.py。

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
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (QFileDialog, QFrame, QInputDialog, QLineEdit, QMenu, QMessageBox, QScrollArea,
                               QStackedWidget, QToolTip, QVBoxLayout, QWidget)

from ..core import bundle
from ..core.importer import BookImporter
from ..core.library import (COLORS, DEFAULT_SHELF, ORDERS, Book, DuplicateBookError, Library, LibraryError,
                            display_shelf)
from ..i18n import tr
from . import shelf_tags, style
from .chrome import MetalBar, MetalButton, show_toast
from .export import PdfExporter, build_job
from .settings import open_settings
from .shelf_list import ShelfList

# 版面（邏輯像素）
BOOK_H = 196          # 封面高
SLOT_W = 176          # 每本書佔的寬度（含左右間距）
SIDE_MARGIN = 40
ROW_TOP_GAP = 30      # 封面上方的留白
CAPTION_H = 54        # 封面下方：書名、作者
ROW_H = ROW_TOP_GAP + BOOK_H + CAPTION_H
TOP_PAD = 8
COVER_RADIUS = 6
BADGE_R = 13          # 編輯模式刪除徽章半徑
SORT_LABELS = {"recent": tr("最後開啟"), "title": tr("書名"), "added": tr("加入時間")}  # 鍵存在書庫設定裡，不翻
TITLE_MAX_W = 280     # 中間書櫃名稱按鈕最寬多少，太長截斷


def direction_labels(order: str) -> tuple[str, str]:
    """（降冪, 升冪）的選單文字：日期說新舊，書名說 A–Z。"""
    if order == "title":
        return tr("降冪（Z → A）"), tr("升冪（A → Z）")
    return tr("降冪（新 → 舊）"), tr("升冪（舊 → 新）")


def empty_hint() -> str:
    return tr("把 PDF 或 EPUB 拖到這裡，或按右上角「＋ 匯入」")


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
        self.empty_hint = empty_hint()
        self._hover: str | None = None
        self._flash: dict[str, float] = {}       # book_id → 開始閃爍的時間（重複匯入時提示是哪本）
        self._covers: dict[tuple, QPixmap] = {}  # (id, rev, w, h, dpr) → 縮好的封面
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
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.fillRect(self.rect(), style.c("bg"))
        for slot in self.slots:
            self._paint_book(p, slot)
        if not self.books:
            self._paint_empty(p)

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
        cover = QPainterPath()
        cover.addRoundedRect(r, COVER_RADIUS, COVER_RADIUS)
        # 柔和投影：很多層很淡的圓角矩形，往下偏；滑過時浮起來、影子變大
        p.setPen(Qt.PenStyle.NoPen)
        spread, drop = (14, 7) if hovered else (9, 4)
        base = 10 if style.is_dark() else 6
        for i in range(spread, 0, -1):
            p.setBrush(QColor(0, 0, 0, base))
            p.drawRoundedRect(r.adjusted(-i * 0.7, -i * 0.3 + drop, i * 0.7, i * 0.8 + drop),
                              COVER_RADIUS + i, COVER_RADIUS + i)
        p.save()
        p.setClipPath(cover)
        pm = self._cover_pixmap(book, r)
        if pm is not None:
            p.drawPixmap(r.topLeft(), pm)
        else:
            self._paint_placeholder(p, r, book)
        # 書背那一側一點點暗，像一本書而不是一張卡片
        sg = QLinearGradient(r.left(), 0, r.left() + 10, 0)
        sg.setColorAt(0, QColor(0, 0, 0, 55))
        sg.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(r.left(), r.top(), 10, r.height()), sg)
        if book.color in shelf_tags.HEX:  # 顏色標籤：書背貼一條色帶
            p.fillRect(QRectF(r.left(), r.top(), 6, r.height()), shelf_tags.color(book.color))
        if book.is_new and book.status == "ready":
            self._paint_new_ribbon(p, r)
        p.restore()
        p.setPen(QPen(style.c("line"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(cover)
        # 書名、作者／閱讀進度
        cap = QRectF(r.left() - 12, r.bottom() + 8, r.width() + 24, 18)
        p.setFont(style.font(9.5, "medium"))
        p.setPen(style.c("text"))
        dot = 12 if book.color in shelf_tags.HEX else 0  # 書名前的顏色圓點（含間距）
        title = p.fontMetrics().elidedText(book.title, Qt.TextElideMode.ElideRight, int(cap.width()) - dot)
        if dot:
            w = p.fontMetrics().horizontalAdvance(title) + dot
            x0 = cap.center().x() - w / 2
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(shelf_tags.color(book.color))
            p.drawEllipse(QPointF(x0 + 4, cap.top() + p.fontMetrics().ascent() / 2 + 2), 4, 4)
            p.restore()
            p.drawText(QRectF(x0 + dot, cap.top(), w, cap.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, title)
        else:
            p.drawText(cap, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, title)
        sub = QRectF(cap.left(), cap.bottom() + 1, cap.width(), 16)
        if book.status == "ready" and book.progress > 0:
            bar = QRectF(r.left() + 8, sub.top() + 7, r.width() - 56, 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(style.c("line2"))
            p.drawRoundedRect(bar, 2, 2)
            p.setBrush(style.c("accent"))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), max(4.0, bar.width() * book.progress), 4), 2, 2)
            p.setFont(style.font(8.5))
            p.setPen(style.c("text2"))
            p.drawText(QRectF(bar.right() + 6, sub.top(), 44, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       f"{round(book.progress * 100)}%")
        elif book.author:
            p.setFont(style.font(8.5))
            p.setPen(style.c("text2"))
            author = p.fontMetrics().elidedText(book.author, Qt.TextElideMode.ElideRight, int(sub.width()))
            p.drawText(sub, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, author)
        # 重複匯入時閃兩下
        if book.id in self._flash:
            t = time.monotonic() - self._flash[book.id]
            col = style.c("accent")
            col.setAlpha(int(200 * abs(math.sin(t * math.pi * 2.5))))
            p.setPen(QPen(col, 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-4, -4, 4, 4), COVER_RADIUS + 3, COVER_RADIUS + 3)
        if self.editing:
            self._paint_badge(p, r)
        p.restore()

    def _paint_placeholder(self, p: QPainter, r: QRectF, book: Book) -> None:
        p.fillRect(r, style.c("surface"))
        p.setPen(style.c("text"))
        p.setFont(style.font(10, "bold"))
        p.drawText(r.adjusted(12, 18, -12, -60), int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap),
                   book.title)
        if book.status == "importing":
            dots = "." * (1 + int(time.monotonic() * 3) % 3)
            text, color = tr("匯入中") + dots, style.c("text2")
        else:
            text, color = tr("無法開啟"), style.c("danger")
        p.setPen(color)
        p.setFont(style.font(9, "medium"))
        p.drawText(r.adjusted(6, 0, -6, -18), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom),
                   text)

    def _paint_new_ribbon(self, p: QPainter, r: QRectF) -> None:
        """右上角的「新」小膠囊。"""
        pill = QRectF(r.right() - 34, r.top() + 7, 27, 18)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(style.c("accent"))
        p.drawRoundedRect(pill, 9, 9)
        p.setPen(style.c("on_accent"))
        p.setFont(style.font(8, "bold"))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, tr("新"))

    def _badge_center(self, r: QRectF) -> QPointF:
        return QPointF(r.left() + 3, r.top() + 3)

    def _paint_badge(self, p: QPainter, r: QRectF) -> None:
        c = self._badge_center(r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 50))
        p.drawEllipse(c + QPointF(0, 1.5), BADGE_R, BADGE_R)
        p.setBrush(style.c("surface"))
        p.setPen(QPen(style.c("line2"), 1))
        p.drawEllipse(c, BADGE_R, BADGE_R)
        pen = QPen(style.c("text"), 2.0)  # PySide6 的 QPen 不接受 cap= 關鍵字
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        d = BADGE_R * 0.34
        p.drawLine(c + QPointF(-d, -d), c + QPointF(d, d))
        p.drawLine(c + QPointF(-d, d), c + QPointF(d, -d))

    def _paint_empty(self, p: QPainter) -> None:
        """空書櫃：中間一行說明。"""
        r = QRectF(SIDE_MARGIN, TOP_PAD + ROW_TOP_GAP, self.width() - 2 * SIDE_MARGIN, BOOK_H)
        p.setFont(style.font(13, "medium"))
        p.setPen(style.c("text2"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.empty_hint)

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
        extra = tr("{n} 頁", n=book.page_count)
        if book.progress > 0:
            extra += tr("・讀到 {pct}%", pct=round(book.progress * 100))
        lines.append(extra)
    elif book.status == "error":
        lines.append("<span style='color:#b33'>" + tr("無法開啟：{error}", error=html.escape(book.error)) + "</span>")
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
        shelf = library.setting("shelf_current", DEFAULT_SHELF)
        self.shelf: str | None = shelf if shelf is None or shelf in library.shelves() else DEFAULT_SHELF
        order = library.setting("shelf_order", "recent")
        self.order = order if order in ORDERS else "recent"
        desc = library.setting("shelf_desc")
        self.descending = desc if isinstance(desc, bool) else self.order != "title"
        self.colors: set[str] = set()   # 顏色篩選（不記住：重開程式看到的是全部的書）
        self.setAcceptDrops(True)

        self.bar = MetalBar(display_shelf(self.shelf or DEFAULT_SHELF), self)
        self.btn_edit = MetalButton(tr("編輯"))
        self.btn_edit.clicked.connect(lambda: self.set_editing(not self.view.editing))
        self.bar.add_left(self.btn_edit)
        self.color_filter = shelf_tags.ColorFilter()
        self.color_filter.changed.connect(self._colors_changed)
        self.bar.add_left(self.color_filter)
        self.btn_title = MetalButton("")
        self.btn_title.setFont(style.font(11, "bold"))
        self.btn_title.setToolTip(tr("切換書櫃、新增書櫃"))
        self.btn_title.clicked.connect(self._shelves_menu)
        self.bar.center.addWidget(self.btn_title)
        self.btn_shelf = MetalButton(tr("檢視") + " ▾")
        self.btn_shelf.setToolTip(tr("排序、顏色篩選、清單檢視"))
        self.btn_shelf.clicked.connect(self._shelf_menu)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜尋書名或作者"))
        self.search.setToolTip(tr("搜尋全部書櫃（Ctrl+F）"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(180)
        style.sheet(self.search, "QLineEdit { background: @hover; color: @text; border-radius: 9px;"
                                 " border: 1px solid transparent; padding: 5px 12px; }"
                                 "QLineEdit:focus { background: @field; border-color: @accent; }")
        self.search.textChanged.connect(lambda _t: self.reload())
        self.bar.add_right(self.search)
        self.bar.add_right(self.btn_shelf)
        self.btn_import = MetalButton(tr("＋ 匯入"), kind="primary")
        self.btn_import.clicked.connect(self.choose_files)
        self.bar.add_right(self.btn_import)
        self.btn_settings = MetalButton("⚙ " + tr("設定"))
        self.btn_settings.setToolTip(tr("外觀、語言、字型、Python 套件"))
        self.btn_settings.clicked.connect(lambda: open_settings(self))
        self.bar.add_right(self.btn_settings)

        self.view = ShelfView()
        self.scroll = QScrollArea(self)
        self.scroll.setWidget(self.view)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        style.sheet(self.scroll, "QScrollArea{background:@bg;}")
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
        self.exporter.finished.connect(lambda dest: show_toast(self.window(), tr("已匯出到 {dest}", dest=dest), 5000))
        self.exporter.failed.connect(lambda msg: show_toast(self.window(), tr("匯出失敗：{msg}", msg=msg), 5000))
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
        """有搜尋字時找全部書櫃，否則只列目前書櫃（None = 全部）；顏色篩選兩種都套用。"""
        query = self.search.text().strip().casefold()
        if self.shelf is not None and self.shelf not in self.library.shelves():
            self.shelf = DEFAULT_SHELF  # 書櫃被刪掉了
        books = self.library.books(shelf=None if query else self.shelf, order=self.order,
                                   descending=self.descending, colors=sorted(self.colors))
        if query:
            books = [b for b in books if query in b.title.casefold() or query in b.author.casefold()]
        if query:
            hint = tr("找不到「{query}」", query=self.search.text().strip())
        elif self.colors:
            hint = tr("這裡沒有{colors}標籤的書", colors=shelf_tags.names(self.colors))
        elif self.shelf not in (None, DEFAULT_SHELF):
            hint = tr("「{shelf}」還是空的：把 PDF 拖到這裡，或在書上按右鍵「移到書櫃」", shelf=self.shelf)
        else:
            hint = empty_hint()
        self.view.empty_hint = hint
        self.view.set_books(books)
        self.list.empty_hint = hint
        self.list.set_books(books, self.order, self.descending)
        if query:
            title = tr("搜尋全部書櫃")
        elif self.shelf is None:
            title = tr("全部書櫃")
        else:
            title = display_shelf(self.shelf)
        self.bar.set_title(title)
        self.btn_title.setText(self.btn_title.fontMetrics().elidedText(
            title, Qt.TextElideMode.ElideRight, TITLE_MAX_W) + " ▾")
        self.btn_title.updateGeometry()

    def _duplicate(self, _path: str, book_id: str) -> None:
        """重複匯入：切到那本書所在的書櫃再閃，不然看不到是哪一本。"""
        self.search.clear()
        self.color_filter.set_selected(set())
        if self.shelf is not None:
            self._switch_shelf(self.library.get(book_id).shelf)
        self.view.flash(book_id)

    def _import_finished(self, book_id: str) -> None:
        self.reload()
        book = self.library.get(book_id)
        show_toast(self, tr("已加入「{title}」（{n} 頁）", title=book.title, n=book.page_count))

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.view._layout()
        narrow = self.width() < 900  # 最小視窗（640）時上方列放不下：搜尋框縮短、設定只留齒輪
        self.search.setFixedWidth(120 if narrow else 180)
        self.btn_settings.setText("⚙" if narrow else "⚙ " + tr("設定"))
        self.btn_settings.updateGeometry()

    # ---- 匯入 -----------------------------------------------------------
    def choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("匯入電子書"), str(Path.home() / "Downloads"),
                                                tr("電子書 (*.pdf *.epub *.notex);;PDF (*.pdf);;EPUB (*.epub);;NoteX 打包檔 (*.notex)"))
        if paths:
            self.import_paths(paths)

    def import_paths(self, paths) -> None:
        n = self.importer.import_files(paths, shelf=self.shelf or DEFAULT_SHELF)
        skipped = len(paths) - n
        if n:
            show_toast(self, tr("正在匯入 {n} 本書…", n=n) + (tr("（略過 {skipped} 個不支援的檔案）", skipped=skipped) if skipped else ""))
        elif skipped:
            show_toast(self, tr("只支援 PDF、EPUB 與 NoteX 打包檔"))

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
        self.btn_edit.setText(tr("完成") if on else tr("編輯"))
        self.btn_edit.set_kind("done" if on else "normal")
        self.btn_edit.updateGeometry()
        if on:
            self.view.setFocus()

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape and self.view.editing:
            self.set_editing(False)
        elif ev.key() == Qt.Key.Key_F and ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.search.setFocus()
            self.search.selectAll()
        else:
            super().keyPressEvent(ev)

    def confirm_delete(self, book_id: str) -> None:
        book = self.library.get(book_id)
        if book.status == "importing":
            show_toast(self, tr("這本書還在匯入中，完成後才能移除"))
            return
        box = QMessageBox(QMessageBox.Icon.Question, tr("刪除書本"),
                          tr("要從書櫃移除「{title}」嗎？\n\n"
                             "之後可以從「檢視」選單的「還原移除的書」整本救回，劃記與計算紙也會一起回來。", title=book.title),
                          QMessageBox.StandardButton.Cancel, self)
        delete_btn = box.addButton(tr("移除"), QMessageBox.ButtonRole.DestructiveRole)
        box.exec()
        if box.clickedButton() is delete_btn:
            self.library.delete(book_id)
            self.reload()
            show_toast(self, tr("已移除「{title}」", title=book.title))

    def _open(self, book_id: str) -> None:
        book = self.library.get(book_id)
        if book.status == "ready":
            self.openBook.emit(book_id)
        elif book.status == "importing":
            show_toast(self, tr("這本書還在匯入中"))
        else:
            show_toast(self, tr("無法開啟：{error}", error=book.error), 4000)

    # ---- 選單 -----------------------------------------------------------
    def _context_menu(self, book_id: str, global_pos: QPointF) -> None:
        self.build_context_menu(book_id).exec(global_pos.toPoint())

    def build_context_menu(self, book_id: str) -> QMenu:
        book = self.library.get(book_id)
        menu = QMenu(self)
        ready = book.status == "ready"
        act = menu.addAction(tr("打開"))
        act.setEnabled(ready)
        act.triggered.connect(lambda: self._open(book_id))
        menu.addSeparator()
        act = menu.addAction(tr("更換封面…"))
        act.setEnabled(ready)
        act.triggered.connect(lambda: self.edit_cover(book_id))
        menu.addAction(tr("重新命名…")).triggered.connect(lambda: self._rename(book_id))
        tag = menu.addMenu(shelf_tags.icon(book.color) if book.color else shelf_tags.icon(""), tr("顏色標籤"))
        for key in (*COLORS, ""):
            if not key:
                tag.addSeparator()
            # 有圖示的項目勾選記號會被圓點蓋掉（Windows 樣式），所以目前的顏色在字後面打勾
            a = tag.addAction(shelf_tags.icon(key), shelf_tags.name(key) + ("  ✓" if book.color == key else ""))
            a.triggered.connect(lambda _=False, k=key: self._set_color(book_id, k))
        move = menu.addMenu(tr("移到書櫃"))
        for name in self.library.shelves():
            a = move.addAction(display_shelf(name))
            a.setEnabled(name != book.shelf)
            a.triggered.connect(lambda _=False, n=name: self._move(book_id, n))
        move.addSeparator()
        move.addAction(tr("新書櫃…")).triggered.connect(lambda: self._move_new(book_id))
        act = menu.addAction(tr("設定印刷頁碼…"))
        act.setEnabled(ready)
        act.triggered.connect(lambda: self._page_offset(book_id))
        act = menu.addAction(tr("匯出含劃記的 PDF…"))
        act.setEnabled(ready)
        act.triggered.connect(lambda: self.export_pdf(book_id))
        act = menu.addAction(tr("打包成一個檔（含筆記）…"))
        act.setEnabled(ready)
        act.triggered.connect(lambda: self.export_bundle(book_id))
        menu.addAction(tr("在檔案總管中顯示")).triggered.connect(lambda: _reveal(book.file_path))
        menu.addSeparator()
        menu.addAction(tr("移除…")).triggered.connect(lambda: self.confirm_delete(book_id))
        return menu

    def edit_cover(self, book_id: str) -> None:
        from .cover_editor import CoverEditor

        dlg = CoverEditor(self.library, self.library.get(book_id), self.render_client, self)
        if dlg.exec():
            self.reload()

    def _ask_save(self, book: Book, caption: str, suffix: str, kind: str) -> Path | None:
        """問存檔位置；取消或選在書庫裡（會蓋掉原檔）回傳 None。"""
        name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", book.title).strip(" .") or tr("未命名")
        dest, _ = QFileDialog.getSaveFileName(self.window(), caption, str(Path.home() / "Documents" / f"{name}{suffix}"), kind)
        if not dest:
            return None
        if self.library.root.resolve() in Path(dest).resolve().parents:
            show_toast(self.window(), tr("不能存在書庫的資料夾裡，請換個位置"), 3500)
            return None
        return Path(dest)

    def export_bundle(self, book_id: str) -> None:
        """打包成 .notex（原檔＋劃記＋計算紙＋錯題本）；拖回書櫃就能匯入。大檔要幾秒，在背景做。"""
        book = self.library.get(book_id)
        dest = self._ask_save(book, tr("打包成一個檔"), bundle.SUFFIX, tr("NoteX 打包檔 (*.notex)"))
        if dest is None:
            return

        def work() -> None:
            try:
                bundle.export_bundle(self.library, book_id, dest)
                msg = tr("已打包到 {dest}", dest=dest)
            except Exception as exc:  # noqa: BLE001 - 執行緒裡的例外要讓使用者看到
                msg = tr("打包失敗：{error}", error=exc)
            try:
                self._bundled.emit(msg)
            except RuntimeError:
                pass  # 視窗已經關掉

        show_toast(self.window(), tr("正在打包「{title}」…", title=book.title), 2500)
        self._bundle_thread = threading.Thread(target=work, name="notex-bundle")  # 不是 daemon：關程式時等它寫完
        self._bundle_thread.start()

    def export_pdf(self, book_id: str) -> None:
        """選位置後在背景匯出（閱讀器的右鍵選單也會叫這個，所以提示與對話框掛在主視窗上）。"""
        win = self.window()
        if self.exporter.is_busy():
            show_toast(win, tr("上一次匯出還在進行"))
            return
        book = self.library.get(book_id)
        dest = self._ask_save(book, tr("匯出含劃記的 PDF"), tr("（劃記）.pdf"), "PDF (*.pdf)")
        if dest is None:
            return
        try:
            info = self.render_client.open(book.file_path).result(timeout=120)
            self.render_client.close_doc(info["doc"])
            self.exporter.start(build_job(self.library, book, info, dest))
        except Exception as exc:  # noqa: BLE001 - 檔案損毀、磁碟拔掉等，都要讓使用者看到
            show_toast(win, tr("匯出失敗：{msg}", msg=str(exc).splitlines()[0] if str(exc) else type(exc).__name__), 5000)
            return
        show_toast(win, tr("正在匯出「{title}」…", title=book.title), 2500)

    def _rename(self, book_id: str) -> None:
        book = self.library.get(book_id)
        title, ok = QInputDialog.getText(self, tr("重新命名"), tr("書名："), text=book.title)
        if ok and title.strip():
            self.library.rename(book_id, title)
            self.reload()

    def _move(self, book_id: str, shelf: str) -> None:
        self.library.move_to_shelf(book_id, shelf)
        self.reload()
        show_toast(self, tr("已移到「{shelf}」", shelf=display_shelf(shelf)))

    def _move_new(self, book_id: str) -> None:
        name = self._ask_shelf_name(tr("新書櫃"))
        if name:
            self._move(book_id, name)

    def _set_color(self, book_id: str, color: str) -> None:
        self.library.set_color(book_id, color)
        self.reload()

    def _ask_shelf_name(self, caption: str, current: str = "") -> str | None:
        """問書櫃名稱並先建好；取消或名稱不行（提示原因）回傳 None。改名時 current 是原名。"""
        name, ok = QInputDialog.getText(self, caption, tr("書櫃名稱（例如：生物、數學、論文）："), text=current)
        if not ok or not name.strip():
            return None
        try:
            if current:
                return self.library.rename_shelf(current, name)
            return self.library.add_shelf(name)
        except LibraryError as exc:
            show_toast(self, str(exc), 3000)
            return None

    def new_shelf(self) -> None:
        name = self._ask_shelf_name(tr("新增書櫃"))
        if name:
            self._switch_shelf(name)
            show_toast(self, tr("已新增「{shelf}」：把 PDF 拖進來，或在書上按右鍵「移到書櫃」", shelf=name), 3500)

    def rename_shelf(self) -> None:
        if self.shelf in (None, DEFAULT_SHELF):
            return
        name = self._ask_shelf_name(tr("重新命名書櫃"), self.shelf)
        if name:
            self._switch_shelf(name)

    def delete_shelf(self) -> None:
        if self.shelf in (None, DEFAULT_SHELF):
            return
        n = self.library.shelf_counts().get(self.shelf, 0)
        text = tr("要刪除書櫃「{shelf}」嗎？", shelf=self.shelf)
        if n:
            text += "\n\n" + tr("裡面的 {n} 本書不會刪掉，會搬回「{home}」。", n=n, home=display_shelf(DEFAULT_SHELF))
        box = QMessageBox(QMessageBox.Icon.Question, tr("刪除書櫃"), text, QMessageBox.StandardButton.Cancel, self)
        btn = box.addButton(tr("刪除書櫃"), QMessageBox.ButtonRole.DestructiveRole)
        box.exec()
        if box.clickedButton() is btn:
            name = self.shelf
            self.library.delete_shelf(name)
            self._switch_shelf(DEFAULT_SHELF)
            show_toast(self, tr("已刪除書櫃「{shelf}」", shelf=name))

    def _page_offset(self, book_id: str) -> None:
        book = self.library.get(book_id)
        value, ok = QInputDialog.getInt(
            self, tr("設定印刷頁碼"),
            tr("如果 PDF 本身沒有頁碼資訊，課本第 1 頁是檔案的第幾頁？\n"
               "（例如前面有 12 頁封面與目錄，就填 13；PDF 有內建頁碼時會優先用內建的）"),
            book.page_offset + 1, 1, max(1, book.page_count))
        if ok:
            self.library.set_page_offset(book_id, value - 1)
            show_toast(self, tr("已設定：檔案第 {value} 頁是課本第 1 頁", value=value))

    def build_shelves_menu(self) -> QMenu:
        """中間書櫃名稱的下拉選單：全部書櫃、每個書櫃（附本數）、新增／改名／刪除。"""
        menu = QMenu(self)
        counts = self.library.shelf_counts()
        a = menu.addAction(tr("全部書櫃") + f"\t{sum(counts.values())}")
        a.setCheckable(True)
        a.setChecked(self.shelf is None)
        a.triggered.connect(lambda: self._switch_shelf(None))
        menu.addSeparator()
        for name in self.library.shelves():
            a = menu.addAction(f"{display_shelf(name)}\t{counts.get(name, 0)}")
            a.setCheckable(True)
            a.setChecked(name == self.shelf)
            a.triggered.connect(lambda _=False, n=name: self._switch_shelf(n))
        menu.addSeparator()
        menu.addAction(tr("＋ 新增書櫃…")).triggered.connect(self.new_shelf)
        custom = self.shelf not in (None, DEFAULT_SHELF)
        a = menu.addAction(tr("重新命名這個書櫃…"))
        a.setEnabled(custom)
        a.triggered.connect(self.rename_shelf)
        a = menu.addAction(tr("刪除這個書櫃…"))
        a.setEnabled(custom)
        a.triggered.connect(self.delete_shelf)
        return menu

    def _shelves_menu(self) -> None:
        menu = self.build_shelves_menu()
        pos = self.btn_title.mapToGlobal(self.btn_title.rect().bottomLeft())
        menu.exec(pos)

    def build_view_menu(self) -> QMenu:
        """「檢視」選單：排序、升降冪、顏色篩選、清單檢視、還原移除的書。"""
        menu = QMenu(self)
        menu.addAction(tr("排序")).setEnabled(False)  # 當小標題（addSection 在 Windows 樣式不顯示文字）
        for key, label in SORT_LABELS.items():
            a = menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(key == self.order)
            a.triggered.connect(lambda _=False, k=key: self._set_order(k))
        menu.addSeparator()
        desc_label, asc_label = direction_labels(self.order)
        for desc, label in ((True, desc_label), (False, asc_label)):
            a = menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(self.descending == desc)
            a.triggered.connect(lambda _=False, d=desc: self._set_descending(d))
        menu.addSeparator()
        colors = menu.addMenu(tr("顏色篩選"))
        for key in COLORS:
            a = colors.addAction(shelf_tags.icon(key), shelf_tags.name(key) + ("  ✓" if key in self.colors else ""))
            a.triggered.connect(lambda _=False, k=key: self.color_filter.set_selected(self.colors ^ {k}))
        colors.addSeparator()
        a = colors.addAction(tr("顯示全部顏色"))
        a.setEnabled(bool(self.colors))
        a.triggered.connect(lambda: self.color_filter.set_selected(set()))
        a = menu.addAction(tr("清單檢視"))
        a.setCheckable(True)
        a.setChecked(self.pages.currentWidget() is self.list)
        a.triggered.connect(self._toggle_list)
        trash = menu.addMenu(tr("還原移除的書"))
        items = self.library.trashed()[:20]
        trash.setEnabled(bool(items))
        for folder, title in items:
            trash.addAction(title).triggered.connect(lambda _=False, f=folder: self._restore(f))
        return menu

    def _shelf_menu(self) -> None:
        self.build_view_menu().exec(self.btn_shelf.mapToGlobal(self.btn_shelf.rect().bottomLeft()))

    def _restore(self, folder: Path) -> None:
        try:
            book = self.library.restore(folder)
        except DuplicateBookError as exc:
            show_toast(self, tr("{error}，不用還原", error=exc), 3000)
            return
        except (LibraryError, OSError, ValueError, KeyError) as exc:
            show_toast(self, tr("還原失敗：{error}", error=exc), 4000)
            return
        if self.shelf is not None:
            self._switch_shelf(book.shelf)
        else:
            self.reload()
        show_toast(self, tr("已還原「{title}」", title=book.title))

    def _switch_shelf(self, name: str | None) -> None:
        self.shelf = name
        self.library.set_setting("shelf_current", name)
        self.reload()

    def _set_order(self, key: str) -> None:
        """換排序方式時方向回到習慣的：日期新的在前、書名 A→Z。"""
        self.order = key
        self.descending = key != "title"
        self.library.set_setting("shelf_order", key)
        self.library.set_setting("shelf_desc", self.descending)
        self.reload()

    def _set_descending(self, on: bool) -> None:
        self.descending = on
        self.library.set_setting("shelf_desc", on)
        self.reload()

    def _colors_changed(self, keys: set) -> None:
        self.colors = set(keys)
        self.reload()


def _reveal(path: Path) -> None:
    """在檔案總管中選取該檔案。"""
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:  # pragma: no cover
        subprocess.Popen(["xdg-open", str(path.parent)])
