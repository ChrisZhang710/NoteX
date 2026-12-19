"""匯出 PDF 的主行程這一半：從書庫收集劃記、把文字方塊排版成圖，開子行程寫檔（render/export.py）。

書櫃（書本右鍵）與閱讀器（頁面右鍵）共用。同時只匯出一本。
"""

from __future__ import annotations

import base64
import multiprocessing as mp
import queue
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter

from ..core.annotations import AnnotationStore, Note
from ..core.library import Book, Library, PageEntry
from ..core.pagenum import PageNumbers
from ..i18n import tr
from ..render.export import export_main
from . import ink

TEXT_SCALE = 4.0  # 文字方塊輸出的解析度：每 point 4 像素 = 288 DPI


def _textbox_image(n: Note) -> dict:
    rect = ink.textbox_rect(n, QPointF(0, 0), 1.0)
    if n.kind == "image":
        return {"rect": rect.getCoords(), "png": base64.b64decode(n.body)}
    img = QImage(int(rect.width() * TEXT_SCALE) + 8, int(rect.height() * TEXT_SCALE) + 8,
                 QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    ink.paint_textbox(p, n, QPointF(-n.x * TEXT_SCALE, -n.y * TEXT_SCALE), TEXT_SCALE)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return {"rect": (n.x, n.y, n.x + img.width() / TEXT_SCALE, n.y + img.height() / TEXT_SCALE),
            "png": bytes(buf.data())}


def build_job(library: Library, book: Book, info: dict, dest: Path) -> dict:
    """info：RenderClient.open 的結果（頁面大小與頁碼）。"""
    store = AnnotationStore(library, book.id)
    nums = PageNumbers(info["labels"], book.page_offset)
    entries = library.pages(book.id) or [PageEntry(f"p{i}", "pdf", i, float(i)) for i in range(info["page_count"])]
    pages, last = [], next((e.source_page for e in entries if e.kind == "pdf"), 0)
    for e in entries:
        if e.kind == "pdf":
            last = e.source_page
        notes = store.notes(e.key)
        label = nums.label(last) if nums.real else ""
        pages.append({
            "source": e.source_page if e.kind == "pdf" else None,
            "extend": (e.ext_right, e.ext_bottom),
            "size": tuple(info["sizes"][last]),  # 方格紙的大小跟著前一頁，和閱讀器一致
            "label": label if e.kind == "pdf" or not label else f"{label}+",
            "strokes": [{"tool": s.tool, "color": s.color, "width": s.width, "points": s.points}
                        for s in store.strokes(e.key)],
            "notes": [{"x": n.x, "y": n.y, "body": n.body or (tr("（手寫便利貼）") if n.ink else ""), "color": n.color}
                      for n in notes if n.kind == "sticky"],
            "images": [_textbox_image(n) for n in notes if n.on_page and n.body.strip()]})
    return {"src": str(book.file_path), "dest": str(dest), "pages": pages,
            "grid": {"step": ink.GRID_STEP_PT, "paper": ink.GRID_PAPER, "minor": ink.GRID_MINOR,
                     "major": ink.GRID_MAJOR}}


class PdfExporter(QObject):
    progress = Signal(int, int)
    finished = Signal(str)  # 輸出路徑
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._proc = None
        self._queue = None
        self._dest = ""
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self._poll)

    def is_busy(self) -> bool:
        return self._proc is not None

    def start(self, job: dict) -> None:
        if self.is_busy():
            raise RuntimeError("上一次匯出還沒完成")
        ctx = mp.get_context("spawn")
        self._queue = ctx.Queue()
        self._dest = job["dest"]
        self._proc = ctx.Process(target=export_main, args=(job, self._queue), daemon=True, name="notex-export")
        self._proc.start()
        self._timer.start()

    def _poll(self) -> None:
        alive = self._proc.is_alive()  # 先問死活再清佇列，才不會漏掉結束前最後一則
        while True:
            try:
                kind, *rest = self._queue.get(timeout=0.5) if not alive else self._queue.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                self.progress.emit(*rest)
            else:
                self._end("" if kind == "done" else rest[0])
                return
        if not alive:
            self._end(tr("匯出行程意外結束"))

    def _end(self, error: str) -> None:
        self._timer.stop()
        self._proc.join(timeout=2)
        self._proc = self._queue = None
        if error:
            self.failed.emit(error)
        else:
            self.finished.emit(self._dest)

    def shutdown(self) -> None:
        """關程式時還在匯出：放棄（寫到一半的是 .part 檔，目的檔不受影響）。"""
        if self._proc is not None:
            self._timer.stop()
            self._proc.kill()
            self._proc.join(timeout=2)
            self._proc = self._queue = None
            Path(self._dest + ".part").unlink(missing_ok=True)
