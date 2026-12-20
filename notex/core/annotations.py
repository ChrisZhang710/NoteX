"""劃記儲存：筆跡（strokes）與文字（notes：便利貼、文字方塊），加上復原／重做。

資料表在 library.py 的 schema v3。這個模組不 import Qt，座標一律是 PDF point。

用法：
    store = AnnotationStore(library, book_id)
    undo = UndoStack(store)
    undo.push(AddStroke(Stroke.new("p3", "pen", "#1A3C8C", 1.2, [(x, y), ...])))
    undo.undo(); undo.redo()

每次修改都立刻寫入資料庫（自動存檔），並遞增該頁的 revision；
閱讀器用 revision 判斷捲頁用的合成圖（頁面＋劃記）是否要重做。
"""

from __future__ import annotations

import math
import time
import uuid
from array import array
from dataclasses import dataclass, field, replace

from ..i18n import tr
from .library import Library


_last_created = 0.0


def _created() -> float:
    """建立時間，保證每次都比上一次大。

    疊放順序靠 created_at 排序；Windows 的 time.time() 連續呼叫常拿到同一個值，同時間的兩筆搬動後順序會亂掉。
    """
    global _last_created
    _last_created = max(time.time(), _last_created + 1e-6)
    return _last_created


@dataclass
class Stroke:
    id: str
    page_key: str
    tool: str                      # pen / highlighter
    color: str
    width: float
    points: list[tuple[float, float]]
    created_at: float = field(default_factory=_created)

    @staticmethod
    def new(page_key: str, tool: str, color: str, width: float, points) -> "Stroke":
        return Stroke(uuid.uuid4().hex, page_key, tool, color, float(width), [(float(x), float(y)) for x, y in points])

    def bbox(self) -> tuple[float, float, float, float]:
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        pad = self.width / 2
        return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad

    def hit(self, x: float, y: float, radius: float) -> bool:
        """點 (x, y) 是否在筆跡 radius 範圍內（橡皮擦用）。"""
        x0, y0, x1, y1 = self.bbox()
        r = radius + self.width / 2
        if x < x0 - r or x > x1 + r or y < y0 - r or y > y1 + r:
            return False
        pts = self.points
        if len(pts) == 1:
            return math.hypot(x - pts[0][0], y - pts[0][1]) <= r
        for (ax, ay), (bx, by) in zip(pts, pts[1:], strict=False):
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / length2))
            if math.hypot(x - (ax + t * dx), y - (ay + t * dy)) <= r:
                return True
        return False


@dataclass
class Note:
    id: str
    page_key: str
    kind: str                      # sticky / textbox / image（計算紙的圖表，body 是 base64 的 PNG）
    x: float
    y: float
    body: str = ""
    w: float = 0.0
    color: str = "#FFE680"
    edge: str = "right"
    pinned: bool = False
    font_pt: float = 11.0
    created_at: float = field(default_factory=_created)
    updated_at: float = field(default_factory=time.time)
    ink: str = ""                  # 便利貼的手寫：JSON {"s": [{"c": 顏色, "w": 粗細, "p": [[x, y], …]}]}，卡片像素座標

    @staticmethod
    def new(page_key: str, kind: str, x: float, y: float, body: str = "", **kw) -> "Note":
        return Note(uuid.uuid4().hex, page_key, kind, float(x), float(y), body, **kw)

    @property
    def on_page(self) -> bool:
        """直接放在頁面上的（文字方塊、圖片），相對於收合在頁緣的便利貼。"""
        return self.kind != "sticky"

    @property
    def title(self) -> str:
        """便利貼收合時顯示的標題：第一個非空行，去掉 $ 與 LaTeX 指令的反斜線，最多 12 字。"""
        for line in self.body.splitlines():
            t = line.strip().replace("$", "").replace("\\", "")
            if t:
                return t[:12] + ("…" if len(t) > 12 else "")
        return tr("（手寫）") if self.ink else tr("（空白）")

    def is_blank(self) -> bool:
        """沒字也沒手寫（編輯器存檔時當作刪除）。"""
        return not self.body.strip() and not self.ink


def _pack(points) -> bytes:
    arr = array("f")
    for x, y in points:
        arr.append(x)
        arr.append(y)
    return arr.tobytes()


