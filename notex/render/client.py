"""主行程這一側的渲染客戶端。

用法：
    client = RenderClient()            # 啟動渲染行程
    info = client.open(path).result()  # 打開 PDF，拿到頁數、頁面尺寸、印刷頁碼、目錄
    fut = client.render(doc_id, page=5, scale=2.0, priority=0)
    fut.result() -> RenderResult(image=QImage, ms=渲染毫秒)

每個請求回傳 concurrent.futures.Future（有 .req_id 屬性），
同時也會發出 Qt signal（rendered / failed），介面可以擇一使用。
回覆由背景執行緒接收；signal 跨執行緒送到主執行緒是安全的（Qt queued connection）。
"""

from __future__ import annotations

import itertools
import multiprocessing as mp
import threading
import traceback
from concurrent.futures import Future
from dataclasses import dataclass
from multiprocessing import shared_memory

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from ..i18n import tr
from .worker import worker_main


@dataclass
class RenderResult:
    req_id: int
    image: QImage
    ms: float


class RenderClient(QObject):
    rendered = Signal(int, QImage)  # req_id, image
    failed = Signal(int, str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        ctx = mp.get_context("spawn")
        self._req_q = ctx.Queue()
        self._resp_q = ctx.Queue()
        self._proc = ctx.Process(target=worker_main, args=(self._req_q, self._resp_q), daemon=True,
                                 name="notex-render")
        self._proc.start()
        self._ids = itertools.count(1)
        self._doc_ids = itertools.count(1)
        self._futures: dict[int, Future] = {}
        self._lock = threading.Lock()
        self._closing = False
        self._reader = threading.Thread(target=self._read_loop, name="notex-render-reader", daemon=True)
        self._reader.start()

    # ---- 請求 -----------------------------------------------------------
    def _send(self, msg: dict) -> Future:
        fut: Future = Future()
        req_id = next(self._ids)
        fut.req_id = req_id  # type: ignore[attr-defined]
        with self._lock:
            self._futures[req_id] = fut
        msg["id"] = req_id
        self._req_q.put(msg)
        return fut

    def open(self, path: str) -> Future:
        """打開 PDF。Future 的結果是 info dict，另外多一個 "doc" 鍵（之後 render 要用）。"""
        doc_id = next(self._doc_ids)
        fut = self._send({"op": "open", "doc": doc_id, "path": str(path)})
        fut.doc_id = doc_id  # type: ignore[attr-defined]
        return fut

    def close_doc(self, doc_id: int) -> Future:
        return self._send({"op": "close", "doc": doc_id})

    def render(self, doc_id: int, page: int, scale: float, clip=None, priority: int = 0) -> Future:
        return self._send({"op": "render", "doc": doc_id, "page": page, "scale": scale,
                           "clip": list(clip) if clip else None, "priority": priority})

    def search(self, doc_id: int, page: int, text: str) -> Future:
        """在一頁裡找字（不分大小寫）。結果是 {"rects": [[x0,y0,x1,y1], …], "snippet": 前後文}。"""
        return self._send({"op": "search", "doc": doc_id, "page": page, "text": text})

    def links(self, doc_id: int, page: int) -> Future:
        """一頁上的連結：[{"rect", "page"（書內目標頁序，外部連結為 None）, "y", "uri"}]。"""
        return self._send({"op": "links", "doc": doc_id, "page": page})

    def words(self, doc_id: int, page: int) -> Future:
        """一頁上的字（選取文字、翻譯用）：[[x0,y0,x1,y1, 字, block, line, word], …]，閱讀順序。"""
        return self._send({"op": "words", "doc": doc_id, "page": page})

    def cancel(self, req_ids) -> None:
        ids = list(req_ids)
        self._req_q.put({"op": "cancel", "ids": ids})
        with self._lock:
            for i in ids:
                fut = self._futures.pop(i, None)
                if fut is not None:
                    fut.cancel()

    def shutdown(self) -> None:
        self._closing = True
        if self._proc.is_alive():
            self._req_q.put({"op": "quit"})
            self._proc.join(timeout=3)
            if self._proc.is_alive():
                self._proc.kill()
        self._resp_q.put(None)  # 讓讀取執行緒結束
        self._reader.join(timeout=3)  # 等它停下來，這個 QObject 才能安全刪除

    # ---- 回覆 -----------------------------------------------------------
    def _read_loop(self) -> None:
        while True:
            msg = self._resp_q.get()
            if msg is None:
                return
            if self._closing:
                continue  # 正在關閉：渲染行程已經收掉共享記憶體，圖拿不到也不需要了
            try:
                self._handle(msg)
            except Exception:  # noqa: BLE001 - 這個執行緒死掉的話之後所有頁面都不會出現
                if not self._closing:
                    traceback.print_exc()

    def _handle(self, msg: dict) -> None:
        req_id = msg.get("id")
        with self._lock:
            fut = self._futures.pop(req_id, None)
        if not msg.get("ok"):
            err = msg.get("error") or tr("渲染失敗")
            if fut is not None and not fut.cancelled():
                fut.set_exception(RuntimeError(err))
            self.failed.emit(req_id or 0, err)
            return
        if "shm" in msg:
            image = self._take_image(msg)
            if fut is not None and not fut.cancelled():
                fut.set_result(RenderResult(req_id, image, msg["ms"]))
            self.rendered.emit(req_id, image)
        elif fut is not None and not fut.cancelled():
            result = msg.get("info", msg.get("result", True))
            if isinstance(result, dict) and fut.__dict__.get("doc_id"):
                result = {**result, "doc": fut.doc_id}
            fut.set_result(result)

    def _take_image(self, msg: dict) -> QImage:
        shm = shared_memory.SharedMemory(name=msg["shm"])
        try:
            w, h, stride = msg["w"], msg["h"], msg["stride"]
            raw = bytes(shm.buf[: stride * h])
        finally:
            shm.close()
            self._req_q.put({"op": "release", "shm": msg["shm"]})
        return QImage(raw, w, h, stride, QImage.Format.Format_RGB888).copy()
