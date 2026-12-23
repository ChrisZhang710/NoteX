"""手寫計算不能默默算錯（D51）：漏解、讀錯寫法、把「不會解」說成「無解」。"""

import pytest

from notex.mathx import hw_compute, ode, solver


def _paste(tex):
    r = hw_compute.compute(tex)
    assert r["ok"], r
    return r["paste"].strip("$").removeprefix("= ")


@pytest.mark.parametrize("tex, want", [
    (r"|x-1|=3", r"x = -2,\; 4"),
    (r"x^{2}=|x|", r"x = -1,\; 0,\; 1"),
    (r"|x-1|=|x+2|", r"x = - \frac{1}{2}"),
    (r"|x-1|+|x+1|=2", r"x \in \left[-1, 1\right]"),
    (r"|x|=-1", "無解"),
    (r"e^{x}=3x", r"x \approx 0.61906129,\; 1.5121346"),
    (r"2^{x}=x^{2}", r"x = 2,\; 4,\; x \approx -0.7666647"),
    (r"\cos x=x", r"x \approx 0.73908513"),
    (r"e^{x}=x", "沒有實數解"),
    (r"\frac{x^{2}-1}{x-1}=2", "無解"),                 # x=1 時分母是 0
    (r"x^{2}+1=0", r"x = - i,\; i"),
    (r"0.5x=1.2", "x = 2.4"),
    (r"x=y=2", r"x = 2,\; y = 2"),
    (r"V=IR", r"I = \frac{V}{R}"),
    (r"x!=6", "x = 3"),
    (r"\begin{cases}|x|+y=3\\x-y=1\end{cases}", r"x = 2,\; y = 1"),
    (r"\begin{cases}x^{2}+y^{2}=4\\y=e^{x}\end{cases}",
     r"x \approx -1.9953732,\; y \approx 0.13596291\quad / \quad x \approx 0.63926307,\; y \approx 1.8950838"),
])
def test_equations_keep_every_solution(tex, want):
    assert _paste(tex) == want


def test_quintic_has_a_real_root():
    assert _paste("x^{5}-x-1=0").startswith(r"x \approx 1.167304,\; -0.76488443")


@pytest.mark.parametrize("tex, want", [
    (r"\sin x=\frac{1}{2}", r"\frac{\pi}{6} + 2 \pi n,\; \frac{5 \pi}{6} + 2 \pi n"),
    (r"\tan x=1", r"\frac{\pi}{4} + \pi n"),
    (r"\cos x=0", r"\frac{\pi}{2} + \pi n"),
    (r"2\sin^{2}x-\sin x-1=0", r"\frac{\pi}{2} + \frac{2 \pi n}{3}"),  # solveset 自己會漏掉兩個根
    (r"\sin x=\frac{1}{3}",
     r"\arcsin{\left(\frac{1}{3} \right)} + 2 \pi n,\; \pi - \arcsin{\left(\frac{1}{3} \right)} + 2 \pi n"),
    (r"\sin 3x=\cos 2x", r"\frac{\pi}{10} + \frac{2 \pi n}{5}"),            # 公式解會跑好幾十秒：靠數值掃描還原
    (r"\sin x^{\circ}=\frac{1}{2}", r"30 + 360 n,\; 150 + 360 n"),
])
def test_trig_equations_give_the_general_solution(tex, want):
    assert _paste(tex) == rf"x = {want}\;\;(n \in \mathbb{{Z}})"


def test_general_solutions_really_solve_the_equation():
    import sympy as sp

    x = sp.Symbol("x")
    for expr in (sp.sin(2 * x) - sp.cos(x), sp.sin(3 * x) - sp.cos(x) / 2, sp.cos(2 * x) - sp.cos(x)):
        roots = solver.real_roots(expr, x, 0.0, 6.28)
        assert len(roots) >= 3 and all(abs(expr.subs(x, r).evalf()) < 1e-6 for r in roots)


def test_possible_missing_solutions_are_mentioned_but_not_pasted():
    r = hw_compute.compute(r"x\sin x=0")
    assert "可能還有其他解" in r["display"] and "可能" not in r["paste"] + r["full"]
    assert "可能" not in hw_compute.compute("x^{2}-5x+6=0")["display"]


def test_cannot_solve_is_not_no_solution():
    r = hw_compute.compute(r"\begin{cases}e^{x}+y=2\\xy=1\end{cases}")
    assert not r["ok"] and "沒有公式解" in r["error"]


def test_identity_is_true_not_unsolvable():
    assert hw_compute.compute(r"\sin^{2}x+\cos^{2}x=1")["paste"] == "T"


