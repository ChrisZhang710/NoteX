"""書本打包檔（.notex）：一個 zip，內含原檔、封面、錯題本圖片與這本書的全部筆記，換電腦或分享時用。不 import Qt。

內容就是「移除的書」在 trash/ 裡的樣子（Library.delete 產生的格式），匯入＝解開後走 Library.restore。
打包檔可能是別人給的，所以匯入時只解開認得的檔名，資料由 restore 檢查；計算紙的程式碼只會顯示，不會自動執行。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
import zipfile
from pathlib import Path

from ..i18n import tr
from .library import Book, Library, LibraryError

SUFFIX = ".notex"
_ALLOWED = re.compile(r"original\.(pdf|epub)|cover\.png|title\.txt|notex-data\.json|snips/[0-9a-f]{32}\.png")


def export_bundle(library: Library, book_id: str, dest: Path) -> None:
    book = library.get(book_id)
    data = library.dump_book(book_id)
    data["books"][0]["source_path"] = ""  # 原本的檔案路徑含使用者名稱，分享出去沒有意義
    tmp = dest.with_name(dest.name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            z.writestr("notex-data.json", json.dumps(data, ensure_ascii=False))
            z.writestr("title.txt", book.title)
            for f in sorted(book.folder.rglob("*")):
                name = f.relative_to(book.folder).as_posix()
                if f.is_file() and _ALLOWED.fullmatch(name):
                    z.write(f, name)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def import_bundle(library: Library, path: Path) -> Book:
    """失敗時丟例外（LibraryError 的訊息可以直接給使用者看），書庫不會留下半本書。"""
    folder = library.root / f"_unpack_{uuid.uuid4().hex[:8]}"
    try:
        with zipfile.ZipFile(path) as z:
            items = [i for i in z.infolist() if _ALLOWED.fullmatch(i.filename)]
            if not {"notex-data.json", "title.txt"} <= {i.filename for i in items}:
                raise LibraryError(tr("這不是 NoteX 的打包檔"))
            if sum(i.file_size for i in items) > shutil.disk_usage(library.root).free * 0.9:
                raise LibraryError(tr("磁碟空間不足"))
            (folder / "snips").mkdir(parents=True)
            for i in items:
                with z.open(i) as src, open(folder / i.filename, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
        original = next((f for f in folder.glob("original.*")), None)
        if original is None:
            raise LibraryError(tr("打包檔裡沒有書的原檔"))
        with open(original, "rb") as f:
            sha1 = hashlib.file_digest(f, "sha1").hexdigest()
        return library.restore(folder, sha1=sha1)
    except (zipfile.BadZipFile, json.JSONDecodeError, KeyError, TypeError, IndexError) as exc:
        raise LibraryError(tr("打包檔損毀，無法讀取")) from exc
    finally:
        shutil.rmtree(folder, ignore_errors=True)