def _unpack(blob: bytes) -> list[tuple[float, float]]:
    arr = array("f")
    arr.frombytes(blob)
    return [(arr[i], arr[i + 1]) for i in range(0, len(arr) - 1, 2)]


class AnnotationStore:
    def __init__(self, library: Library, book_id: str):
        self.library = library
        self.book_id = book_id
        self._db = library._db
        self._lock = library._lock
        self.revisions: dict[str, int] = {}

    def _bump(self, page_key: str) -> None:
        self.revisions[page_key] = self.revisions.get(page_key, 0) + 1

    def revision(self, page_key: str) -> int:
        return self.revisions.get(page_key, 0)

    # ---- 筆跡 -----------------------------------------------------------
    def strokes(self, page_key: str) -> list[Stroke]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, page_key, tool, color, width, points, created_at FROM strokes "
                "WHERE book_id=? AND page_key=? ORDER BY created_at", (self.book_id, page_key)).fetchall()
        return [Stroke(r[0], r[1], r[2], r[3], r[4], _unpack(r[5]), r[6]) for r in rows]

    def pen_pages(self) -> dict[str, list[Stroke]]:
        """這本書每頁的鋼筆筆跡（手寫轉文字用；螢光筆、圖形不算）。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, page_key, tool, color, width, points, created_at FROM strokes "
                "WHERE book_id=? AND tool='pen' ORDER BY created_at", (self.book_id,)).fetchall()
        out: dict[str, list[Stroke]] = {}
        for r in rows:
            out.setdefault(r[1], []).append(Stroke(r[0], r[1], r[2], r[3], r[4], _unpack(r[5]), r[6]))
        return out

    def add_stroke(self, s: Stroke) -> None:
        x0, y0, x1, y1 = s.bbox()
        with self._lock:
            self._db.execute(
                "INSERT INTO strokes(id, book_id, page_key, tool, color, width, points, x0, y0, x1, y1, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (s.id, self.book_id, s.page_key, s.tool, s.color, s.width, _pack(s.points), x0, y0, x1, y1,
                 s.created_at))
        self._bump(s.page_key)

    def delete_stroke(self, s: Stroke) -> None:
        with self._lock:
            self._db.execute("DELETE FROM strokes WHERE id=?", (s.id,))
        self._bump(s.page_key)

    # ---- 便利貼與文字方塊 ---------------------------------------------------
    _NOTE_COLS = "id, page_key, kind, x, y, body, w, color, edge, pinned, font_pt, created_at, updated_at, ink"

    def notes(self, page_key: str | None = None, images: bool = True) -> list[Note]:
        """images=False：不要圖片（內容很大，列清單和搜尋用不到）。"""
        sql = f"SELECT {self._NOTE_COLS} FROM notes WHERE book_id=?"
        args: tuple = (self.book_id,)
        if page_key is not None:
            sql += " AND page_key=?"
            args += (page_key,)
        if not images:
            sql += " AND kind != 'image'"
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY created_at", args).fetchall()
        return [Note(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], bool(r[9]), r[10], r[11], r[12], r[13])
                for r in rows]

    def save_note(self, n: Note) -> None:
        """新增或整筆覆寫。"""
        n.updated_at = time.time()
        with self._lock:
            self._db.execute(
                f"INSERT OR REPLACE INTO notes(book_id, {self._NOTE_COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (self.book_id, n.id, n.page_key, n.kind, n.x, n.y, n.body, n.w, n.color, n.edge, int(n.pinned),
                 n.font_pt, n.created_at, n.updated_at, n.ink))
        self._bump(n.page_key)

    def delete_note(self, n: Note) -> None:
        with self._lock:
            self._db.execute("DELETE FROM notes WHERE id=?", (n.id,))
        self._bump(n.page_key)


# ---- 復原／重做 -------------------------------------------------------------
class Command:
    page_key = ""

    def do(self, store: AnnotationStore) -> None:
        raise NotImplementedError

    def undo(self, store: AnnotationStore) -> None:
        raise NotImplementedError


class AddStroke(Command):
    def __init__(self, stroke: Stroke):
        self.stroke = stroke
        self.page_key = stroke.page_key

    def do(self, store):
        store.add_stroke(self.stroke)

    def undo(self, store):
        store.delete_stroke(self.stroke)


class DeleteStrokes(Command):
    """橡皮擦一次拖過可能擦掉好幾筆，合成一個指令，復原時一起回來。"""

    def __init__(self, strokes: list[Stroke]):
        self.strokes = list(strokes)
        self.page_key = strokes[0].page_key if strokes else ""

    def do(self, store):
        for s in self.strokes:
            store.delete_stroke(s)

    def undo(self, store):
        for s in self.strokes:
            store.add_stroke(s)


class SaveNote(Command):
    """新增或修改便利貼／文字方塊。before=None 表示新增。"""

    def __init__(self, after: Note, before: Note | None = None):
        self.after = replace(after)
        self.before = replace(before) if before else None
        self.page_key = after.page_key

    def do(self, store):
        store.save_note(replace(self.after))

    def undo(self, store):
        if self.before is None:
            store.delete_note(self.after)
        else:
            store.save_note(replace(self.before))


class DeleteNote(Command):
    def __init__(self, note: Note):
        self.note = replace(note)
        self.page_key = note.page_key

    def do(self, store):
        store.delete_note(self.note)

    def undo(self, store):
        store.save_note(replace(self.note))


class EditItems(Command):
    """同一頁的一批改動當成一步：換掉筆跡（套索移動、局部擦除）、改或刪文字（after=None 表示刪除）。"""

    def __init__(self, page_key: str, remove: list[Stroke], add: list[Stroke],
                 notes: list[tuple[Note, Note | None]] = ()):
        self.page_key = page_key
        self.remove, self.add = list(remove), list(add)
        self.notes = [(replace(a), replace(b) if b else None) for a, b in notes]

    def do(self, store):
        self._swap(store, self.remove, self.add)
        for before, after in self.notes:
            store.save_note(replace(after)) if after else store.delete_note(before)

    def undo(self, store):
        self._swap(store, self.add, self.remove)
        for before, _ in self.notes:
            store.save_note(replace(before))

    @staticmethod
    def _swap(store, old, new):
        for s in old:
            store.delete_stroke(s)
        for s in new:
            store.add_stroke(s)


class AddItems(Command):
    """同一頁一次加進好幾筆筆跡與文字方塊（套索貼上、手寫轉文字）；remove 是同時拿掉的筆跡。一個復原步驟。"""

    def __init__(self, page_key: str, strokes: list[Stroke], notes: list[Note] = (), remove: list[Stroke] = ()):
        self.page_key = page_key
        self.strokes, self.remove = list(strokes), list(remove)
        self.notes = [replace(n) for n in notes]

    def do(self, store):
        for s in self.remove:
            store.delete_stroke(s)
        for s in self.strokes:
            store.add_stroke(s)
        for n in self.notes:
            store.save_note(replace(n))

    def undo(self, store):
        for n in self.notes:
            store.delete_note(n)
        for s in self.strokes:
            store.delete_stroke(s)
        for s in self.remove:
            store.add_stroke(s)


class UndoStack:
    LIMIT = 200

    def __init__(self, store: AnnotationStore, on_change=None):
        self.store = store
        self.on_change = on_change  # callback(page_key)
        self._done: list[Command] = []
        self._undone: list[Command] = []

    def push(self, cmd: Command) -> None:
        cmd.do(self.store)
        self._done.append(cmd)
        del self._done[: -self.LIMIT]
        self._undone.clear()
        self._changed(cmd)

    def undo(self) -> Command | None:
        if not self._done:
            return None
        cmd = self._done.pop()
        cmd.undo(self.store)
        self._undone.append(cmd)
        self._changed(cmd)
        return cmd

    def redo(self) -> Command | None:
        if not self._undone:
            return None
        cmd = self._undone.pop()
        cmd.do(self.store)
        self._done.append(cmd)
        self._changed(cmd)
        return cmd

    def can_undo(self) -> bool:
        return bool(self._done)

    def can_redo(self) -> bool:
        return bool(self._undone)

    def _changed(self, cmd: Command) -> None:
        if self.on_change:
            self.on_change(cmd.page_key)
