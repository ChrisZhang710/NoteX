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
