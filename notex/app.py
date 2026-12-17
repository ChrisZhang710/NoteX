"""NoteX 主程式。

目前（M0）是一個最小閱讀器示範：開啟 PDF → 用捲頁動畫翻頁。用來實際體驗翻頁手感與渲染速度。
M1 起這裡會換成：書櫃畫面（ShelfWindow）→ 點書進入閱讀器（ReaderWindow）。

操作：Ctrl+O 開檔、→ / PageDown 下一頁、← / PageUp 上一頁、拖曳頁面右下角捲頁。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QImage, QKeySequence, QSurfaceFormat
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMainWindow, QMessageBox, QToolBar

from . import APP_NAME, __version__
from .render.client import RenderClient
from .ui.page_curl import PageCurlWidget, default_surface_format

PREFETCH = 2  # 目前頁前後各預先渲染幾頁


class DemoReader(QMainWindow):
    def __init__(self, path: str | None = None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}（M0 示範）")
        self.resize(1100, 900)
        self.render_client = RenderClient(self)
        self.curl = PageCurlWidget(self)
        self.curl.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCentralWidget(self.curl)
        self.curl.turnFinished.connect(self._on_turn_finished)
        self.curl.glFailed.connect(lambda msg: QMessageBox.warning(self, APP_NAME, f"顯示卡不支援捲頁動畫：\n{msg}"))

        bar = QToolBar(self)
        self.addToolBar(bar)
        act_open = QAction("開啟 PDF", self)
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self.choose_file)
        bar.addAction(act_open)
        self.page_label = QLabel("  尚未開啟", self)
        bar.addWidget(self.page_label)

        self.doc: dict | None = None
        self.page = 0
        self.cache: dict[int, QImage] = {}
        self.pending: dict[int, int] = {}  # req_id -> page
        self.render_client.rendered.connect(self._on_rendered)
        if path:
            self.open_pdf(path)

    # ---- 開檔與渲染 ------------------------------------------------------
    def choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "開啟 PDF", str(Path.home()), "PDF (*.pdf)")
        if path:
            self.open_pdf(path)

    def open_pdf(self, path: str) -> None:
        try:
            self.doc = self.render_client.open(path).result(timeout=60)
        except Exception as exc:
            QMessageBox.critical(self, APP_NAME, f"無法開啟：{exc}")
            return
        self.page, self.cache, self.pending = 0, {}, {}
        self._request_around()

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
                fut = self.render_client.render(self.doc["doc"], p, self._scale_for(p), priority=abs(offset))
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
            self.page_label.setText(f"  第 {label} 頁（{self.page + 1} / {self.doc['page_count']}）")

    # ---- 翻頁 -----------------------------------------------------------
    def keyPressEvent(self, ev) -> None:
        key = ev.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            self.next_page()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
            self.prev_page()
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

    def closeEvent(self, ev) -> None:
        self.render_client.shutdown()
        super().closeEvent(ev)


def run(argv: list[str]) -> int:
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    path = next((a for a in argv[1:] if a.lower().endswith(".pdf")), None)
    win = DemoReader(path)
    win.show()
    return app.exec()
