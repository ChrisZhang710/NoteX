"""劃記控制器：把工具（鉛筆盒）、畫布滑鼠事件、便利貼卡片、復原重做接到閱讀器上。

ReaderWindow 每開一本書建立一個 Annotator（關書時丟掉）。分工：
- 資料：core/annotations.py（AnnotationStore、UndoStack）
- 畫法：ui/ink.py
- 這裡：互動狀態（正在畫的筆、橡皮擦擦到哪些、滑鼠停在哪個標籤上、哪些卡片展開）

座標：滑鼠事件進來時是「某個元件上的像素」，用 view_geometry() 取得頁面左上角在那個元件上的位置與縮放，
換成 PDF point 後才存。
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication

from ..core.annotations import (AddStroke, AnnotationStore, DeleteNote, DeleteStrokes, EditItems, Note, SaveNote,
                                Stroke, UndoStack)
from ..core.geometry import cut_circle, shape_points
from ..core.shape_fit import correct as correct_shape
from ..i18n import tr
from . import ink, tint
from .chrome import show_toast
from .ink_index import InkIndex
from .lasso import Lasso
from .notes import NoteCard, NoteEditor

if TYPE_CHECKING:
    from .reader import ReaderWindow

HOVER_OPEN_MS = 300
HOVER_CLOSE_MS = 500
ERASER_RADIUS_PX = 7
MIN_POINT_DIST_PX = 0.8
SNAP_MIN_PX = 36  # 形狀校正：筆跡在螢幕上至少這麼大才校正（寫字的 o、l、1 不會被改成圓或直線）
COMPOSITE_CACHE = 6
DRAG_START_PX = 4  # 文字方塊：按住移動超過這個距離才算拖曳，否則是點一下編輯


class Annotator(QObject):
    def __init__(self, reader: "ReaderWindow", book_id: str):
        super().__init__(reader)
        self.reader = reader
        self.store = AnnotationStore(reader.library, book_id)
        self.undo = UndoStack(self.store, on_change=self._changed)
        self.ink_index = InkIndex(self.store, self)  # 手寫轉文字（搜尋手寫用）
        self._page_cache: dict[str, tuple[int, list[Stroke], list[Note]]] = {}
        self._composites: dict[int, tuple[tuple, QImage]] = {}
        self._layer_ink: tuple[tuple, list[Stroke], list[Note]] | None = None   # layer_ink 的結果
        self._box_memo: dict[int, tuple[object, str, tuple, QRectF]] = {}       # ink_boxes：id(筆跡) → 算過的
        # 互動狀態
        self.live: Stroke | None = None          # 正在畫的筆跡
        self.erasing: list[Stroke] | None = None  # 這次拖曳擦到的筆跡
        self.eraser_pos: QPointF | None = None    # 橡皮擦游標（畫布座標）
        self.drag: tuple[Note, Note, QPointF] | None = None  # 按住的文字方塊：(原本, 移動中的副本, 按下的畫布座標)
        self.cut: dict[str, tuple[Stroke, list[Stroke]]] | None = None  # 局部擦除中：原筆跡 id → (原筆跡, 剩下的幾段)
        self.shape: tuple[str, tuple[float, float]] | None = None  # 正在拉的圖形：(種類, 起點)
        self.lasso = Lasso(self)
        self.hover_id: str | None = None
        self._card_hovered = False
        self.hover_card = NoteCard(reader.views)
        self._wire_card(self.hover_card)
        self.pinned_cards: dict[str, NoteCard] = {}
        self._open_timer = QTimer(self, singleShot=True, interval=HOVER_OPEN_MS)
        self._open_timer.timeout.connect(self._open_hover)
        self._close_timer = QTimer(self, singleShot=True, interval=HOVER_CLOSE_MS)
        self._close_timer.timeout.connect(self._close_hover)
        # 標籤：單擊＝釘選，雙擊＝編輯。單擊延到雙擊間隔過了才生效，雙擊時就不會先切換釘選
        self._tab_click_id: str | None = None
        self._tab_click_timer = QTimer(self, singleShot=True)
        self._tab_click_timer.timeout.connect(self._tab_single_click)

    def dispose(self) -> None:
        self.ink_index.stop()
        self.hover_card.deleteLater()
        for c in self.pinned_cards.values():
            c.deleteLater()
        self.pinned_cards.clear()

    # ---- 資料 -----------------------------------------------------------
    def key(self, page: int) -> str:
        """閱讀順序的索引 → page_key（原書頁 'p<頁序>'、方格紙頁 'g<uuid>'）。"""
        return self.reader.page_key(page)

    def reset_cache(self) -> None:
        """頁面增刪後頁序會變：依頁序存的合成圖作廢。"""
        self._composites.clear()

    def page_data(self, page: int) -> tuple[list[Stroke], list[Note]]:
        k = self.key(page)
        rev = self.store.revision(k)
        cached = self._page_cache.get(k)
        if cached is None or cached[0] != rev:
            cached = (rev, self.store.strokes(k), self.store.notes(k))
            self._page_cache[k] = cached
        return cached[1], cached[2]

    def revision(self, page: int) -> int:
        return self.store.revision(self.key(page))

    def _changed(self, page_key: str) -> None:
        page = self.reader.index_of(page_key)
        if page is None:
            page = -1
        self._composites.pop(page, None)
        self.ink_index.page_changed(page_key)
        self.reader.annotations_changed(page)

    def find_note(self, note_id: str) -> Note | None:
        _, notes = self.page_data(self.reader.page)
        return next((n for n in notes if n.id == note_id), None)

    # ---- 畫 -------------------------------------------------------------
    def _hidden(self) -> set[str]:
        """正在擦、拖、套索搬動的東西：已存的那份先不畫。"""
        hidden = {s.id for s in self.erasing} if self.erasing else set()
        if self.drag is not None:
            hidden.add(self.drag[0].id)
        hidden |= self.lasso.hidden()
        if self.cut:
            hidden |= set(self.cut)
        return hidden

    def layer_ink(self) -> tuple[tuple, list[Stroke], list[Note]]:
        """PageCanvas 快取圖層裡該有的劃記：書庫裡的，減掉正在擦、拖、搬的，加上局部擦除剩下的段落。

        回傳 (token, 筆跡, 文字方塊與圖片)。token 一樣表示內容一樣（圖層不必比對）。
        """
        page = self.reader.page
        hidden = frozenset(self._hidden())
        cut = tuple((k, tuple(piece.id for piece in pieces)) for k, (_, pieces) in self.cut.items()) if self.cut else ()
        token = (self.key(page), self.revision(page), hidden, cut)
        if self._layer_ink is None or self._layer_ink[0] != token:
            strokes, notes = self.page_data(page)
            if self.cut:
                strokes = strokes + [piece for _, pieces in self.cut.values() for piece in pieces]
            self._layer_ink = (token, [s for s in strokes if s.id not in hidden],
                               [n for n in notes if n.on_page and n.id not in hidden])
        return self._layer_ink

    def ink_boxes(self, strokes: list[Stroke], notes: list[Note], zoom: float) -> dict[str, tuple[tuple, QRectF]]:
        """每個劃記的 (外觀簽章, 畫出來會碰到的範圍（point）)。快取圖層比對前後兩份，只重畫變了的那幾塊。

        簽章要包含所有會改變外觀的欄位；同一個物件（同一個 revision 內）直接沿用上次算的。
        """
        old, out = self._box_memo, {}
        memo: dict[int, tuple[object, str, tuple, QRectF]] = {}
        for s in strokes:
            hit = old.get(id(s))
            if hit is None or hit[0] is not s:
                pts = s.points
                x0, y0, x1, y1 = s.bbox()
                pad = s.width / 2 + 1.5
                sig = (s.tool, s.color, s.width, len(pts), pts[0], pts[len(pts) // 2], pts[-1]) if pts else ()
                hit = (s, "s" + s.id, sig, QRectF(x0 - pad, y0 - pad, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad))
            memo[id(s)] = hit
            out[hit[1]] = (hit[2], hit[3])
        for n in notes:
            r = ink.textbox_rect(n, QPointF(0, 0), zoom)
            box = QRectF(r.left() / zoom, r.top() / zoom, r.width() / zoom, r.height() / zoom).adjusted(-6, -6, 6, 6)
            out["n" + n.id] = ((n.kind, n.x, n.y, n.w, hash(n.body), n.color, n.font_pt, n.updated_at), box)
        self._box_memo = memo
        return out

    def paint_layer_ink(self, p: QPainter, origin: QPointF, zoom: float, only: QRectF | None = None,
                        boxes: dict[str, tuple[tuple, QRectF]] | None = None) -> None:
        """寫在紙上、已經存起來的東西（之後會一起染色）。only（point）：只畫碰得到這塊的，boxes 是 ink_boxes 的結果。"""
        _, strokes, notes = self.layer_ink()
        if only is not None and boxes is not None:
            strokes = [s for s in strokes if boxes["s" + s.id][1].intersects(only)]
            notes = [n for n in notes if boxes["n" + n.id][1].intersects(only)]
        night = self.reader.page_tint == "night"
        dpr = self.reader.devicePixelRatioF()
        ink.paint_page_ink(p, strokes, notes, origin, self.reader.page_size_pt(), zoom, dpr, None, night)

    def paint_live_ink(self, p: QPainter, origin: QPointF, zoom: float) -> None:
        """正在畫的那一筆、拖曳中的文字方塊、套索搬動中的東西。每次滑鼠移動都會重畫，要很便宜。"""
        night = self.reader.page_tint == "night"
        dpr = self.reader.devicePixelRatioF()
        if self.live is not None:
            ink.paint_stroke(p, self.live, origin, zoom, night)
        if self.drag is not None:
            ink.paint_textbox(p, self.drag[1], origin, zoom, dpr, night)
        self.lasso.paint_ink(p, origin, zoom, dpr, night)

    def paint_canvas_overlay(self, p: QPainter, origin: QPointF, zoom: float) -> None:
        """介面元素：便利貼標籤、拖曳外框、橡皮擦游標（不染色）。"""
        _, notes = self.page_data(self.reader.page)
        ink.paint_highlights(p, self.reader.search_rects(self.reader.page), origin, zoom,
                             self.reader.search_current(self.reader.page))
        self.reader.textsel.paint(p, origin, zoom)
        ink.paint_sticky_tabs(p, notes, origin, *self.reader.page_size_pt(), zoom, hovered=self.hover_id)
        if self.drag is not None:
            note = self.drag[1]
            p.setPen(QPen(QColor(45, 106, 214, 180), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(ink.textbox_rect(note, origin, zoom).adjusted(-4, -3, 4, 3))
        self.lasso.paint_overlay(p, origin, zoom)
        if self.eraser_pos is not None:
            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(80, 80, 80, 200), 1))
            p.setBrush(QColor(255, 255, 255, 90))
            p.drawEllipse(self.eraser_pos, ERASER_RADIUS_PX, ERASER_RADIUS_PX)
            p.restore()

    def composite(self, page: int, image: QImage, scale: float) -> QImage:
        """捲頁用：頁面圖 + 劃記 + 紙張顏色（scale = 圖的每 point 像素數）。都沒有時直接回傳原圖。"""
        strokes, notes = self.page_data(page)
        mode = self.reader.page_tint
        found = self.reader.search_rects(page)
        if not strokes and not notes and not found and mode == "white":
            return image
        current = self.reader.search_current(page)
        key = (scale, self.revision(page), image.cacheKey(), mode, str(found), str(current))
        cached = self._composites.get(page)
        if cached is not None and cached[0] == key:
            return cached[1]
        img = image.convertToFormat(QImage.Format.Format_RGB32)
        dpr = self.reader.devicePixelRatioF()
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = self.reader.page_size_pt(page)
        ink.paint_page_ink(p, strokes, notes, QPointF(0, 0), size, scale, dpr, night=mode == "night")
        tint.paint(p, QRectF(img.rect()), mode)
        ink.paint_highlights(p, found, QPointF(0, 0), scale, current)
        ink.paint_sticky_tabs(p, notes, QPointF(0, 0), *size, scale, dpr, out=0)
        p.end()
        self._composites[page] = (key, img)
        for old in sorted(self._composites, key=lambda q: -abs(q - self.reader.page))[COMPOSITE_CACHE:]:
            del self._composites[old]
        return img

    def paint_snip(self, image: QImage, page: int, scale: float, clip: tuple[float, float, float, float]) -> QImage:
        """截圖：在重新渲染的高解析度圖上加筆跡與文字方塊（不畫便利貼標籤）。"""
        strokes, notes = self.page_data(page)
        if not strokes and not any(n.on_page for n in notes):
            return image
        img = image.convertToFormat(QImage.Format.Format_RGB32)
        p = QPainter(img)
        origin = QPointF(-clip[0] * scale, -clip[1] * scale)
        ink.paint_page_ink(p, strokes, notes, origin, self.reader.page_size_pt(page), scale)
        p.end()
        return img

    def reaches_beyond(self, w: float, h: float) -> bool:
        """這頁有沒有東西超出 w × h（收掉頁邊延伸前檢查，免得筆跡留在看不到的地方）。"""
        strokes, notes = self.page_data(self.reader.page)
        boxes = [QRectF(QPointF(*s.bbox()[:2]), QPointF(*s.bbox()[2:])) for s in strokes]
        boxes += [ink.textbox_rect(n, QPointF(0, 0), 1.0) if n.kind == "image" else QRectF(n.x, n.y, 1, 1) for n in notes]
        return any(b.right() > w + 4 or b.bottom() > h + 4 for b in boxes)

    # ---- 書寫（畫布座標）---------------------------------------------------
    def to_page(self, pos: QPointF, origin: QPointF, zoom: float) -> QPointF:
        return QPointF((pos.x() - origin.x()) / zoom, (pos.y() - origin.y()) / zoom)

    def press(self, tool: str, pos: QPointF, origin: QPointF, zoom: float) -> bool:
        """畫布上按下滑鼠。回傳 True 表示事件已處理（不要平移）。"""
        pt = self.to_page(pos, origin, zoom)
        w, h = self.reader.page_size_pt()
        inside = 0 <= pt.x() <= w and 0 <= pt.y() <= h
        page_key = self.key(self.reader.page)
        if tool in ("pen", "highlighter"):
            if not inside:
                return True
            width = self.reader.pencil.stroke_width(tool)
            self.live = Stroke.new(page_key, tool, self.reader.pencil.color(tool), width, [(pt.x(), pt.y())])
            self._close_hover()
            return True
        if tool == "shape":
            if inside:
                self.shape = (self.reader.pencil.option("shape"), (pt.x(), pt.y()))
                self.live = Stroke.new(page_key, "pen", self.reader.pencil.color("shape"), self.reader.pencil.stroke_width("shape"),
                                       [(pt.x(), pt.y())])
            return True
        if tool == "lasso":
            self.lasso.press(pt, zoom)
            return True
        if tool == "eraser":
            if self.reader.pencil.option("eraser") == "part":
                self.cut = {}
            else:
                self.erasing = []
            self._erase_at(pt, zoom)
            self.eraser_pos = pos
            return True
        if tool == "text":
            if not inside:
                return True
            hit = self.textbox_at(pos, origin, zoom)
            if hit is not None:
                self.drag = (hit, replace(hit), pos)  # 放開時才決定是拖曳還是點一下編輯
            else:
                self.new_note("textbox", pt)
            return True
        if tool == "sticky":
            if inside:
                self.new_note("sticky", pt)
            return True
        return False

    def move(self, tool: str, pos: QPointF, origin: QPointF, zoom: float, straight: bool = False) -> None:
        """straight：按住 Shift，筆跡變成起點到游標的直線；接近水平或垂直時自動對齊。"""
        pt = self.to_page(pos, origin, zoom)
        if self.drag is not None:
            before, note, start = self.drag
            d = pos - start
            if note.x != before.x or note.y != before.y or d.manhattanLength() >= DRAG_START_PX:
                w, h = self.reader.page_size_pt()
                note.x = min(max(before.x + d.x() / zoom, 0.0), w - 10)
                note.y = min(max(before.y + d.y() / zoom, 0.0), h - 10)
                self.reader.canvas.update()
            return
        if tool == "lasso":
            self.lasso.move(pt)
            return
        if self.live is not None and self.shape is not None:
            w, h = self.reader.page_size_pt()
            pts = shape_points(self.shape[0], self.shape[1], (pt.x(), pt.y()), regular=straight)
            self.live.points = [(min(max(x, 0.0), w), min(max(y, 0.0), h)) for x, y in pts]
            self.reader.canvas.update()
        elif self.live is not None and straight:
            x0, y0 = self.live.points[0]
            w, h = self.reader.page_size_pt()
            x, y = min(max(pt.x(), 0.0), w), min(max(pt.y(), 0.0), h)
            if abs(y - y0) < abs(x - x0) * 0.06:
                y = y0
            elif abs(x - x0) < abs(y - y0) * 0.06:
                x = x0
            self.live.points[1:] = [(x, y)]
            self.reader.canvas.update()
        elif self.live is not None:
            last = self.live.points[-1]
            if abs(last[0] - pt.x()) * zoom + abs(last[1] - pt.y()) * zoom >= MIN_POINT_DIST_PX:
                w, h = self.reader.page_size_pt()
                self.live.points.append((min(max(pt.x(), 0.0), w), min(max(pt.y(), 0.0), h)))
                self.reader.canvas.update()
        elif tool == "eraser":
            self.eraser_pos = pos
            if self.erasing is not None or self.cut is not None:
                self._erase_at(pt, zoom)
            self.reader.canvas.update()

    def release(self, tool: str, pos: QPointF, origin: QPointF, zoom: float) -> None:
        if self.drag is not None:
            (before, note, _), self.drag = self.drag, None
            if (note.x, note.y) == (before.x, before.y):
                self.edit_note(before)
            else:
                self.undo.push(SaveNote(note, before=before))
            self.reader.canvas.update()
        elif self.live is not None:
            stroke, self.live = self.live, None
            shape, self.shape = self.shape, None
            x0, y0, x1, y1 = stroke.bbox()
            if shape is not None and x1 - x0 + y1 - y0 < 2 * stroke.width + 4:
                self.reader.canvas.update()
                return  # 沒有拉開，不留下一個小點
            if stroke.tool == "highlighter" and len(stroke.points) == 1:
                self.reader.canvas.update()
                return  # 螢光筆只點一下不算
            self.undo.push(AddStroke(stroke))
            if shape is None and len(stroke.points) > 2:
                fixed = correct_shape(stroke.points, self.reader.pencil.snap, SNAP_MIN_PX / zoom)
                if fixed is not None:
                    # 分成兩步：Ctrl+Z 第一次只拿掉校正，留下手繪的原樣
                    clean = Stroke.new(stroke.page_key, stroke.tool, stroke.color, stroke.width, fixed[1])
                    self.undo.push(EditItems(stroke.page_key, [stroke], [clean]))
        elif tool == "lasso":
            self.lasso.release(zoom)
        elif self.cut is not None:
            cut, self.cut = self.cut, None
            if cut:
                self.undo.push(EditItems(self.key(self.reader.page), [s for s, _ in cut.values()],
                                         [piece for _, pieces in cut.values() for piece in pieces]))
            self.reader.canvas.update()
        elif self.erasing is not None:
            hits, self.erasing = self.erasing, None
            if hits:
                self.undo.push(DeleteStrokes(hits))
            self.reader.canvas.update()

    def leave(self) -> None:
        if self.eraser_pos is not None:
            self.eraser_pos = None
            self.reader.canvas.update()

    def _erase_at(self, pt: QPointF, zoom: float) -> None:
        strokes, _ = self.page_data(self.reader.page)
        if self.cut is not None:
            for s in strokes:
                pieces = self.cut[s.id][1] if s.id in self.cut else [s]
                left, changed = [], False
                for piece in pieces:
                    parts = cut_circle(piece.points, (pt.x(), pt.y()), ERASER_RADIUS_PX / zoom + s.width / 2)
                    changed = changed or parts is not None
                    left += [piece] if parts is None else [
                        replace(s, id=uuid.uuid4().hex, points=part) for part in parts]
                if changed:
                    self.cut[s.id] = (s, left)
            return
        taken = {s.id for s in self.erasing}
        for s in strokes:
            if s.id not in taken and s.hit(pt.x(), pt.y(), ERASER_RADIUS_PX / zoom):
                self.erasing.append(s)
                taken.add(s.id)

    def textbox_at(self, pos: QPointF, origin: QPointF, zoom: float) -> Note | None:
        _, notes = self.page_data(self.reader.page)
        for n in reversed(notes):
            if n.on_page and ink.textbox_rect(n, origin, zoom).adjusted(-3, -3, 3, 3).contains(pos):
                return n
        return None

    # ---- 便利貼標籤（任何檢視的元件座標）-------------------------------------
    def tab_at(self, pos: QPointF, origin: QPointF, zoom: float) -> Note | None:
        _, notes = self.page_data(self.reader.page)
        w, h = self.reader.page_size_pt()
        out = ink.TAB_OUT if self.reader.mode == "canvas" else 0
        for n, r in ink.sticky_tabs(notes, w, h, zoom, out=out):
            if r.translated(origin).contains(pos):
                return n
        return None

    def hover(self, note: Note | None) -> None:
        """閱讀器在滑鼠移動時呼叫（傳入目前滑鼠下的標籤）。"""
        if self.live is not None or self.erasing is not None or self.cut is not None or self.lasso.active():
            return  # 正在畫的時候不展開
        new_id = note.id if note else None
        if new_id == self.hover_id:
            if new_id is not None:
                self._close_timer.stop()
            return
        old = self.hover_id
        self.hover_id = new_id
        if new_id is not None:
            self._close_timer.stop()
            if self.hover_card.isVisible() and self.hover_card.note and self.hover_card.note.id != new_id:
                self._open_hover()  # 已經有卡片開著：直接換內容，不用再等
            else:
                self._open_timer.start()
        else:
            self._open_timer.stop()
            if not self._card_hovered:
                self._close_timer.start()
        if old != new_id and self.reader.mode == "canvas":
            self.reader.canvas.update()

    def _open_hover(self) -> None:
        note = self.find_note(self.hover_id) if self.hover_id else None
        if note is None or note.pinned:
            return
        self.hover_card.set_note(note)
        self.hover_card.show()
        self.hover_card.raise_()
        self.relayout_cards()

    def _close_hover(self) -> None:
        self._open_timer.stop()
        if self._card_hovered:
            return
        self.hover_card.hide()
        if self.hover_id is not None:
            self.hover_id = None
            if self.reader.mode == "canvas":
                self.reader.canvas.update()

    def _wire_card(self, card: NoteCard) -> None:
        card.pinToggled.connect(self.toggle_pin)
        card.editRequested.connect(lambda nid: self._edit_by_id(nid))
        card.hoverChanged.connect(lambda inside, c=card: self._card_hover(c, inside))

    def _card_hover(self, card: NoteCard, inside: bool) -> None:
        if card is not self.hover_card:
            return
        self._card_hovered = inside
        if inside:
            self._close_timer.stop()
        else:
            self._close_timer.start()

    def relayout_cards(self) -> None:
        """依目前檢視重新擺放展開的卡片（換頁、捲動、縮放、翻頁動畫後呼叫）。"""
        geo = self.reader.view_geometry()
        animating = self.reader.mode == "curl" and self.reader.curl.isAnimating()
        if geo is None or animating:
            self.hover_card.hide()
            for c in self.pinned_cards.values():
                c.hide()
            return
        origin, zoom = geo
        _, notes = self.page_data(self.reader.page)
        w, h = self.reader.page_size_pt()
        out = ink.TAB_OUT if self.reader.mode == "canvas" else 0
        tabs = {n.id: r.translated(origin) for n, r in ink.sticky_tabs(notes, w, h, zoom, out=out)}
        # 釘選的卡片
        pinned = [n for n in notes if n.kind == "sticky" and n.pinned]
        for nid in list(self.pinned_cards):
            if nid not in {n.id for n in pinned}:
                self.pinned_cards.pop(nid).deleteLater()
        area = QRectF(self.reader.views.rect())
        next_top = area.top() + 4
        for n in pinned:
            card = self.pinned_cards.get(n.id)
            if card is None:
                card = NoteCard(self.reader.views)
                self._wire_card(card)
                self.pinned_cards[n.id] = card
            card.set_note(n)
            next_top = self._place(card, tabs.get(n.id), area, next_top)
            card.show()
            card.raise_()
        if self.hover_card.isVisible() and self.hover_card.note is not None:
            self._place(self.hover_card, tabs.get(self.hover_card.note.id), area, area.top() + 4)
            self.hover_card.raise_()

    @staticmethod
    def _place(card: NoteCard, tab: QRectF | None, area: QRectF, min_top: float) -> float:
        if tab is None:
            card.hide()
            return min_top
        x = tab.left() - card.width() - 2
        if x < area.left() + 4:
            x = area.left() + 4
        y = max(min_top, tab.top() - 6)
        if y + card.height() > area.bottom() - 4:
            y = max(area.top() + 4, area.bottom() - 4 - card.height())
        card.move(QPoint(int(x), int(y)))
        return y + card.height() + 4

    def click_tab(self, note: Note) -> None:
        if note.kind == "more":  # 「+N」：標籤放不下，到抽屜看全部
            self.reader.show_notes_list()
            return
        self._tab_click_id = note.id
        self._tab_click_timer.start(QApplication.doubleClickInterval())

    def double_click_tab(self, note: Note) -> None:
        if note.kind == "more":
            return
        self._tab_click_timer.stop()
        self._tab_click_id = None
        self.edit_note(note)

    def _tab_single_click(self) -> None:
        if self._tab_click_id is not None:
            self.toggle_pin(self._tab_click_id)
            self._tab_click_id = None

    def toggle_pin(self, note_id: str) -> None:
        note = self.find_note(note_id)
        if note is None:
            return
        note.pinned = not note.pinned
        self.store.save_note(note)  # 釘選只是顯示狀態，不進復原堆疊
        if note.pinned and self.hover_card.note and self.hover_card.note.id == note_id:
            self._card_hovered = False
            self.hover_card.hide()
        self._changed(note.page_key)

    def toggle_all_pins(self) -> None:
        _, notes = self.page_data(self.reader.page)
        stickies = [n for n in notes if n.kind == "sticky"]
        if not stickies:
            return
        target = not all(n.pinned for n in stickies)
        for n in stickies:
            n.pinned = target
            self.store.save_note(n)
        self.hover_card.hide()
        self._changed(self.key(self.reader.page))

    # ---- 新增／編輯 -------------------------------------------------------
    def new_note(self, kind: str, pt: QPointF) -> None:
        if kind == "sticky":
            note = Note.new(self.key(self.reader.page), "sticky", pt.x(), pt.y(), "", color=ink.NOTE_COLORS[0])
        else:
            note = Note.new(self.key(self.reader.page), "textbox", pt.x(), pt.y(), "",
                            color=self.reader.pencil.color("text"), font_pt=11.0)
            w, _ = self.reader.page_size_pt()
            note.w = max(60.0, w - pt.x() - 24)  # 寫到頁面右邊界前自動換行
        dlg = NoteEditor(note, self.reader, is_new=True, snap=self.reader.pencil.snap)
        if dlg.exec() and dlg.result_action == "save":
            vals = dlg.values()
            if not vals["body"].strip() and not vals.get("ink"):
                return
            for k, v in vals.items():
                setattr(note, k, v)
            self.undo.push(SaveNote(note))

    def add_textbox(self, body: str, pt: QPointF, font_pt: float = 11.0) -> Note:
        """不開編輯器直接放一個文字方塊（計算紙、AI 回答、手寫算式結果的「貼到書頁」）。"""
        w, _ = self.reader.page_size_pt()
        note = Note.new(self.key(self.reader.page), "textbox", pt.x(), pt.y(), body,
                        color=self.reader.pencil.color("text"), font_pt=font_pt)
        note.w = max(60.0, w - pt.x() - 24)
        return self._put(note, pt)

    def add_sticky(self, body: str, pt: QPointF) -> Note:
        """不開編輯器直接新增一張便利貼（AI 回答「存成便利貼」）。標題取第一行。"""
        note = Note.new(self.key(self.reader.page), "sticky", pt.x(), pt.y(), body, color=ink.NOTE_COLORS[0])
        self.undo.push(SaveNote(note))
        return note

    def add_image(self, png_b64: str, pt: QPointF) -> Note:
        """計算紙的圖表貼到書頁，寬度最多半頁。"""
        note = Note.new(self.key(self.reader.page), "image", pt.x(), pt.y(), png_b64)
        note.w = min(260.0, self.reader.page_size_pt()[0] * 0.5)
        return self._put(note, pt)

    def _put(self, note: Note, pt: QPointF) -> Note:
        """放在離 pt 最近的空白處；整頁都是字時放在 pt，和已有的文字方塊重疊就往下挪。"""
        w, h = self.reader.page_size_pt()
        _, notes = self.page_data(self.reader.page)
        taken = [ink.textbox_rect(n, QPointF(0, 0), 1.0) for n in notes if n.on_page]
        size = ink.textbox_rect(note, QPointF(0, 0), 1.0)
        base = self.reader.fit_images.get(self.reader.page)
        if base is not None and not self.reader.is_grid():
            spot = ink.blank_spot(base[0], base[1], (size.width(), size.height()), pt, taken)
            if spot is not None:
                note.x, note.y = spot.x(), spot.y()
                if note.kind == "textbox":
                    note.w = max(size.width() + 12, w - note.x - 24)  # 不能比量過的內容窄，否則會換行
                self.undo.push(SaveNote(note))
                return note
        for r in sorted(taken, key=lambda r: r.top()):
            if r.intersects(size.translated(0, note.y - pt.y())):
                note.y = r.bottom() + 6
        note.y = max(0.0, min(note.y, h - size.height() - 4))
        self.undo.push(SaveNote(note))
        return note

    def _edit_by_id(self, note_id: str) -> None:
        note = self.find_note(note_id)
        if note is not None:
            self.edit_note(note)

    def edit_note(self, note: Note) -> None:
        self.lasso.clear()
        if note.kind == "image":
            show_toast(self.reader, tr("圖片用套索（L）移動、縮放或刪除"), 2200)
            return
        self._card_hovered = False
        self.hover_card.hide()
        dlg = NoteEditor(note, self.reader, snap=self.reader.pencil.snap)
        if not dlg.exec():
            return
        if dlg.result_action == "delete":
            self.undo.push(DeleteNote(note))
        elif dlg.result_action == "save":
            vals = dlg.values()
            if not vals["body"].strip() and not vals.get("ink"):
                self.undo.push(DeleteNote(note))
                return
            after = Note(**{**note.__dict__, **vals})
            if after != note:
                self.undo.push(SaveNote(after, before=note))

