"""計算核心的 Qt 包裝：在背景執行緒跑 KernelSession，結果用 signal 送回主執行緒。

- 第一次 execute 時才啟動核心（約 3 秒），之後重用。執行是排隊依序進行（同一個核心一次只能跑一段）。
- interrupt()：取消排隊中的、中斷正在跑的（變數保留）。回傳被取消的 cell id，它們不會再發 finished。
- restart()：直接結束核心行程再重開（變數清空）。不能只送中斷：使用者的程式可能自己攔截了 KeyboardInterrupt。
- 關程式時呼叫 shutdown()。

排隊用「世代」編號（_gen）：中斷或重啟時加一，佇列裡舊世代的工作輪到時就略過。
不能只記 cell id：同一格連按兩次執行時 id 相同，會分不清哪一次被取消。

只有背景執行緒會用 KernelSession 的 ZeroMQ 連線；主執行緒只呼叫 interrupt() / kill()（對行程送訊號，執行緒安全）。
"""

from __future__ import annotations

import queue
import threading

from PySide6.QtCore import QObject, Signal

from ..i18n import tr
from .kernel import ExecResult, KernelSession


def _error(ename: str, evalue: str) -> dict:
    return {"type": "error", "ename": ename, "evalue": evalue, "traceback": []}


class KernelWorker(QObject):
    starting = Signal()
    ready = Signal(float)              # 啟動花了幾秒
    started = Signal(str)              # 開始執行某格（cell id）
    finished = Signal(str, object)     # cell id, ExecResult（發出時 is_busy() 已經更新）
    failed = Signal(str)               # 核心無法啟動等嚴重錯誤
    restarted = Signal()

    def __init__(self, parent: QObject | None = None, session_factory=KernelSession):
        super().__init__(parent)
        self._factory = session_factory
        self._jobs: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        # 以下由 _lock 保護
        self._lock = threading.Lock()
        self._session: KernelSession | None = None
        self._gen = 0
        self._queued: list[str] = []
        self._running_id: str | None = None
        self._stopped = False

    # ---- 主執行緒呼叫 ------------------------------------------------------
    def execute(self, cell_id: str, code: str) -> None:
        with self._lock:
            if self._stopped:
                return
            self._queued.append(cell_id)
            gen = self._gen
        self._put("exec", gen, cell_id, code)

    def interrupt(self) -> list[str]:
        """中斷正在跑的、取消排隊中的。回傳被取消（還沒開始）的 cell id。"""
        cancelled, running, session = self._cancel_all()
        if running and session is not None:
            session.interrupt()
        return cancelled

    def restart(self) -> list[str]:
        cancelled, _, session = self._cancel_all()
        if session is not None:
            session.kill()
        self._put("restart", 0, "", "")
        return cancelled

    def _cancel_all(self) -> tuple[list[str], bool, KernelSession | None]:
        with self._lock:
            self._gen += 1
            cancelled, self._queued = self._queued, []
            return cancelled, self._running_id is not None, self._session

    def is_busy(self) -> bool:
        with self._lock:
            return self._running_id is not None or bool(self._queued)

    def running_id(self) -> str | None:
        with self._lock:
            return self._running_id

    def is_queued(self, cell_id: str) -> bool:
        with self._lock:
            return cell_id in self._queued

    def is_started(self) -> bool:
        with self._lock:
            return self._session is not None

    def shutdown(self) -> None:
        with self._lock:
            self._stopped = True
        _, _, session = self._cancel_all()
        if session is not None:
            session.kill()
        if self._thread is not None:
            self._jobs.put(("stop", 0, "", ""))
            self._thread.join(timeout=10)

    def _put(self, *job) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="notex-kernel", daemon=True)
            self._thread.start()
        self._jobs.put(job)

    # ---- 背景執行緒 --------------------------------------------------------
    def _emit(self, signal, *args) -> None:
        if self._stopped:
            return
        try:
            signal.emit(*args)
        except RuntimeError:
            pass  # QObject 已刪除（程式正在關閉）

    def _close_session(self) -> None:
        with self._lock:
            session, self._session = self._session, None
        if session is not None:
            try:
                session.shutdown()
            except Exception:  # noqa: BLE001 - 核心可能已經死了，收拾不了也要能繼續
                pass

    def _start_session(self) -> str | None:
        """啟動核心；失敗回傳錯誤訊息。"""
        self._emit(self.starting)
        session = self._factory()
        with self._lock:
            self._session = session  # 啟動途中就要看得到，關程式或重啟時才殺得掉
        try:
            seconds = session.start()
        except Exception as exc:  # noqa: BLE001 - 任何啟動失敗都要回報給介面
            self._close_session()
            return tr("計算核心無法啟動：{exc}", exc=exc)
        self._emit(self.ready, seconds)
        return None

    def _loop(self) -> None:
        while True:
            kind, gen, cell_id, code = self._jobs.get()
            if kind == "stop":
                self._close_session()
                return
            if kind == "restart":
                self._do_restart()
                continue
            with self._lock:
                if gen != self._gen:
                    continue  # 被中斷或重啟取消了
                self._queued.remove(cell_id)
                self._running_id = cell_id
            try:
                result = self._run(gen, cell_id, code)
            except Exception as exc:  # noqa: BLE001 - 這個執行緒死掉的話計算紙就再也不會動
                result = ExecResult("error", [_error(type(exc).__name__, str(exc))])
            with self._lock:
                self._running_id = None
            self._emit(self.finished, cell_id, result)

    def _run(self, gen: int, cell_id: str, code: str) -> ExecResult:
        session = self._session
        if session is not None and not session.is_alive():
            self._close_session()  # 核心意外結束（例如記憶體用光）：丟掉重開
            session = None
        if session is None:
            problem = self._start_session()
            if problem is not None and gen == self._gen:
                self._emit(self.failed, problem)
                return ExecResult("error", [_error("KernelError", problem)])
            session = self._session
        if gen != self._gen or session is None:  # 啟動途中按了中斷或重啟
            return ExecResult("aborted", [_error("KeyboardInterrupt", "")])
        self._emit(self.started, cell_id)
        result = session.execute(code)
        if gen != self._gen and any(o.get("ename") == "KernelDied" for o in result.outputs):
            result.status = "aborted"
            result.outputs = [o for o in result.outputs if o.get("ename") != "KernelDied"]
            result.outputs.append(_error("KernelRestarted", ""))
        return result

    def _do_restart(self) -> None:
        if self._stopped:
            return
        if self._session is not None:
            self._close_session()
            problem = self._start_session()
            if problem is not None:
                self._emit(self.failed, problem)
                return
        self._emit(self.restarted)
