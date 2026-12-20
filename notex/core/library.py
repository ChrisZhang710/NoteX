"""書庫：SQLite 資料庫 + 每本書一個資料夾。

這個模組不 import Qt，也不開 PDF；純資料與檔案操作，方便測試。
需要 PDF 資訊（頁數、封面）的部分由 notex/core/importer.py 經渲染行程取得後再寫回來。

資料夾結構（見 docs/ARCHITECTURE.md）：
    <書庫>/library.db
    <書庫>/books/<id>/original.pdf（或 .epub）  匯入時複製，之後不再改寫
    <書庫>/books/<id>/cover.png                  目前封面（不論自動或自訂，最後都畫成這張）
    <書庫>/trash/<時間>_<id>/                     刪除的書先搬到這裡，不直接永久刪除

執行緒：同一個 Library 可以被主執行緒與匯入執行緒同時使用（內部有鎖）。
資料庫版本記在 PRAGMA user_version；改 schema 時加一個 _migrate_<n> 並把 SCHEMA_VERSION 加一。
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from ..i18n import tr
from ..paths import default_library_dir

SCHEMA_VERSION = 11
SUPPORTED_SUFFIXES = (".pdf", ".epub")
DEFAULT_SHELF = "我的書櫃"   # 存在資料庫裡的名稱，永遠是中文；顯示時用 display_shelf()
COLORS = ("yellow", "blue", "green", "red", "purple")  # 書本顏色標籤（books.color），空字串 = 沒有
ORDERS = ("recent", "title", "added")
SHELF_NAME_MAX = 40


def display_shelf(name: str) -> str:
    """書架名稱的顯示文字：預設書架跟著介面語言，使用者自己取的名字照原樣。"""
    return tr("我的書櫃") if name == DEFAULT_SHELF else name


_SCHEMA_V1 = """
CREATE TABLE books(
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    author          TEXT NOT NULL DEFAULT '',
    shelf           TEXT NOT NULL DEFAULT '我的書櫃',
    file_name       TEXT NOT NULL,          -- books/<id>/ 底下的原檔名，例如 original.pdf
    source_path     TEXT NOT NULL DEFAULT '',-- 從哪裡匯入（只做紀錄）
    file_size       INTEGER NOT NULL DEFAULT 0,
    sha1            TEXT NOT NULL DEFAULT '',-- 用來偵測重複匯入
    page_count      INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'importing',  -- importing / ready / error
    error           TEXT NOT NULL DEFAULT '',
    added_at        REAL NOT NULL,
    last_opened_at  REAL,
    last_page_key   TEXT,                   -- 上次讀到哪一頁（pages.page_key）
    zoom            REAL,
    progress        REAL NOT NULL DEFAULT 0,-- 0–1，書脊進度條用
    page_offset     INTEGER NOT NULL DEFAULT 0, -- PDF 沒有頁碼標籤時，印刷頁碼 = 實體頁序 + 1 - page_offset
    cover_kind      TEXT NOT NULL DEFAULT 'auto', -- auto / page / image / cloth
    cover_meta      TEXT NOT NULL DEFAULT '{}',   -- JSON：page 的頁序、cloth 的顏色等，重新編輯封面時用
    cover_rev       INTEGER NOT NULL DEFAULT 0    -- 封面每換一次加一，介面拿來判斷快取是否過期
);
CREATE TABLE pages(
    book_id     TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_key    TEXT NOT NULL,      -- 原書頁 'p<index>'；插入的方格紙頁用 uuid（M3）
    ord         REAL NOT NULL,      -- 閱讀順序；REAL 方便在兩頁之間插入（取中間值）
    kind        TEXT NOT NULL,      -- pdf / grid / blank
    source_page INTEGER,            -- kind=pdf 時對應原檔第幾頁（0 起算）
    PRIMARY KEY(book_id, page_key)
);
CREATE INDEX pages_order ON pages(book_id, ord);
"""

# v4（M4）：計算紙的儲存格。page_key = 建立時正在看的那一頁（點格子旁的頁碼可跳回去）。
_SCHEMA_V4 = """
CREATE TABLE cells(
    id         TEXT PRIMARY KEY,
    book_id    TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_key   TEXT NOT NULL DEFAULT '',
    ord        REAL NOT NULL,            -- 在計算紙上的順序
    kind       TEXT NOT NULL,            -- python / latex（純筆記：文字＋公式）
    source     TEXT NOT NULL DEFAULT '',
    output     TEXT NOT NULL DEFAULT '', -- 上次執行結果（JSON，格式同 mathx.kernel.ExecResult.outputs）
    status     TEXT NOT NULL DEFAULT '', -- ok / error / aborted / timeout，空字串 = 沒執行過
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX cells_order ON cells(book_id, ord);
"""

# v5（M4）：介面設定（計算紙寬度、紙張樣式……），跟著書庫走。value 是 JSON。
_SCHEMA_V5 = """
CREATE TABLE settings(
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# v6（v1 錯題本）：截圖清單，圖檔在書的資料夾 snips/<id>.png
_SCHEMA_V6 = """
CREATE TABLE snips(
    id         TEXT PRIMARY KEY,
    book_id    TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_key   TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '',
    done       INTEGER NOT NULL DEFAULT 0,  -- 已複習
    created_at REAL NOT NULL
);
CREATE INDEX snips_book ON snips(book_id, created_at);
"""

# v7（v1 頁邊延伸）：原書頁右側／下方多加出來的空白計算區，單位 point
_SCHEMA_V7 = """
ALTER TABLE pages ADD COLUMN ext_right REAL NOT NULL DEFAULT 0;
ALTER TABLE pages ADD COLUMN ext_bottom REAL NOT NULL DEFAULT 0;
"""

# v8：便利貼手寫
_SCHEMA_V8 = """
ALTER TABLE notes ADD COLUMN ink TEXT NOT NULL DEFAULT '';
"""

# v9：手寫辨識的修正記憶（mathx/ocr_memory.py）。整個書庫共用，不屬於某本書
_SCHEMA_V9 = """
CREATE TABLE ocr_memory(
    created_at REAL NOT NULL,
    vector     BLOB,                        -- 模型對這張圖的特徵（float16 × 384），沒有就 NULL
    top        TEXT NOT NULL DEFAULT '',    -- 模型原本的第一名
    tex        TEXT NOT NULL,               -- 使用者最後用的
    png        BLOB,                        -- 辨識的圖（之後拿使用者自己的字微調用）
    ink        TEXT NOT NULL DEFAULT ''     -- 筆跡 JSON（有的話）
);
CREATE INDEX ocr_memory_time ON ocr_memory(created_at);
"""

# v10：書本顏色標籤；書櫃自己一張表，才能先建好空的書櫃（「生物」「論文」）再把書放進去
_SCHEMA_V10 = """
ALTER TABLE books ADD COLUMN color TEXT NOT NULL DEFAULT '';
CREATE TABLE shelves(
    name       TEXT PRIMARY KEY,
    created_at REAL NOT NULL
);
INSERT OR IGNORE INTO shelves(name, created_at)
    SELECT shelf, MIN(added_at) FROM books WHERE shelf != '我的書櫃' GROUP BY shelf;
"""

# v11：手寫轉文字的結果（notex/inkocr.py），讓手寫筆記也搜尋得到。sig 是這頁鋼筆筆跡的指紋，不一樣就要重認
_SCHEMA_V11 = """
CREATE TABLE ink_text(
    book_id    TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_key   TEXT NOT NULL,
    sig        TEXT NOT NULL,
    words      TEXT NOT NULL,     -- JSON [{"t": [候選字…], "b": [x0,y0,x1,y1], "l": 行}]（頁面 point）
    updated_at REAL NOT NULL,
    PRIMARY KEY(book_id, page_key)
);
"""

_SCHEMA_V2 = """
CREATE TABLE bookmarks(
    book_id    TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_key   TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '',  -- 預設是「第 237 頁」，之後可讓使用者改
    created_at REAL NOT NULL,
    PRIMARY KEY(book_id, page_key)
);
"""


# v3（M3）：劃記。座標一律是 PDF point（頁面左上為原點、y 向下）。
_SCHEMA_V3 = """
CREATE TABLE strokes(
    id         TEXT PRIMARY KEY,
    book_id    TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_key   TEXT NOT NULL,
    tool       TEXT NOT NULL,            -- pen / highlighter
    color      TEXT NOT NULL,            -- #RRGGBB
    width      REAL NOT NULL,            -- 筆寬（point）
    points     BLOB NOT NULL,            -- float32 little-endian 的 x,y 交錯（壓感之後用新欄位加）
    x0 REAL NOT NULL, y0 REAL NOT NULL, x1 REAL NOT NULL, y1 REAL NOT NULL,  -- 外框，橡皮擦命中先比這個
    created_at REAL NOT NULL
);
CREATE INDEX strokes_page ON strokes(book_id, page_key);
CREATE TABLE notes(
    id         TEXT PRIMARY KEY,
    book_id    TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_key   TEXT NOT NULL,
    kind       TEXT NOT NULL,            -- sticky（可收合便利貼）/ textbox（直接寫在頁面上的文字）
    x REAL NOT NULL, y REAL NOT NULL,    -- 便利貼：註解的位置（虛線連到這裡）；文字方塊：左上角
    w REAL NOT NULL DEFAULT 0,           -- 文字方塊寬度（point，0 = 自動）
    body       TEXT NOT NULL DEFAULT '', -- 原始文字，可含 $…$ / $$…$$；便利貼標題 = 第一行
    color      TEXT NOT NULL DEFAULT '#FFE680',
    edge       TEXT NOT NULL DEFAULT 'right',  -- 便利貼標籤貼在哪一側頁緣
    pinned     INTEGER NOT NULL DEFAULT 0,      -- 便利貼釘選為展開
    font_pt    REAL NOT NULL DEFAULT 11,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX notes_page ON notes(book_id, page_key);
"""


class LibraryError(Exception):
    pass


class DuplicateBookError(LibraryError):
    """同一個檔案（內容相同）已經在書庫裡。book 是已存在的那本。"""

    def __init__(self, book: "Book"):
        super().__init__(tr("「{title}」已經在書櫃裡", title=book.title))
        self.book = book


@dataclass(frozen=True)
class PageEntry:
    key: str                  # 'p<原書頁序>' 或插入頁的 'g<uuid>'
    kind: str                 # pdf / grid / blank
    source_page: int | None   # kind=pdf 時是原檔第幾頁（0 起算）
    ord: float
    ext_right: float = 0.0    # 頁邊延伸（point）：原書內容不動，往右／往下加出空白
    ext_bottom: float = 0.0


@dataclass
class Book:
    id: str
    title: str
    author: str
    shelf: str
    file_name: str
    source_path: str
    file_size: int
    sha1: str
    page_count: int
    status: str
    error: str
    added_at: float
    last_opened_at: float | None
    last_page_key: str | None
    zoom: float | None
    progress: float
    page_offset: int
    cover_kind: str
    cover_meta: dict = field(default_factory=dict)
    cover_rev: int = 0
    color: str = ""           # COLORS 之一或空字串
    # 以下由 Library 填入，不在資料表裡
    folder: Path = field(default=Path(), repr=False)

    @property
    def file_path(self) -> Path:
        return self.folder / self.file_name

    @property
    def cover_path(self) -> Path:
        return self.folder / "cover.png"

    @property
    def is_new(self) -> bool:
        """還沒打開過（書櫃上顯示「新」緞帶）。"""
        return self.last_opened_at is None


class Library:
    def __init__(self, root: Path | str | None = None):
        self.root = Path(root) if root else default_library_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "books").mkdir(exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.root / "library.db", check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        try:
            self._migrate()
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- schema ---------------------------------------------------------
    def _migrate(self) -> None:
        with self._lock:
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise LibraryError(tr("書庫是較新版本的 NoteX 建立的（版本 {version}），請更新程式", version=version))
            if version < 1:
                self._db.executescript("BEGIN;" + _SCHEMA_V1 + "PRAGMA user_version=1; COMMIT;")
            if version < 2:
                self._db.executescript("BEGIN;" + _SCHEMA_V2 + "PRAGMA user_version=2; COMMIT;")
            if version < 3:
                self._db.executescript("BEGIN;" + _SCHEMA_V3 + "PRAGMA user_version=3; COMMIT;")
            if version < 4:
                self._db.executescript("BEGIN;" + _SCHEMA_V4 + "PRAGMA user_version=4; COMMIT;")
            if version < 5:
                self._db.executescript("BEGIN;" + _SCHEMA_V5 + "PRAGMA user_version=5; COMMIT;")
            if version < 6:
                self._db.executescript("BEGIN;" + _SCHEMA_V6 + "PRAGMA user_version=6; COMMIT;")
            if version < 7:
                self._db.executescript("BEGIN;" + _SCHEMA_V7 + "PRAGMA user_version=7; COMMIT;")
            if version < 8:  # 便利貼手寫（notes.ink：JSON 筆跡）
                self._db.executescript("BEGIN;" + _SCHEMA_V8 + "PRAGMA user_version=8; COMMIT;")
            if version < 9:  # 手寫辨識的修正記憶
                self._db.executescript("BEGIN;" + _SCHEMA_V9 + "PRAGMA user_version=9; COMMIT;")
            if version < 10:  # 顏色標籤、書櫃表
                self._db.executescript("BEGIN;" + _SCHEMA_V10 + "PRAGMA user_version=10; COMMIT;")
            if version < 11:  # 手寫轉文字（搜尋手寫）
                self._db.executescript("BEGIN;" + _SCHEMA_V11 + "PRAGMA user_version=11; COMMIT;")
            # 之後：if version < 12: ...（每一版只加東西，不改舊資料表，舊書庫才能直接升級）

    # ---- 手寫轉文字（搜尋手寫用）------------------------------------------------
    def ink_texts(self, book_id: str) -> dict[str, tuple[str, list]]:
        """這本書每頁認過的手寫：{page_key: (筆跡指紋, 詞)}。"""
        with self._lock:
            rows = self._db.execute("SELECT page_key, sig, words FROM ink_text WHERE book_id=?", (book_id,)).fetchall()
        out = {}
        for key, sig, words in rows:
            try:
                out[key] = (sig, json.loads(words))
            except ValueError:
                continue
        return out

    def set_ink_text(self, book_id: str, page_key: str, sig: str, words: list) -> None:
        with self._lock:
            self._db.execute("INSERT INTO ink_text(book_id, page_key, sig, words, updated_at) VALUES (?,?,?,?,?) "
                             "ON CONFLICT(book_id, page_key) DO UPDATE SET sig=excluded.sig, words=excluded.words, "
                             "updated_at=excluded.updated_at",
                             (book_id, page_key, sig, json.dumps(words, ensure_ascii=False), time.time()))

    def delete_ink_text(self, book_id: str, page_key: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM ink_text WHERE book_id=? AND page_key=?", (book_id, page_key))

    # ---- 介面設定 ---------------------------------------------------------
    def setting(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row[0])
        except ValueError:
            return default

    def set_setting(self, key: str, value) -> None:
        with self._lock:
            self._db.execute("INSERT INTO settings(key, value) VALUES (?,?) "
                             "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             (key, json.dumps(value, ensure_ascii=False)))

    # ---- 查詢 -----------------------------------------------------------
    def _book(self, row: sqlite3.Row) -> Book:
        data = dict(row)
        data["cover_meta"] = json.loads(data.get("cover_meta") or "{}")
        return Book(**data, folder=self.root / "books" / data["id"])

    def get(self, book_id: str) -> Book:
        with self._lock:
            row = self._db.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if row is None:
            raise LibraryError(f"找不到書 {book_id}")
        return self._book(row)

    def books(self, shelf: str | None = None, order: str = "recent", descending: bool | None = None,
              colors=None) -> list[Book]:
        """shelf=None：全部書櫃。order：recent（最後開啟，沒開過的用加入時間）、title、added。

        descending=None 用各自的習慣方向：日期新的在前、書名 A→Z。colors：只要這些顏色標籤的書（空的 = 不篩）。
        書名用「自然排序」：第 2 冊排在第 10 冊前面。
        """
        if order not in ORDERS:
            raise LibraryError(f"未知的排序 {order}")
        sql = "SELECT * FROM books"
        args: list = []
        where = []
        if shelf is not None:
            where.append("shelf=?")
            args.append(shelf)
        if colors:
            where.append(f"color IN ({','.join('?' * len(colors))})")
            args.extend(colors)
        if where:
            sql += " WHERE " + " AND ".join(where)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        out = [self._book(r) for r in rows]
        if descending is None:
            descending = order != "title"
        if order == "title":
            out.sort(key=lambda b: (natural_key(b.title), b.added_at), reverse=descending)
        else:
            out.sort(key=lambda b: ((b.last_opened_at or b.added_at) if order == "recent" else b.added_at, b.title),
                     reverse=descending)
        return out

    def shelves(self) -> list[str]:
        """預設書櫃在最前面，其他照建立的先後；書裡出現但表裡沒有的（舊打包檔帶來的）接在最後。"""
        with self._lock:
            listed = [r[0] for r in self._db.execute("SELECT name FROM shelves ORDER BY created_at, rowid")]
            used = [r[0] for r in self._db.execute("SELECT DISTINCT shelf FROM books ORDER BY shelf")]
        names = [DEFAULT_SHELF, *listed, *(n for n in used if n not in listed)]
        return list(dict.fromkeys(names))

    def shelf_counts(self) -> dict[str, int]:
        with self._lock:
            return {r[0]: r[1] for r in self._db.execute("SELECT shelf, COUNT(*) FROM books GROUP BY shelf")}

    def _clean_shelf_name(self, name: str) -> str:
        name = " ".join((name or "").split())
        if not name:
            raise LibraryError(tr("書櫃名稱不能是空的"))
        if len(name) > SHELF_NAME_MAX:
            raise LibraryError(tr("書櫃名稱最多 {n} 個字", n=SHELF_NAME_MAX))
        return name

    def _ensure_shelf(self, name: str) -> None:
        if name != DEFAULT_SHELF:
            with self._lock:
                self._db.execute("INSERT OR IGNORE INTO shelves(name, created_at) VALUES (?,?)", (name, time.time()))

    def add_shelf(self, name: str) -> str:
        """新增一個空書櫃，回傳整理過的名稱（去掉多餘空白）。名稱重複丟 LibraryError。"""
        name = self._clean_shelf_name(name)
        if name in self.shelves() or name == display_shelf(DEFAULT_SHELF):
            raise LibraryError(tr("已經有「{name}」這個書櫃", name=name))
        self._ensure_shelf(name)
        return name

    def rename_shelf(self, old: str, new: str) -> str:
        """書櫃改名，裡面的書跟著過去。預設書櫃不能改名。"""
        new = self._clean_shelf_name(new)
        if old == DEFAULT_SHELF:
            raise LibraryError(tr("預設書櫃不能改名"))
        if new == old:
            return new
        if new in self.shelves() or new == display_shelf(DEFAULT_SHELF):
            raise LibraryError(tr("已經有「{name}」這個書櫃", name=new))
        with self._lock:
            self._db.execute("BEGIN")
            try:
                created = self._db.execute("SELECT created_at FROM shelves WHERE name=?", (old,)).fetchone()
                self._db.execute("DELETE FROM shelves WHERE name=?", (old,))
                self._db.execute("INSERT INTO shelves(name, created_at) VALUES (?,?)",
                                 (new, created[0] if created else time.time()))
                self._db.execute("UPDATE books SET shelf=? WHERE shelf=?", (new, old))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return new

    def delete_shelf(self, name: str) -> int:
        """刪掉書櫃；裡面的書搬回預設書櫃（不刪書）。回傳搬了幾本。"""
        if name == DEFAULT_SHELF:
            raise LibraryError(tr("預設書櫃不能刪除"))
        with self._lock:
            self._db.execute("BEGIN")
            try:
                moved = self._db.execute("UPDATE books SET shelf=? WHERE shelf=?", (DEFAULT_SHELF, name)).rowcount
                self._db.execute("DELETE FROM shelves WHERE name=?", (name,))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return moved

    def find_by_sha1(self, sha1: str) -> Book | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM books WHERE sha1=? AND status!='error'", (sha1,)).fetchone()
        return self._book(row) if row else None

    def page_keys(self, book_id: str) -> list[str]:
        with self._lock:
            rows = self._db.execute("SELECT page_key FROM pages WHERE book_id=? ORDER BY ord", (book_id,)).fetchall()
        return [r[0] for r in rows]

    def pages(self, book_id: str) -> list[PageEntry]:
        """閱讀順序的全部頁面（原書頁＋插入的方格紙頁）。"""
        with self._lock:
            rows = self._db.execute("SELECT page_key, kind, source_page, ord, ext_right, ext_bottom FROM pages "
                                    "WHERE book_id=? ORDER BY ord", (book_id,)).fetchall()
        return [PageEntry(*r) for r in rows]

    def extend_page(self, book_id: str, page_key: str, right: float, bottom: float) -> None:
        """設定頁邊延伸；0 = 沒有。只用在原書頁（方格紙頁本來就整張空白）。"""
        with self._lock:
            self._db.execute("UPDATE pages SET ext_right=?, ext_bottom=? WHERE book_id=? AND page_key=? AND kind='pdf'",
                             (max(0.0, right), max(0.0, bottom), book_id, page_key))

    def insert_page(self, book_id: str, after_key: str, kind: str = "grid") -> PageEntry:
        """在 after_key 那頁後面插入一張方格紙頁（ord 取前後兩頁的中間值，不必重排）。"""
        if kind not in ("grid", "blank"):
            raise ValueError(kind)
        with self._lock:
            row = self._db.execute("SELECT ord FROM pages WHERE book_id=? AND page_key=?",
                                   (book_id, after_key)).fetchone()
            if row is None:
                raise LibraryError(tr("找不到頁面 {key}", key=after_key))
            nxt = self._db.execute("SELECT MIN(ord) FROM pages WHERE book_id=? AND ord>?",
                                   (book_id, row[0])).fetchone()[0]
            ord_ = (row[0] + nxt) / 2 if nxt is not None else row[0] + 1
            key = "g" + uuid.uuid4().hex[:10]
            self._db.execute("INSERT INTO pages(book_id, page_key, ord, kind, source_page) VALUES (?,?,?,?,NULL)",
                             (book_id, key, ord_, kind))
        return PageEntry(key, kind, None, ord_)

    def delete_page(self, book_id: str, page_key: str) -> None:
        """刪除插入的頁（連同上面的劃記、便利貼、書籤）。原書頁不能刪。"""
        with self._lock:
            row = self._db.execute("SELECT kind FROM pages WHERE book_id=? AND page_key=?",
                                   (book_id, page_key)).fetchone()
            if row is None:
                return
            if row[0] == "pdf":
                raise LibraryError(tr("原書的頁面不能刪除"))
            for table in ("pages", "strokes", "notes", "bookmarks", "ink_text"):
                self._db.execute(f"DELETE FROM {table} WHERE book_id=? AND page_key=?", (book_id, page_key))

    # ---- 匯入 -----------------------------------------------------------
    def add_file(self, src: Path | str, shelf: str = DEFAULT_SHELF) -> Book:
        """把檔案複製進書庫，建立狀態為 importing 的書。檔案大時很慢，請在背景執行緒呼叫。

        重複（內容相同）時丟 DuplicateBookError。頁數與封面由 finish_import 補上。
        """
        src = Path(src)
        suffix = src.suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            raise LibraryError(tr("不支援的檔案類型：{suffix}（目前支援 PDF、EPUB）", suffix=src.suffix))
        if not src.is_file():
            raise LibraryError(tr("找不到檔案：{path}", path=src))
        book_id = uuid.uuid4().hex
        folder = self.root / "books" / book_id
        folder.mkdir(parents=True)
        dest = folder / f"original{suffix}"
        sha = hashlib.sha1()
        try:
            with open(src, "rb") as fin, open(dest, "wb") as fout:
                while chunk := fin.read(1 << 20):
                    sha.update(chunk)
                    fout.write(chunk)
            digest = sha.hexdigest()
            existing = self.find_by_sha1(digest)
            if existing is not None:
                raise DuplicateBookError(existing)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        self._ensure_shelf(shelf)
        with self._lock:
            self._db.execute(
                "INSERT INTO books(id, title, shelf, file_name, source_path, file_size, sha1, added_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (book_id, src.stem, shelf, dest.name, str(src), dest.stat().st_size, digest, time.time()),
            )
        return self.get(book_id)

    def finish_import(self, book_id: str, page_count: int, title: str = "", author: str = "") -> Book:
        """渲染行程讀完檔案後呼叫：建立 pages、填頁數，標成 ready。

        PDF 內建的書名常是亂碼或空的（例如 "Microsoft Word - ch1.docx"），只有看起來合理才採用。
        """
        with self._lock:
            book = self.get(book_id)
            new_title = title if _plausible_title(title) else book.title
            self._db.execute("BEGIN")
            try:
                self._db.execute("DELETE FROM pages WHERE book_id=? AND kind='pdf'", (book_id,))
                self._db.executemany(
                    "INSERT INTO pages(book_id, page_key, ord, kind, source_page) VALUES (?,?,?,?,?)",
                    [(book_id, f"p{i}", float(i), "pdf", i) for i in range(page_count)],
                )
                self._db.execute(
                    "UPDATE books SET page_count=?, title=?, author=?, status='ready', error='' WHERE id=?",
                    (page_count, new_title, author.strip()[:80], book_id),
                )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return self.get(book_id)

    def mark_failed(self, book_id: str, error: str) -> None:
        self._update(book_id, status="error", error=error[:500])

    # ---- 修改 -----------------------------------------------------------
    def _update(self, book_id: str, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            cur = self._db.execute(f"UPDATE books SET {cols} WHERE id=?", (*fields.values(), book_id))
        if cur.rowcount == 0:
            raise LibraryError(f"找不到書 {book_id}")

    def rename(self, book_id: str, title: str) -> None:
        title = title.strip()
        if not title:
            raise LibraryError(tr("書名不能是空的"))
        self._update(book_id, title=title)

    def set_author(self, book_id: str, author: str) -> None:
        self._update(book_id, author=author.strip())

    def move_to_shelf(self, book_id: str, shelf: str) -> None:
        shelf = " ".join(shelf.split()) or DEFAULT_SHELF
        self._ensure_shelf(shelf)
        self._update(book_id, shelf=shelf)

    def set_color(self, book_id: str, color: str) -> None:
        """書本顏色標籤：COLORS 之一，空字串 = 拿掉。"""
        if color and color not in COLORS:
            raise LibraryError(f"未知的顏色 {color}")
        self._update(book_id, color=color)

    def set_page_offset(self, book_id: str, offset: int) -> None:
        self._update(book_id, page_offset=int(offset))

    def cover_changed(self, book_id: str, kind: str, meta: dict | None = None) -> None:
        """封面圖（cover.png）已經寫好之後呼叫：記錄封面種類並讓介面快取失效。"""
        if kind not in ("auto", "page", "image", "cloth"):
            raise LibraryError(tr("未知的封面種類 {kind}", kind=kind))
        with self._lock:
            self._db.execute(
                "UPDATE books SET cover_kind=?, cover_meta=?, cover_rev=cover_rev+1 WHERE id=?",
                (kind, json.dumps(meta or {}, ensure_ascii=False), book_id),
            )

    def record_reading(self, book_id: str, page_key: str, progress: float, zoom: float | None = None) -> None:
        """閱讀器關書或翻頁停下時呼叫：記住位置、進度，並更新「最近閱讀」。"""
        fields = dict(last_page_key=page_key, progress=max(0.0, min(1.0, progress)), last_opened_at=time.time())
        if zoom is not None:
            fields["zoom"] = zoom
        self._update(book_id, **fields)

    def mark_opened(self, book_id: str) -> None:
        self._update(book_id, last_opened_at=time.time())

    # ---- 書籤 -----------------------------------------------------------
    def bookmarks(self, book_id: str) -> list[tuple[str, str]]:
        """[(page_key, title)]，依頁面閱讀順序排列。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT b.page_key, b.title FROM bookmarks b LEFT JOIN pages p "
                "ON p.book_id=b.book_id AND p.page_key=b.page_key WHERE b.book_id=? ORDER BY p.ord",
                (book_id,)).fetchall()
        return [(r[0], r[1]) for r in rows]

    def toggle_bookmark(self, book_id: str, page_key: str, title: str = "") -> bool:
        """有就移除、沒有就加上；回傳現在是否有書籤。"""
        with self._lock:
            cur = self._db.execute("DELETE FROM bookmarks WHERE book_id=? AND page_key=?", (book_id, page_key))
            if cur.rowcount:
                return False
            self._db.execute("INSERT INTO bookmarks(book_id, page_key, title, created_at) VALUES (?,?,?,?)",
                             (book_id, page_key, title, time.time()))
            return True

    def delete(self, book_id: str) -> Path:
        """把書移到書庫的 trash/ 資料夾（不永久刪除），並從資料庫移除。回傳 trash 裡的位置。

        劃記、便利貼、書籤、插入頁、計算紙一起存成 trash 裡的 notex-data.json，restore() 可以整本救回。
        """
        book = self.get(book_id)
        dest = self.root / "trash" / f"{time.strftime('%Y%m%d-%H%M%S')}_{book_id}"
        data = json.dumps(self.dump_book(book_id), ensure_ascii=False)
        if book.folder.exists():
            dest.parent.mkdir(exist_ok=True)
            shutil.move(str(book.folder), dest)
        else:
            dest.mkdir(parents=True)
        (dest / "title.txt").write_text(book.title, encoding="utf-8")  # 用檔案總管看時認得出是哪本
        (dest / "notex-data.json").write_text(data, encoding="utf-8")
        with self._lock:
            self._db.execute("DELETE FROM books WHERE id=?", (book_id,))
        return dest

    _BOOK_TABLES = ("pages", "bookmarks", "strokes", "notes", "cells", "snips", "ink_text")

    def dump_book(self, book_id: str) -> dict:
        """一本書在資料庫裡的全部內容（bytes 以 {"b64": …} 表示）。"""
        def plain(row) -> dict:
            return {k: {"b64": base64.b64encode(v).decode()} if isinstance(v, bytes) else v
                    for k, v in dict(row).items()}

        with self._lock:
            out = {"schema": SCHEMA_VERSION,
                   "books": [plain(self._db.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone())]}
            for table in self._BOOK_TABLES:
                rows = self._db.execute(f"SELECT * FROM {table} WHERE book_id=?", (book_id,)).fetchall()
                out[table] = [plain(r) for r in rows]
        return out

    def trashed(self) -> list[tuple[Path, str]]:
        """trash 裡可以還原的書：[(資料夾, 書名)]，最近刪的在前。"""
        folders = sorted((self.root / "trash").glob("*/notex-data.json"), reverse=True)
        return [(f.parent, (f.parent / "title.txt").read_text(encoding="utf-8")) for f in folders]

    def restore(self, folder: Path, sha1: str | None = None) -> Book:
        """把 trash 裡的一本書（或解開的打包檔）連同劃記、計算紙放回書櫃。

        資料可能來自別人給的打包檔：會變成路徑的欄位要檢查，每一列都強制掛在這本書底下。sha1：原檔實際的雜湊。
        """
        data = json.loads((folder / "notex-data.json").read_text(encoding="utf-8"))
        book = data["books"][0]
        ids = [book["id"], *(s["id"] for s in data.get("snips", []))]
        if not all(re.fullmatch(r"[0-9a-f]{32}", str(i)) for i in ids) \
                or book["file_name"] not in {f"original{s}" for s in SUPPORTED_SUFFIXES} \
                or (sha1 is not None and sha1 != book["sha1"]):
            raise LibraryError(tr("書本資料不正確，無法還原"))
        existing = self.find_by_sha1(book["sha1"])
        if existing is not None:
            raise DuplicateBookError(existing)
        home = self.root / "books" / book["id"]
        if home.exists():
            raise LibraryError(tr("書庫裡已經有同一個編號的書"))
        shutil.move(str(folder), home)
        with self._lock:
            self._db.execute("BEGIN")
            try:
                for table in ("books", *self._BOOK_TABLES):
                    known = {r[1] for r in self._db.execute(f"PRAGMA table_info({table})")}
                    for row in data.get(table, []):
                        if table != "books":
                            row["book_id"] = book["id"]
                        row = {k: base64.b64decode(v["b64"]) if isinstance(v, dict) else v
                               for k, v in row.items() if k in known}
                        self._db.execute(f"INSERT INTO {table}({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                                         tuple(row.values()))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                shutil.move(str(home), folder)  # 資料庫沒成功，檔案也放回去
                raise
        (home / "notex-data.json").unlink()
        (home / "title.txt").unlink()
        restored = self.get(book["id"])
        self._ensure_shelf(restored.shelf)  # 書櫃之前被刪了也會回來，排在最後
        return restored


def natural_key(text: str) -> list:
    """自然排序用的鍵：數字照大小比（第 2 冊 < 第 10 冊），英文不分大小寫。"""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.casefold())
            for part in re.split(r"(\d+)", text) if part]


def _plausible_title(title: str) -> bool:
    t = (title or "").strip()
    if len(t) < 2 or len(t) > 120:
        return False
    lowered = t.lower()
    junk = ("microsoft word", ".doc", ".pdf", ".tex", "untitled", "無標題", "document")
    return not any(j in lowered for j in junk)