@pytest.mark.parametrize("tex, want", [
    (r"2\frac{1}{2}", r"\frac{5}{2}"),                  # 帶分數
    (r"3\frac{1}{4}+1", r"\frac{17}{4}"),
    (r"2\frac{x}{3}", r"\frac{2 x}{3}"),                # 不是帶分數：照樣相乘
    (r"2\frac{3}{2}", "3"),
    (r"x^{2}\frac{1}{3}", r"\frac{x^{2}}{3}"),
    (r"\sin 30^{\circ}", r"\frac{1}{2}"),
    (r"\sin 30°", r"\frac{1}{2}"),
    (r"50\%\times 80", "40"),
    (r"C_{2}^{5}", "10"), (r"C^{5}_{2}", "10"), (r"P_{2}^{5}", "20"), (r"{}_{5}C_{2}", "10"),
    (r"C_{1}^{2}+x", "C_{1}^{2} + x"),                  # 有別的變數：C₁ 的平方，不是組合
    (r"\log 100", "2"),
    (r"\ln 5", r"\ln{\left(5 \right)} \approx 1.6094379"),
    (r"\frac{d^{2}}{dx^{2}}x^{3}", "6 x"),
    (r"\frac{\partial^{2}}{\partial x\partial y}(x^{2}y^{3})", "6 x y^{2}"),
    (r"\mathcal{L}\{t\}", r"\frac{1}{s^{2}}"),
    (r"\mathcal{L}\left\{e^{-2t}\sin 3t\right\}", r"\frac{3}{\left(s + 2\right)^{2} + 9}"),
    (r"\mathcal{L}^{-1}\{\frac{1}{s^{2}+4}\}", r"\frac{\sin{\left(2 t \right)}}{2}"),
    (r"\mathcal{L}^{-1}\{\frac{e^{-2s}}{s}\}", r"u{\left(t - 2 \right)}"),
    (r"\int x^{2}dx", r"\frac{x^{3}}{3} + C"),
    (r"\int\frac{1}{x}dx", r"\ln{\left(\left|{x}\right| \right)} + C"),
    (r"\int\ln xdx", r"x \left(\ln{\left(x \right)} - 1\right) + C"),
    (r"\int_{0}^{1}xdx", r"\frac{1}{2}"),
    (r"\frac{1}{0}", "沒有定義"),
    (r"\lim_{x\to 0}\frac{1}{x}", "極限不存在"), (r"\lim_{x\to 0}\frac{|x|}{x}", "極限不存在"),
    (r"\lim_{x\to\infty}\sin x", "極限不存在"),
    (r"\int_{-1}^{1}\frac{1}{x}dx", "積分發散"),
])
def test_notation(tex, want):
    assert _paste(tex) == want


@pytest.mark.parametrize("tex, want", [
    (r"y''+4y=0", r"y = C_{1} \sin{\left(2 x \right)} + C_{2} \cos{\left(2 x \right)}"),
    (r"y^{\prime\prime}+3y^{\prime}+2y=0", r"y = C_{1} e^{- x} + C_{2} e^{- 2 x}"),
    (r"\frac{dy}{dx}=y", r"y = C_{1} e^{x}"),
    (r"\ddot{x}+\omega^{2}x=0", r"x = C_{1} \sin{\left(\omega t \right)} + C_{2} \cos{\left(\omega t \right)}"),
    (r"L\frac{di}{dt}+Ri=V", r"i = C_{1} e^{- \frac{R t}{L}} + \frac{V}{R}"),   # i 是電流，不是虛數
    (r"y''+y=0,y(0)=1,y'(0)=0", r"y = \cos{\left(x \right)}"),
    (r"\begin{cases}y'=2y\\y(0)=3\end{cases}", r"y = 3 e^{2 x}"),
])
def test_differential_equations(tex, want):
    assert _paste(tex) == want
    assert hw_compute._imaginary_i[0]


def test_ode_errors_are_readable():
    for tex, word in ((r"x'=y,y'=x", "一條"), (r"\frac{\partial u}{\partial t}=u", "偏微分"), (r"\frac{dy}{dx}", "等號")):
        r = hw_compute.compute(tex)
        assert not r["ok"] and word in r["error"], r
    assert not ode.has_derivative(r"\frac{d}{dx}(x^{3})")


def test_unknown_command_is_an_error_not_garbage():
    assert "mathcal" in hw_compute.compute(r"\mathcal{F}\{t\}")["error"]
    # 以前 tr() 的參數撞名，這句會變成「multiple values for argument」
    assert "看不懂「" in hw_compute.compute(r"\begin{bmatrix}1\\2\end{bmatrix}+)")["error"]


def test_long_answers_wrap_instead_of_being_cut_off():
    from notex.mathx.latex import split_answer
    from notex.ui.ink import layout_rich

    lay = layout_rich(hw_compute.compute(r"\sin 2x=\cos x")["display"], 17, 300)
    assert lay.width <= 300 and max(i.x + i.w for i in lay.items) <= 300
    assert len([i for i in lay.items if i.kind == "math"]) == 6      # 算式、四個解、(n ∈ ℤ) 都在
    assert layout_rich(r"$\frac{aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}{b}$", 17, 100).width <= 100   # 斷不開：縮小
    assert split_answer(r"f(\frac{a,\; b}{c}),\; d") == [r"f(\frac{a,\; b}{c}),", "d"]
