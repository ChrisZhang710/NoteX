"""計算核心測試：啟動、SymPy 輸出 LaTeX、錯誤、圖表、中斷後變數保留、重啟。

整個模組共用一個核心（啟動要幾秒）。
"""

import threading

import pytest

from notex.mathx.kernel import KernelSession


@pytest.fixture(scope="module")
def kernel():
    k = KernelSession()
    k.start()
    yield k
    k.shutdown()


def test_sympy_result_has_latex(kernel):
    res = kernel.execute("integrate(x*exp(-x), x)")
    assert res.status == "ok"
    latex = res.first("text/latex")
    assert latex is not None and "e^{- x}" in latex


def test_stdout_and_error(kernel):
    res = kernel.execute("print('哈囉')\n1/0")
    assert res.status == "error"
    assert "哈囉" in res.text()
    assert any(o["type"] == "error" and o["ename"] == "ZeroDivisionError" for o in res.outputs)


def test_plot_returns_png(kernel):
    res = kernel.execute("plt.plot([0, 1, 2], [0, 1, 4]); plt.show()")
    assert res.status == "ok"
    assert res.first("image/png")


def test_units(kernel):
    res = kernel.execute("(5 * ureg.kiloohm * 2 * ureg.milliampere).to(ureg.volt)")
    assert res.status == "ok" and "10" in res.text() and "volt" in res.text()


def test_interrupt_keeps_variables(kernel):
    kernel.execute("keep_me = 42")
    timer = threading.Timer(1.5, kernel.interrupt)
    timer.start()
    res = kernel.execute("while True:\n    pass", timeout=20)
    assert res.status == "error"
    assert any(o.get("ename") == "KeyboardInterrupt" for o in res.outputs)
    assert kernel.execute("keep_me + 1").text().strip() == "43"


def test_restart_clears_variables(kernel):
    kernel.execute("gone = 1")
    kernel.restart()
    res = kernel.execute("gone")
    assert res.status == "error"
    # bootstrap 重新跑過，符號還在
    assert kernel.execute("diff(sin(x), x)").text().strip() == "cos(x)"


def test_input_does_not_hang(kernel):
    res = kernel.execute("input('?')", timeout=15)
    assert res.status == "error" and any(o.get("ename") == "StdinNotImplementedError" for o in res.outputs)


def test_huge_output_is_capped(kernel):
    from notex.mathx.kernel import MAX_STREAM_CHARS

    res = kernel.execute("for i in range(60000): print(i, 'abcdefgh')", timeout=60)
    assert res.status == "ok"
    assert len(res.outputs) == 1 and len(res.text()) < MAX_STREAM_CHARS * 1.5


def test_kill_unblocks_execute():
    k = KernelSession(bootstrap="")
    k.start()
    try:
        threading.Timer(1.0, k.kill).start()
        res = k.execute("while True:\n    try:\n        pass\n    except BaseException:\n        pass", timeout=20)
        assert res.status == "error" and res.outputs[-1]["ename"] == "KernelDied"
    finally:
        k.shutdown()


def test_kernel_entry_replaces_broken_std_streams(monkeypatch):
    """打包後從開始功能表開：子行程的 stderr 是無效 handle，flush 會 OSError，要換成 devnull（見 kernel_entry）。"""
    import sys

    from notex.mathx import kernel_entry

    class Broken:
        def flush(self):
            raise OSError(22, "Invalid argument")

        def fileno(self):
            raise OSError(22, "Invalid argument")

    monkeypatch.setattr(sys, "stderr", Broken())
    monkeypatch.setattr(sys, "__stderr__", sys.__stderr__)
    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setattr(sys, "__stdin__", sys.__stdin__)
    good_stdout = sys.stdout
    kernel_entry.ensure_std_streams()
    assert sys.stdout is good_stdout          # 好的不動
    sys.stderr.write("x")
    sys.stderr.flush()
    assert sys.__stderr__ is sys.stderr and sys.stdin.read() == ""
    sys.stderr.close()
    sys.stdin.close()
