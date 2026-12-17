"""KernelWorker：排隊、中斷、重啟、關閉的競態（用假核心，不必等真的核心啟動）。"""

import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

from notex.core.cells import CellStore, result_latex, save_result, strip_math
from notex.core.library import Library
from notex.mathx.kernel import ExecResult
from notex.mathx.worker import KernelWorker


def wait_until(cond, timeout=10.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return False


class FakeSession:
    """code = "loop" 會跑到被中斷；"stubborn" 連中斷都不理，只有 kill 才停。"""

    made: list["FakeSession"] = []
    start_delay = 0.0
    fail_start = False

    def __init__(self):
        self.stop = threading.Event()
        self.dead = threading.Event()
        self.ran: list[str] = []
        FakeSession.made.append(self)

    def start(self):
        if self.fail_start:
            raise RuntimeError("起不來")
        if self.dead.wait(self.start_delay):
            raise RuntimeError("Kernel died")
        return 0.1

    def is_alive(self):
        return not self.dead.is_set()

    def interrupt(self):
        self.stop.set()

    def kill(self):
        self.dead.set()

    def shutdown(self):
        self.dead.set()

    def execute(self, code):
        self.ran.append(code)
        self.stop.clear()
        while code in ("loop", "stubborn"):
            if self.dead.is_set():
                return ExecResult("error", [{"type": "error", "ename": "KernelDied", "evalue": ""}])
            if code == "loop" and self.stop.is_set():
                return ExecResult("error", [{"type": "error", "ename": "KeyboardInterrupt", "evalue": ""}])
            time.sleep(0.005)
        return ExecResult("ok", [{"type": "stream", "name": "stdout", "text": code}])


@pytest.fixture
def worker(monkeypatch):
    FakeSession.made = []
    monkeypatch.setattr(FakeSession, "start_delay", 0.0)
    monkeypatch.setattr(FakeSession, "fail_start", False)
    w = KernelWorker(session_factory=FakeSession)
    w.log = []
    w.finished.connect(lambda cid, res: w.log.append((cid, res.status, w.is_busy())))
    yield w
    w.shutdown()


def test_same_cell_twice_runs_both(worker):
    worker.execute("a", "1")
    worker.execute("a", "2")
    assert wait_until(lambda: len(worker.log) == 2)
    assert FakeSession.made[0].ran == ["1", "2"]
    assert worker.log[-1] == ("a", "ok", False)  # 最後一個 finished 發出時已經不忙


def test_interrupt_cancels_queue_and_keeps_session(worker):
    worker.execute("a", "loop")
    assert wait_until(lambda: worker.running_id() == "a" and FakeSession.made[0].ran)
    worker.execute("b", "2")
    worker.execute("c", "3")
    assert worker.is_queued("b")
    assert worker.interrupt() == ["b", "c"]
    assert wait_until(lambda: worker.log and not worker.is_busy())
    worker.execute("b", "again")  # 取消過的格子可以再跑，而且只跑一次
    assert wait_until(lambda: len(worker.log) == 2)
    assert FakeSession.made[0].ran == ["loop", "again"] and len(FakeSession.made) == 1


def test_restart_works_even_if_code_ignores_interrupt(worker):
    restarted = []
    worker.restarted.connect(lambda: restarted.append(1))
    worker.execute("a", "stubborn")
    assert wait_until(lambda: FakeSession.made and FakeSession.made[0].ran)
    worker.interrupt()
    assert not wait_until(lambda: worker.log, 0.2)
    worker.restart()
    assert wait_until(lambda: restarted)
    assert worker.log[0][1] == "aborted"
    worker.execute("b", "ok")
    assert wait_until(lambda: len(worker.log) == 2)
    assert len(FakeSession.made) == 2 and FakeSession.made[1].ran == ["ok"]


def test_interrupt_while_starting_aborts(worker, monkeypatch):
    monkeypatch.setattr(FakeSession, "start_delay", 0.3)
    worker.execute("a", "1")
    assert wait_until(lambda: FakeSession.made)
    worker.interrupt()
    assert wait_until(lambda: worker.log)
    assert worker.log[0][1] == "aborted" and FakeSession.made[0].ran == []


def test_start_failure_is_reported_and_recoverable(worker, monkeypatch):
    errors = []
    worker.failed.connect(errors.append)
    monkeypatch.setattr(FakeSession, "fail_start", True)
    worker.execute("a", "1")
    assert wait_until(lambda: worker.log and errors)
    assert "起不來" in errors[0] and worker.log[0][1] == "error"
    monkeypatch.setattr(FakeSession, "fail_start", False)
    worker.execute("a", "1")
    assert wait_until(lambda: len(worker.log) == 2) and worker.log[1][1] == "ok"


def test_dead_kernel_is_replaced(worker):
    worker.execute("a", "1")
    assert wait_until(lambda: worker.log)
    FakeSession.made[0].dead.set()
    worker.execute("a", "2")
    assert wait_until(lambda: len(worker.log) == 2)
    assert FakeSession.made[1].ran == ["2"]


def test_shutdown_is_quick_while_running(worker):
    worker.execute("a", "stubborn")
    assert wait_until(lambda: FakeSession.made and FakeSession.made[0].ran)
    t0 = time.time()
    worker.shutdown()
    assert time.time() - t0 < 2 and not worker._thread.is_alive()
    worker.execute("b", "1")  # 關閉後再呼叫：安靜忽略
    assert not worker.is_busy()


# ---- 儲存格資料 ---------------------------------------------------------------
@pytest.fixture
def store(tmp_path):
    f = tmp_path / "a.pdf"
    f.write_bytes(b"%PDF-1.4 x")
    lib = Library(tmp_path / "lib")
    book = lib.add_file(f)
    yield CellStore(lib, book.id)
    lib.close()


def test_cells_keep_order_after_many_inserts(store):
    first = store.add("p0", source="first")
    store.add("p0", source="last")
    for i in range(80):  # 浮點數的中間值約 52 次就用完，要會自動重新編號
        store.add("p0", source=str(i), after=first)
    got = [c.source for c in store.cells()]
    assert got == ["first", *[str(i) for i in reversed(range(80))], "last"]
    first.source = "edited"  # first.ord 在記憶體裡是舊的，存檔不能把順序弄亂
    store.save(first)
    assert [c.source for c in store.cells()][0] == "edited"


def test_result_of_deleted_cell_does_not_resurrect_it(store):
    c = store.add("p0", source="1")
    save_result(store.library, c.id, [{"type": "stream", "name": "stdout", "text": "1"}], "ok")
    assert store.cells()[0].status == "ok"
    store.delete(c)
    save_result(store.library, c.id, [], "ok")
    assert store.cells() == []


def test_settings_roundtrip(store):
    lib = store.library
    assert lib.setting("x", 3) == 3
    lib.set_setting("x", {"w": 420})
    lib.set_setting("x", {"w": 500})
    assert lib.setting("x") == {"w": 500}


def test_strip_math():
    assert strip_math(r"$\displaystyle \frac{1}{s}$") == r"\frac{1}{s}"
    assert strip_math("$$x$$") == "x"
    assert result_latex([{"type": "result", "data": {"text/plain": "1"}}]) is None
