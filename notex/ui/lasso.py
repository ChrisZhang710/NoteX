"""套索：圈選鋼筆、螢光筆筆跡與文字方塊，拖曳移動、拉右下角縮放、Delete 刪除。

兩種選法（鉛筆盒套索下面切換）：自由圈（手畫一圈）、方形（拖一個矩形）。方形也是存成四個角的圈，之後的判定完全一樣。

複製／剪下／貼上（Ctrl+C／X／V）：payload() 把選到的東西換成相對於選取框左上角的座標（JSON），閱讀器放進剪貼簿
（另附一張圖，可以貼到 Word、OneNote）；paste() 換新 id 貼到目前這頁，一次貼上＝一個復原步驟，貼完直接選取它們。

由 Annotator 擁有並轉交滑鼠事件（座標慣例相同：pos 是畫布像素，pt 是頁面 point）。
拖曳中只改 self.moved（副本），放開才寫進書庫，一次動作＝一個復原步驟。便利貼標籤不參與（它的位置由頁緣決定）。
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

from ..core.annotations import AddItems, EditItems, Note, Stroke
from ..core.geometry import in_polygon, lasso_hits, transform_note, transform_stroke
from . import ink

if TYPE_CHECKING:
    from .annotate import Annotator

HANDLE_PX = 12
CLICK_PX = 4
MIME = "application/x-notex-ink"   # 剪貼簿裡的筆跡（JSON）
PASTE_OFFSET = 12.0                # 貼回原本那頁、原位置時錯開幾 point，才看得出貼了一份
_NOTE_SKIP = ("id", "page_key", "created_at", "updated_at")
BLUE = QColor(45, 106, 214)


class Lasso:
    def __init__(self, annot: "Annotator"):
        self.annot = annot
        self.loop: list[tuple[float, float]] | None = None  # 正在畫的圈
        self.strokes: list[Stroke] = []
        self.notes: list[Note] = []
        self.box: QRectF | None = None      # 選取範圍（頁面 point）
        self.mode = ""                      # "" / move / scale
        self.start = QPointF()
        self.moved: tuple[list[Stroke], list[Note], QRectF] | None = None  # 拖曳中的樣子

    # ---- 狀態 -----------------------------------------------------------
    def active(self) -> bool:
        return self.box is not None or self.loop is not None

    def clear(self) -> None:
        if self.active():
            self.loop, self.box, self.moved, self.mode = None, None, None, ""
            self.strokes, self.notes = [], []
            self.annot.reader.canvas.update()

    def hidden(self) -> set[str]:
        return {x.id for x in (*self.strokes, *self.notes)} if self.moved else set()

    def _select(self, strokes: list[Stroke], notes: list[Note]) -> None:
        self.strokes, self.notes = strokes, notes
        box = QRectF()
        for s in strokes:
            x0, y0, x1, y1 = s.bbox()
            box = box.united(QRectF(x0, y0, max(x1 - x0, 1), max(y1 - y0, 1)))
        for n in notes:
            box = box.united(ink.textbox_rect(n, QPointF(0, 0), 1.0))
        self.box = box if strokes or notes else None

    def _handle(self, zoom: float) -> QRectF:
        half = HANDLE_PX / zoom
        return QRectF(self.box.right() - half / 2, self.box.bottom() - half / 2, half * 1.5, half * 1.5)

    # ---- 滑鼠 -----------------------------------------------------------
    def press(self, pt: QPointF, zoom: float) -> None:
        self.start = pt
        if self.box is not None and self._handle(zoom).contains(pt):
            self.mode = "scale"
        elif self.box is not None and self.box.adjusted(-4, -4, 4, 4).contains(pt):
            self.mode = "move"
        else:
            self.clear()
            self.loop = [(pt.x(), pt.y())]

    def rect_mode(self) -> bool:
        return self.annot.reader.pencil.option("lasso") == "rect"

    def move(self, pt: QPointF) -> None:
        if self.loop is not None and self.rect_mode():
            (x0, y0), x1, y1 = self.loop[0], pt.x(), pt.y()
            self.loop = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        elif self.loop is not None:
            self.loop.append((pt.x(), pt.y()))
        elif self.mode:
            w, h = self.annot.reader.page_size_pt()
            box, d = self.box, pt - self.start
            anchor, scale, dx, dy = (box.left(), box.top()), 1.0, 0.0, 0.0
            if self.mode == "scale":
                size = max(box.width(), box.height())
                grow = d.x() if box.width() >= box.height() else d.y()
                room = min((w - box.left()) / box.width(), (h - box.top()) / box.height())
                scale = max(0.2, min(5.0, max(room, 1.0), 1 + grow / size))
            else:  # 留在頁面裡；選取範圍比頁面大時至少不要更出去
                dx = max(min(d.x(), max(0.0, w - box.right())), min(0.0, -box.left()))
                dy = max(min(d.y(), max(0.0, h - box.bottom())), min(0.0, -box.top()))
            self.moved = ([transform_stroke(s, anchor, scale, dx, dy) for s in self.strokes],
                          [transform_note(n, anchor, scale, dx, dy) for n in self.notes],
                          QRectF(box.left() + dx, box.top() + dy, box.width() * scale, box.height() * scale))
        else:
            return
        self.annot.reader.canvas.update()

    def release(self, zoom: float) -> None:
        if self.loop is not None:
            loop, self.loop = self.loop, None
            strokes, notes = self.annot.page_data(self.annot.reader.page)
            boxes = [n for n in notes if n.on_page]
            xs, ys = [p[0] for p in loop], [p[1] for p in loop]
            if (max(xs) - min(xs) + max(ys) - min(ys)) * zoom <= CLICK_PX:  # 點一下：選最上面的那一個
                x, y = loop[0]
                hit = [n for n in boxes if ink.textbox_rect(n, QPointF(0, 0), 1.0).contains(x, y)][-1:]
                self._select([] if hit else [s for s in strokes if s.hit(x, y, 4 / zoom)][-1:], hit)
            else:
                self._select([s for s in strokes if lasso_hits(s, loop)],
                             [n for n in boxes
                              if in_polygon(ink.textbox_rect(n, QPointF(0, 0), 1.0).center().toTuple(), loop)])
        elif self.moved is not None:
            (strokes, notes, box), self.moved = self.moved, None
            if box != self.box:
                edit = EditItems(self.annot.key(self.annot.reader.page), self.strokes, strokes,
                                 list(zip(self.notes, notes, strict=True)))
                self.strokes, self.notes, self.box = strokes, notes, box  # 先換好，push 會觸發重畫
                self.annot.undo.push(edit)
        self.mode = ""
        self.annot.reader.canvas.update()

    def delete(self) -> bool:
        if self.box is None:
            return False
        edit = EditItems(self.annot.key(self.annot.reader.page), self.strokes, [], [(n, None) for n in self.notes])
        self.clear()
        self.annot.undo.push(edit)
        return True

    # ---- 複製／貼上 -------------------------------------------------------
    def payload(self) -> dict | None:
        """選到的東西（座標相對於選取框左上角）。沒有選取時是 None。"""
        if self.box is None:
            return None
        x0, y0 = self.box.left(), self.box.top()
        notes = []
        for n in self.notes:
            d = {k: v for k, v in asdict(n).items() if k not in _NOTE_SKIP}
            d["x"], d["y"] = n.x - x0, n.y - y0
            notes.append(d)
        return {"v": 1, "id": uuid.uuid4().hex, "page": self.annot.key(self.annot.reader.page),
                "x": x0, "y": y0, "w": self.box.width(), "h": self.box.height(),
                "strokes": [{"tool": s.tool, "color": s.color, "width": s.width,
                             "points": [[px - x0, py - y0] for px, py in s.points]} for s in self.strokes],
                "notes": notes}

    def image(self, scale: float = 3.0) -> QImage:
        """選到的東西畫成一張白底的圖（給其他程式貼上用）。"""
        b = self.box.adjusted(-4, -4, 4, 4)
        img = QImage(max(1, round(b.width() * scale)), max(1, round(b.height() * scale)), QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink.paint_page_ink(p, self.strokes, self.notes, QPointF(-b.left() * scale, -b.top() * scale),
                           self.annot.reader.page_size_pt(), scale)
        p.end()
        return img

    def paste(self, data: dict, at: QPointF | None = None, repeat: int = 0) -> bool:
        """貼到目前這頁：at 是選取框中心要放的位置（頁面 point）；None 表示原位置（同一頁就錯開 repeat+1 次）。"""
        try:
            w, h = float(data["w"]), float(data["h"])
            strokes_in = [(str(s["tool"]), str(s["color"]), float(s["width"]),
                           [(float(px), float(py)) for px, py in s["points"]]) for s in data.get("strokes", [])]
            notes_in = [dict(n) for n in data.get("notes", [])]
        except (KeyError, TypeError, ValueError):
            return False
        if not strokes_in and not notes_in:
            return False
        reader = self.annot.reader
        key = self.annot.key(reader.page)
        pw, ph = reader.page_size_pt()
        if at is not None:
            x, y = at.x() - w / 2, at.y() - h / 2
        else:
            x, y = float(data.get("x", 0)), float(data.get("y", 0))
            if data.get("page") == key:
                x += PASTE_OFFSET * (repeat + 1)
                y += PASTE_OFFSET * (repeat + 1)
        x = min(max(0.0, x), max(0.0, pw - w))  # 留在頁面裡
        y = min(max(0.0, y), max(0.0, ph - h))
        strokes = [Stroke.new(key, tool, color, width, [(px + x, py + y) for px, py in pts])
                   for tool, color, width, pts in strokes_in if pts]
        fields = set(Note.__dataclass_fields__) - set(_NOTE_SKIP)
        notes = []
        for n in notes_in:
            try:
                extra = {k: v for k, v in n.items() if k in fields and k not in ("kind", "x", "y", "body")}
                notes.append(Note.new(key, str(n["kind"]), float(n["x"]) + x, float(n["y"]) + y, str(n.get("body", "")),
                                      **extra))
            except (KeyError, TypeError, ValueError):
                continue
        self.clear()
        self.annot.undo.push(AddItems(key, strokes, notes))
        self._select(strokes, notes)
        reader.canvas.update()
        return True

    # ---- 畫 -------------------------------------------------------------
    def paint_ink(self, p: QPainter, origin: QPointF, zoom: float, dpr: float, night: bool) -> None:
        if self.moved is not None:
            ink.paint_page_ink(p, self.moved[0], self.moved[1], origin, self.annot.reader.page_size_pt(), zoom, dpr,
                               night=night)

    def paint_overlay(self, p: QPainter, origin: QPointF, zoom: float) -> None:
        if not self.active():
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(BLUE, 1.4, Qt.PenStyle.DashLine))
        p.setBrush(QColor(45, 106, 214, 22))
        if self.loop is not None:
            p.drawPolygon(QPolygonF([QPointF(origin.x() + x * zoom, origin.y() + y * zoom) for x, y in self.loop]))
        else:
            b = self.moved[2] if self.moved else self.box
            r = QRectF(origin.x() + b.x() * zoom, origin.y() + b.y() * zoom, b.width() * zoom, b.height() * zoom)
            p.drawRoundedRect(r.adjusted(-4, -4, 4, 4), 4, 4)
            p.setPen(QPen(QColor("white"), 1.5))
            p.setBrush(BLUE)
            p.drawEllipse(r.bottomRight() + QPointF(4, 4), HANDLE_PX / 2, HANDLE_PX / 2)
        p.restore()
