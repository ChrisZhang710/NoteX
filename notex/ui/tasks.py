"""在背景執行緒跑一件慢工作（AI 對話、公式辨識、列出模型），結果用 Qt signal 回到主執行緒。

用法：
    task = run_in_background(fn, *args)        # fn(*args, emit=..., cancelled=...) 也可以
    task.progress.connect(...)                 # fn 裡呼叫 emit(x) 時觸發（例如串流的一段文字）
    task.finished.connect(...)                 # fn 的回傳值
    task.failed.connect(...)                   # 例外訊息（AiError 等已翻成中文的訊息原樣傳出）
    task.cancel()                              # 只是設旗標：fn 要自己看 cancelled()

BackgroundTask 由模組層的 _alive 集合持有，呼叫端不用保留參考。最後一定發 _done，
由主執行緒收到後才放掉（排在 finished／failed 之後），所以那些 signal 送達時物件一定還在。
沒有指定接收物件的 lambda 會在主執行緒執行（以 sender 所在執行緒為準，跨執行緒自動排隊）。
取消後就不再發 progress／finished／failed：介面可能已經關掉或換了內容。
"""

from __future__ import annotations

import inspect
import threading

from PySide6.QtCore import QObject, QTimer, Signal

_alive: set["BackgroundTask"] = set()


class BackgroundTask(QObject):
    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(str)
    _done = Signal()

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn, self._args, self._kwargs = fn, args, kwargs
        self._cancel = threading.Event()
        params = inspect.signature(fn).parameters
        if "emit" in params:
            self._kwargs["emit"] = self._emit
        if "cancelled" in params:
            self._kwargs["cancelled"] = self._cancel.is_set
        self._done.connect(lambda: _alive.discard(self))
        self._thread = threading.Thread(target=self._run, name="notex-task", daemon=True)

    def start(self) -> "BackgroundTask":
        """下一輪事件迴圈才真的開始：呼叫端在同一段程式裡接好 signal 之後才會有結果（否則快的工作會漏接）。"""
        _alive.add(self)
        QTimer.singleShot(0, self, self._begin)
        return self

    def _begin(self) -> None:
        if self._cancel.is_set():
            self._done.emit()
        else:
            self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def is_running(self) -> bool:
        return self._thread.is_alive()

    def _emit(self, value) -> None:
        if not self._cancel.is_set():
            self.progress.emit(value)

    def _run(self) -> None:
        try:
            result = self._fn(*self._args, **self._kwargs)
        except Exception as exc:  # 背景工作的任何錯誤都要回報，不能讓執行緒默默死掉
            if not self._cancel.is_set():
                msg = str(exc) or type(exc).__name__
                self.failed.emit(msg)
        else:
            if not self._cancel.is_set():
                self.finished.emit(result)
        finally:
            self._done.emit()


def run_in_background(fn, *args, **kwargs) -> BackgroundTask:
    return BackgroundTask(fn, *args, **kwargs).start()
