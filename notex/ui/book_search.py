"""整本書的文字搜尋：一次只請渲染行程找一頁，找完再問下一頁。

為什麼不一次把所有頁送出去：渲染行程會先處理完佇列裡的非渲染請求，幾百頁一起送會讓翻頁的圖等到全部找完。
一頁一頁送，翻頁的渲染請求就能插在中間。

Future 的 callback 在 RenderClient 的讀取執行緒跑，所以經 _reply 訊號轉回主執行緒；每次搜尋有一個序號，
舊搜尋晚到的結果會被丟掉。掃描版（沒有文字層）的書找不到東西是正常的。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal

from ..render.client import RenderClient

MAX_HIT_PAGES = 300


class BookSearch(QObject):
    hit = Signal(int, object, str)  # PDF 頁序、[[x0,y0,x1,y1], …]（PDF point）、前後文
    progress = Signal(int, int)     # 已找頁數、總頁數
    finished = Signal(int, bool)    # 有幾頁找到、是不是因為太多而提早停
    _reply = Signal(int, int, object)

    def __init__(self, client: RenderClient, parent: QObject | None = None):
        super().__init__(parent)
        self.client = client
        self._run = 0
        self._active = False
        self._doc, self._pages, self._text, self._hits = 0, 0, "", 0
        self._reply.connect(self._got, Qt.ConnectionType.QueuedConnection)

    def start(self, doc_id: int, page_count: int, text: str) -> None:
        self.stop()
        self._doc, self._pages, self._text, self._hits = doc_id, page_count, text, 0
        if page_count > 0 and text:
            self._active = True
            self._ask(0)
        else:
            self.finished.emit(0, False)

    def stop(self) -> None:
        """放棄目前的搜尋；已經送出的那一頁回來時會被忽略。"""
        self._run += 1
        self._active = False

    def running(self) -> bool:
        return self._active

    def _ask(self, page: int) -> None:
        run = self._run

        def done(fut) -> None:
            result = None if fut.cancelled() or fut.exception() else fut.result()
            try:
                self._reply.emit(run, page, result)
            except RuntimeError:
                pass  # 視窗已經關掉，這個物件的 Qt 部分不在了

        self.client.search(self._doc, page, self._text).add_done_callback(done)

    def _got(self, run: int, page: int, result) -> None:
        if run != self._run:
            return
        if result and result["rects"]:
            self._hits += 1
            self.hit.emit(page, result["rects"], result["snippet"])
            if run != self._run:  # 接收的人在處理時又開始了新的搜尋
                return
        self.progress.emit(page + 1, self._pages)
        if page + 1 >= self._pages or self._hits >= MAX_HIT_PAGES:
            self._active = False
            self.finished.emit(self._hits, page + 1 < self._pages)
        else:
            self._ask(page + 1)
