"""錯題本：每次截圖自動收一份。圖檔在書的資料夾 snips/<id>.png，清單在 snips 資料表（library.py schema v6）。不 import Qt。"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .library import Library


@dataclass
class Snip:
    id: str
    page_key: str
    title: str          # 截圖當時的頁名，頁面刪掉後仍看得出是哪裡
    done: bool          # 已複習
    created_at: float
    path: Path


class SnipStore:
    def __init__(self, library: Library, book_id: str):
        self.book_id = book_id
        self.folder = library.get(book_id).folder / "snips"
        self._db = library._db
        self._lock = library._lock

    def snips(self) -> list[Snip]:
        """新的在前。"""
        with self._lock:
            rows = self._db.execute("SELECT id, page_key, title, done, created_at FROM snips WHERE book_id=? "
                                    "ORDER BY created_at DESC", (self.book_id,)).fetchall()
        return [Snip(r[0], r[1], r[2], bool(r[3]), r[4], self.folder / f"{r[0]}.png") for r in rows]

    def add(self, page_key: str, title: str, png: bytes) -> Snip:
        snip = Snip(uuid.uuid4().hex, page_key, title, False, time.time(), Path())
        snip.path = self.folder / f"{snip.id}.png"
        self.folder.mkdir(exist_ok=True)
        snip.path.write_bytes(png)  # 先寫檔再寫資料庫：中途出錯頂多多一個沒人用的檔，不會有打不開的項目
        with self._lock:
            self._db.execute("INSERT INTO snips(id, book_id, page_key, title, done, created_at) VALUES (?,?,?,?,0,?)",
                             (snip.id, self.book_id, page_key, title, snip.created_at))
        return snip

    def set_done(self, snip_id: str, done: bool) -> None:
        with self._lock:
            self._db.execute("UPDATE snips SET done=? WHERE id=?", (int(done), snip_id))

    def delete(self, snip: Snip) -> None:
        with self._lock:
            self._db.execute("DELETE FROM snips WHERE id=?", (snip.id,))
        snip.path.unlink(missing_ok=True)
