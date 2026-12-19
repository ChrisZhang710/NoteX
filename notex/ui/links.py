"""書頁上的連結（目錄頁、「見式 (3.2)」之類）：停留預覽目標、點了跳過去。只在手形工具時有作用。

連結資料一頁一頁向渲染行程要（換頁時要目前頁的），座標是看到的頁面 point。
外部網址來自書的檔案、不一定可信：只接受 http／https／mailto，而且開之前先給使用者看網址。
Future 的 callback 在讀取執行緒，經訊號轉回主執行緒；_run 用來丟掉換書之後才到的舊結果。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QPointF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QLabel, QMessageBox

from .. import APP_NAME
from ..i18n import tr
from . import style, tint
from .chrome import show_toast

if TYPE_CHECKING:
    from .reader import ReaderWindow

PREVIEW_DELAY_MS = 350
PREVIEW_W = 460       # 預覽小窗的寬（邏輯像素）
PREVIEW_PART = 0.32   # 預覽目標頁的多少高度
URL_SCHEMES = ("http", "https", "mailto")


class LinkLayer(QObject):
    _links_ready = Signal(int, int, object)
    _preview_ready = Signal(int, object, object)

    def __init__(self, reader: "ReaderWindow"):
        super().__init__(reader)
        self.reader = reader
        self._run = 0
        self._links: dict[int, list[dict] | None] = {}  # PDF 頁序 → 連結；None = 已經在問
        self._hover: dict | None = None
        self._hover_pos = QPoint()
        self.popup = QLabel(reader, Qt.WindowType.ToolTip)
        style.sheet(self.popup, "QLabel { border: 1px solid @line2; border-radius: 8px; background: white; }")
        self._timer = QTimer(self, singleShot=True, interval=PREVIEW_DELAY_MS)
        self._timer.timeout.connect(self._request_preview)
        self._links_ready.connect(self._got_links, Qt.ConnectionType.QueuedConnection)
        self._preview_ready.connect(self._got_preview, Qt.ConnectionType.QueuedConnection)

    def reset(self) -> None:
        self._run += 1
        self._links = {}
        self.hover(None)

    def _watch(self, fut, signal, *args) -> None:
        def done(f) -> None:
            result = None if f.cancelled() or f.exception() else f.result()
            try:
                signal.emit(*args, result)
            except RuntimeError:
                pass  # 視窗已經關掉
        fut.add_done_callback(done)

    # ---- 資料 -----------------------------------------------------------
    def page_changed(self) -> None:
        self.hover(None)
        r = self.reader
        if not r.doc or r.is_grid():
            return
        src = r.pages[r.page].source_page
        if src not in self._links:
            self._links[src] = None
            self._watch(r.client.links(r.doc["doc"], src), self._links_ready, self._run, src)

    def _got_links(self, run: int, src: int, links) -> None:
        if run == self._run:
            self._links[src] = links or []

    def at(self, pos: QPointF, origin: QPointF, zoom: float) -> dict | None:
        """目前頁上 pos（與 origin 同座標系）底下的連結。"""
        r = self.reader
        if not r.doc or r.is_grid() or r.pencil.tool != "hand":
            return None
        x, y = (pos.x() - origin.x()) / zoom, (pos.y() - origin.y()) / zoom
        for link in self._links.get(r.pages[r.page].source_page) or []:
            x0, y0, x1, y1 = link["rect"]
            if x0 <= x <= x1 and y0 <= y <= y1:
                return link
        return None

    # ---- 停留預覽 --------------------------------------------------------
    def hover(self, link: dict | None, global_pos: QPoint | None = None) -> None:
        if link is self._hover:
            return
        self._hover = link
        self.popup.hide()
        if link is None:
            self._timer.stop()
        else:
            self._hover_pos = global_pos or QPoint()
            self._timer.start()

    def _request_preview(self) -> None:
        link, r = self._hover, self.reader
        if link is None or not r.doc:
            return
        if link["page"] is None:
            self._show_popup(link["uri"])
            return
        w, h = r.doc["sizes"][link["page"]]
        part = h * PREVIEW_PART
        y0 = max(0.0, min(link["y"] - 12, h - part))
        scale = PREVIEW_W / w * r.devicePixelRatioF()
        fut = r.client.render(r.doc["doc"], link["page"], scale, clip=(0, y0, w, y0 + part), priority=1)
        self._watch(fut, self._preview_ready, self._run, link)

    def _got_preview(self, run: int, link, result) -> None:
        if run != self._run or link is not self._hover or result is None:
            return
        img = tint.apply(result.image, self.reader.page_tint)
        img.setDevicePixelRatio(self.reader.devicePixelRatioF())
        self._show_popup(QPixmap.fromImage(img))

    def _show_popup(self, content: str | QPixmap) -> None:
        if isinstance(content, str):
            self.popup.setPixmap(QPixmap())
            self.popup.setTextFormat(Qt.TextFormat.PlainText)
            self.popup.setText(content)
        else:
            self.popup.setPixmap(content)
        self.popup.adjustSize()
        pos = self._hover_pos + QPoint(14, 20)
        screen = self.reader.screen().availableGeometry()
        if pos.y() + self.popup.height() > screen.bottom():
            pos.setY(self._hover_pos.y() - self.popup.height() - 14)
        pos.setX(max(screen.left(), min(pos.x(), screen.right() - self.popup.width())))
        self.popup.move(pos)
        self.popup.show()

    # ---- 點擊 -----------------------------------------------------------
    def activate(self, link: dict) -> None:
        self.hover(None)
        r = self.reader
        if link["page"] is not None:
            r.go_to_key(f"p{link['page']}")
            return
        url = QUrl(link["uri"])
        if url.scheme().lower() not in URL_SCHEMES:
            show_toast(r, tr("這個連結不是網址，沒有打開"), 2500)
            return
        box = QMessageBox(QMessageBox.Icon.Question, APP_NAME, tr("要用瀏覽器打開書裡的這個連結嗎？"),
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, r)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText(url.toString())
        if box.exec() == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(url)
