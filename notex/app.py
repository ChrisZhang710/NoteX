"""NoteX 主程式：主視窗 = 書櫃 ↔ 閱讀器 兩個畫面切換（QStackedWidget）。

共用服務在 MainWindow 建立一次：Library（書庫）、RenderClient（渲染行程）、BookImporter（匯入）。

閱讀器目前（M1）仍是 M0 的示範版：捲頁翻頁、記住讀到哪一頁。M2 會換成正式閱讀器
（notex/ui/reader.py：縮放平移、目錄、印刷頁碼跳頁、開書動畫）。

命令列：python -m notex [檔案.pdf]  → 直接把檔案匯入書櫃。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QSurfaceFormat
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget, QVBoxLayout, QWidget

from . import APP_NAME, __version__
from .core.importer import BookImporter
from .core.library import Book, Library
from .render.client import RenderClient
from .ui.chrome import MetalBar, MetalButton
from .ui.page_curl import PageCurlWidget, default_surface_format
from .ui.shelf import ShelfWindow

PREFETCH = 2  # 目前頁前後各預先渲染幾頁


class ReaderView(QWidget):
    """M0 示範閱讀器：捲頁翻頁。closed 訊號送出時已把閱讀位置寫回書庫。"""

    closed = Signal()

    def __init__(self, library: Library, client: RenderClient, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.client = client
        self.bar = MetalBar("", self)
        back = MetalButton("書櫃", kind="back")
        back.clicked.connect(self.close_book)
        self.bar.add_left(back)
        self.page_btn = MetalButton("")  # 目前只顯示頁碼；M2 點它會開「跳到第幾頁」
        self.page_btn.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.bar.add_right(self.page_btn)
        self.curl = PageCurlWidget(self)
        self.curl.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.curl.turnFinished.connect(self._on_turn_finished)
        self.curl.glFailed.connect(lambda msg: QMessageBox.warning(self, APP_NAME, f"顯示卡不支援捲頁動畫：\n{msg}"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        lay.addWidget(self.curl, 1)

        self.book: Book | None = None
        self.doc: dict | None = None
        self.page = 0
        self.cache: dict[int, QImage] = {}
        self.pending: dict[int, int] = {}  # req_id -> page
        client.rendered.connect(self._on_rendered)

    # ---- 開關書 ---------------------------------------------------------
    def open_book(self, book: Book) -> bool:
        try:
            doc = self.client.open(book.file_path).result(timeout=120)
        except Exception as exc:
            QMessageBox.critical(self, APP_NAME, f"無法開啟「{book.title}」：\n{str(exc).splitlines()[0]}")
            return False
        self.book, self.doc = book, doc
        self.cache, self.pending = {}, {}
        self.page = _page_index(book.last_page_key, doc["page_count"])
        self.library.mark_opened(book.id)
        self.bar.set_title(book.title)
        self.curl.clear()
        self._request_around()
        self.curl.setFocus()
        return True

    def close_book(self) -> None:
        if self.book is not None and self.doc is not None:
            n = self.doc["page_count"]
            self.library.record_reading(self.book.id, f"p{self.page}", (self.page + 1) / n if n else 0)
            self.client.cancel(list(self.pending))
            self.client.close_doc(self.doc["doc"])
        self.book, self.doc = None, None
        self.cache, self.pending = {}, {}
        self.closed.emit()

    # ---- 渲染 -----------------------------------------------------------
    def _scale_for(self, page: int) -> float:
        _, h = self.doc["sizes"][page]
        target = (self.curl.height() - 48) * self.curl.devicePixelRatioF()
        return max(0.5, target / h)

    def _request_around(self) -> None:
        if not self.doc:
            return
        n = self.doc["page_count"]
        for offset in [0, 1, -1, *range(2, PREFETCH + 1), *range(-PREFETCH, -1)]:
            p = self.page + offset
            if 0 <= p < n and p not in self.cache and p not in self.pending.values():
                fut = self.client.render(self.doc["doc"], p, self._scale_for(p), priority=abs(offset))
                self.pending[fut.req_id] = p
        self._update_label()

    def _on_rendered(self, req_id: int, image: QImage) -> None:
        page = self.pending.pop(req_id, None)
        if page is None:
            return
        self.cache[page] = image
        for p in [p for p in self.cache if abs(p - self.page) > PREFETCH + 1]:
            del self.cache[p]
        if page in (self.page, self.page + 1) and not self.curl.isAnimating():
            self._show_current()

    def _show_current(self) -> None:
        front = self.cache.get(self.page)
        if front is not None:
            self.curl.setPages(front, self.cache.get(self.page + 1))

    def _update_label(self) -> None:
        if self.doc:
            label = self.doc["labels"][self.page]
            self.page_btn.setText(f"第 {label} 頁　{self.page + 1} / {self.doc['page_count']}")
            self.page_btn.updateGeometry()

    # ---- 翻頁 -----------------------------------------------------------
    def keyPressEvent(self, ev) -> None:
        key = ev.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            self.next_page()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
            self.prev_page()
        elif key == Qt.Key.Key_Escape:
            self.close_book()
        else:
            super().keyPressEvent(ev)

    def next_page(self) -> None:
        if self.doc and self.page + 1 < self.doc["page_count"] and self.page + 1 in self.cache:
            self.curl.turnForward()

    def prev_page(self) -> None:
        if self.doc and self.page > 0 and self.page - 1 in self.cache and not self.curl.isAnimating():
            self.page -= 1
            self.curl.turnBackward(self.cache[self.page])
            self._request_around()

    def _on_turn_finished(self, direction: int) -> None:
        if direction == 1:
            self.page += 1
        self._show_current()
        self._request_around()


def _page_index(page_key: str | None, count: int) -> int:
    if page_key and page_key.startswith("p") and page_key[1:].isdigit():
        return min(int(page_key[1:]), max(0, count - 1))
    return 0


class MainWindow(QMainWindow):
    def __init__(self, library: Library | None = None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 860)
        self.setMinimumSize(640, 480)
        self.library = library or Library()
        self.client = RenderClient(self)
        self.importer = BookImporter(self.library, self.client, self)
        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)
        self.shelf = ShelfWindow(self.library, self.importer, self.client)
        self.reader = ReaderView(self.library, self.client)
        self.stack.addWidget(self.shelf)
        self.stack.addWidget(self.reader)
        self.shelf.openBook.connect(self.open_book)
        self.reader.closed.connect(self.show_shelf)

    def open_book(self, book_id: str) -> None:
        book = self.library.get(book_id)
        # 先切到閱讀器再開書：渲染解析度依閱讀器的實際大小計算，沒顯示前大小不對、字會糊
        self.stack.setCurrentWidget(self.reader)
        if self.reader.open_book(book):
            self.setWindowTitle(f"{book.title} — {APP_NAME}")
        else:
            self.stack.setCurrentWidget(self.shelf)

    def show_shelf(self) -> None:
        self.shelf.reload()
        self.stack.setCurrentWidget(self.shelf)
        self.setWindowTitle(APP_NAME)

    def closeEvent(self, ev) -> None:
        if self.reader.book is not None:
            self.reader.close_book()
        self.importer.shutdown()
        self.client.shutdown()
        self.library.close()
        super().closeEvent(ev)


def run(argv: list[str]) -> int:
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    win = MainWindow()
    win.show()
    files = [a for a in argv[1:] if Path(a).suffix.lower() in (".pdf", ".epub") and Path(a).is_file()]
    if files:
        win.shelf.import_paths(files)
    return app.exec()
