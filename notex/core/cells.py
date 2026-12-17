"""計算紙的儲存格（每本書一張計算紙）。資料表在 library.py 的 schema v4。不 import Qt。

一格 = 一段程式碼（python）或一段筆記（latex：文字＋$公式$），加上上次執行的輸出。
每次修改都立刻寫入資料庫，跟劃記一樣沒有「儲存」按鈕。
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field

from .library import Library


@dataclass
class Cell:
    id: str
    page_key: str
    ord: float
    kind: str = "python"            # python / latex
    source: str = ""
    outputs: list[dict] = field(default_factory=list)
    status: str = ""                # ok / error / aborted / timeout；空字串 = 沒執行過
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


class CellStore:
    def __init__(self, library: Library, book_id: str):
        self.library = library
        self.book_id = book_id
        self._db = library._db
        self._lock = library._lock

    def cells(self) -> list[Cell]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, page_key, ord, kind, source, output, status, created_at, updated_at FROM cells "
                "WHERE book_id=? ORDER BY ord", (self.book_id,)).fetchall()
        out = []
        for r in rows:
            try:
                outputs = json.loads(r[5]) if r[5] else []
            except ValueError:
                outputs = []
            out.append(Cell(r[0], r[1], r[2], r[3], r[4], outputs, r[6], r[7], r[8]))
        return out

    def add(self, page_key: str, kind: str = "python", source: str = "", after: Cell | None = None) -> Cell:
        """新增一格：after=None 放最後，否則插在 after 後面（ord 取中間值）。"""
        with self._lock:
            ord_ = self._ord_after(after)
            if ord_ is None:  # 同一處插入太多次，浮點數沒有中間值了：重新編號再算一次
                self._renumber()
                ord_ = self._ord_after(after)
            cell = Cell(uuid.uuid4().hex, page_key, ord_, kind, source)
            self.save(cell)
        return cell

    def _ord_after(self, after: Cell | None) -> float | None:
        row = self._db.execute("SELECT ord FROM cells WHERE id=?", (after.id,)).fetchone() if after else None
        if row is None:
            last = self._db.execute("SELECT MAX(ord) FROM cells WHERE book_id=?", (self.book_id,)).fetchone()[0]
            return (last or 0.0) + 1.0
        nxt = self._db.execute("SELECT MIN(ord) FROM cells WHERE book_id=? AND ord>?",
                               (self.book_id, row[0])).fetchone()[0]
        if nxt is None:
            return row[0] + 1.0
        mid = (row[0] + nxt) / 2
        return mid if row[0] < mid < nxt else None

    def _renumber(self) -> None:
        ids = [r[0] for r in self._db.execute("SELECT id FROM cells WHERE book_id=? ORDER BY ord", (self.book_id,))]
        self._db.executemany("UPDATE cells SET ord=? WHERE id=?", [(i + 1.0, cid) for i, cid in enumerate(ids)])

    def save(self, cell: Cell) -> None:
        """新增或更新。已存在的格子不動 ord（重新編號後，記憶體裡的 cell.ord 可能是舊的）。"""
        cell.updated_at = time.time()
        with self._lock:
            self._db.execute(
                "INSERT INTO cells(id, book_id, page_key, ord, kind, source, output, status, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET page_key=excluded.page_key, "
                "source=excluded.source, output=excluded.output, status=excluded.status, updated_at=excluded.updated_at",
                (cell.id, self.book_id, cell.page_key, cell.ord, cell.kind, cell.source,
                 json.dumps(cell.outputs, ensure_ascii=False), cell.status, cell.created_at, cell.updated_at))

    def delete(self, cell: Cell) -> None:
        with self._lock:
            self._db.execute("DELETE FROM cells WHERE id=?", (cell.id,))


def save_result(library: Library, cell_id: str, outputs: list[dict], status: str) -> None:
    """只更新執行結果。給「算到一半換書了」的格子用；格子已經刪掉時什麼都不做。"""
    with library._lock:
        library._db.execute("UPDATE cells SET output=?, status=?, updated_at=? WHERE id=?",
                            (json.dumps(outputs, ensure_ascii=False), status, time.time(), cell_id))


def result_latex(outputs: list[dict]) -> str | None:
    """執行結果裡的 LaTeX（SymPy 的 text/latex 是 `$\\displaystyle ...$`），去掉外層 $ 與 \\displaystyle。"""
    for o in outputs:
        if o.get("type") in ("result", "display"):
            tex = o.get("data", {}).get("text/latex")
            if tex:
                return strip_math(tex)
    return None


def strip_math(tex: str) -> str:
    t = tex.strip()
    for open_, close in (("$$", "$$"), ("$", "$"), ("\\[", "\\]"), ("\\(", "\\)")):
        if t.startswith(open_) and t.endswith(close) and len(t) > len(open_) + len(close):
            t = t[len(open_):-len(close)].strip()
            break
    if t.startswith("\\displaystyle"):
        t = t[len("\\displaystyle"):].strip()
    return t
