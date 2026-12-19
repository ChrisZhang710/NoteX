"""匯入書本：複製檔案 → 經渲染行程讀頁數與書名 → 渲染第一頁當封面。

全部在一條背景執行緒依序處理（一次一本，避免同時複製多個大檔把硬碟塞滿）。
主執行緒只收 signal，不會被卡住。也提供 render_page_cover()，封面編輯器「指定書中某頁」會用到。

signal：
    started(book_id)              檔案複製完、書已出現在書庫（狀態 importing），書櫃可以先放一本空白書
    finished(book_id)             封面與頁數都好了
    failed(path, message)         失敗（含重複匯入；重複時 message 會說明是哪本）
    duplicate(path, book_id)      重複匯入，另外發這個，書櫃可以把已存在的那本閃一下
"""

from __future__ import annotations

import queue
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage

from ..i18n import tr
from ..render.client import RenderClient
from . import bundle
from .library import SUPPORTED_SUFFIXES, Book, DuplicateBookError, Library

COVER_HEIGHT_PX = 720  # 自動封面的高度；書櫃上最大約 260 px × 2（高 DPI），留點餘裕給封面編輯器


def render_page_image(client: RenderClient, path: Path | str, page: int, height_px: int = COVER_HEIGHT_PX,
                      timeout: float = 120) -> QImage:
    """同步渲染某一頁成指定高度的圖。會阻塞，請在背景執行緒呼叫。"""
    fut = client.open(path)
    info = fut.result(timeout=timeout)
    try:
        page = max(0, min(page, info["page_count"] - 1))
        _, h_pt = info["sizes"][page]
        return client.render(info["doc"], page, height_px / max(h_pt, 1.0)).result(timeout=timeout).image
    finally:
        client.close_doc(info["doc"])


def save_cover(book: Book, image: QImage) -> None:
    """封面一律存成 PNG；太大的圖先縮小（使用者選的照片可能很大）。"""
    if image.height() > COVER_HEIGHT_PX * 2:
        image = image.scaledToHeight(COVER_HEIGHT_PX * 2, Qt.TransformationMode.SmoothTransformation)
    tmp = book.cover_path.with_suffix(".tmp.png")
    if not image.save(str(tmp), "PNG"):
        raise OSError(tr("無法寫入封面 {path}", path=book.cover_path))
    tmp.replace(book.cover_path)


class BookImporter(QObject):
    started = Signal(str)
    finished = Signal(str)
    failed = Signal(str, str)
    duplicate = Signal(str, str)
    idle = Signal()  # 佇列清空

    def __init__(self, library: Library, client: RenderClient, parent: QObject | None = None):
        super().__init__(parent)
        self.library = library
        self.client = client
        self._queue: queue.Queue = queue.Queue()
        self._busy = 0
        self._busy_lock = threading.Lock()  # 主執行緒加、匯入執行緒減
        self._thread = threading.Thread(target=self._loop, name="notex-importer", daemon=True)
        self._thread.start()

    def import_files(self, paths, shelf: str | None = None) -> int:
        """排入匯入佇列，回傳實際排入幾個（不支援的副檔名直接略過）。"""
        count = 0
        for p in paths:
            p = Path(p)
            if p.suffix.lower() in (*SUPPORTED_SUFFIXES, bundle.SUFFIX):
                with self._busy_lock:
                    self._busy += 1
                self._queue.put((p, shelf))
                count += 1
        return count

    def is_busy(self) -> bool:
        return self._busy > 0

    def shutdown(self) -> None:
        self._queue.put(None)

    def _loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            path, shelf = item
            try:
                self._import_one(path, shelf)
            except Exception as exc:  # 保險：執行緒死掉的話之後的匯入都會卡住
                self.failed.emit(str(path), tr("匯入失敗：{error}", error=exc))
            finally:
                with self._busy_lock:
                    self._busy -= 1
                    done = self._busy == 0
                if done:
                    self.idle.emit()

    def _import_one(self, path: Path, shelf: str | None) -> None:
        try:
            if path.suffix.lower() == bundle.SUFFIX:  # 打包檔：封面、頁數都在裡面，不用再渲染
                book = bundle.import_bundle(self.library, path)
                if shelf:
                    self.library.move_to_shelf(book.id, shelf)
                self.finished.emit(book.id)
                return
            book = self.library.add_file(path, **({"shelf": shelf} if shelf else {}))
        except DuplicateBookError as exc:
            self.duplicate.emit(str(path), exc.book.id)
            self.failed.emit(str(path), str(exc))
            return
        except Exception as exc:
            self.failed.emit(str(path), tr("無法匯入：{error}", error=exc))
            return
        self.started.emit(book.id)
        try:
            info = self.client.open(book.file_path).result(timeout=300)
            try:
                if info["page_count"] == 0:
                    raise RuntimeError(tr("檔案裡沒有任何頁面"))
                _, h_pt = info["sizes"][0]
                cover = self.client.render(info["doc"], 0, COVER_HEIGHT_PX / max(h_pt, 1.0)).result(timeout=300)
            finally:
                self.client.close_doc(info["doc"])
            save_cover(book, cover.image)
            meta = info.get("metadata", {})
            self.library.finish_import(book.id, info["page_count"], meta.get("title", ""), meta.get("author", ""))
            self.library.cover_changed(book.id, "auto")
            self.finished.emit(book.id)
        except Exception as exc:
            msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            try:
                self.library.mark_failed(book.id, msg)
            except Exception:
                pass  # 書在匯入途中被刪掉了
            self.failed.emit(str(path), tr("無法讀取「{title}」：{msg}", title=book.title, msg=msg))
