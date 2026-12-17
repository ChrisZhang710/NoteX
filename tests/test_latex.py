"""LaTeX 排版測試：工程數學常見語法都要能排；切段要正確。"""

import pytest
import sympy as sp
from PySide6.QtGui import QGuiApplication

from notex.mathx.latex import LatexError, Segment, latex_to_svg, render_latex, split_text_math

ENGINEERING_SAMPLES = {
    "分數與根號": r"\frac{-b \pm \sqrt{b^2-4ac}}{2a}",
    "積分": r"\int_0^\infty e^{-st} f(t)\,dt",
    "極限": r"\lim_{s\to\infty} sF(s)",
    "總和": r"\sum_{n=1}^{\infty} \frac{1}{n^2} = \frac{\pi^2}{6}",
    "矩陣 bmatrix": r"A = \begin{bmatrix} 2 & 1 \\ 1 & 3 \end{bmatrix}",
    "矩陣 pmatrix": r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}",
    "分段 cases": r"u(t) = \begin{cases} 0 & t < 0 \\ 1 & t \ge 0 \end{cases}",
    "偏微分": r"\frac{\partial^2 u}{\partial x^2} = \frac{1}{c^2}\frac{\partial^2 u}{\partial t^2}",
    "向量": r"\nabla \times \vec{E} = -\frac{\partial \vec{B}}{\partial t}",
    "希臘字母與上下標": r"\omega_n = \sqrt{k/m},\ \zeta = \frac{c}{2\sqrt{km}}",
    "行列式": r"\det\begin{vmatrix} a & b \\ c & d \end{vmatrix} = ad - bc",
    "對齊 aligned": r"\begin{aligned} x + y &= 3 \\ x - y &= 1 \end{aligned}",
}


@pytest.fixture(scope="module", autouse=True)
def qapp():
    app = QGuiApplication.instance() or QGuiApplication([])
    yield app


@pytest.mark.parametrize("name", list(ENGINEERING_SAMPLES))
def test_engineering_samples_render(name):
    img = render_latex(ENGINEERING_SAMPLES[name], size=24)
    assert img.width() > 10 and img.height() > 10


def test_sympy_output_renders():
    t, s = sp.symbols("t s", positive=True)
    exprs = [
        sp.laplace_transform(sp.sin(t), t, s, noconds=True),
        sp.Matrix([[2, 1], [1, 3]]).eigenvals(),
        sp.Matrix([[1, 2], [3, 4]]).inv(),
        sp.integrate(sp.exp(-t) * t, t),
        sp.Piecewise((0, t < 1), (t, True)),
    ]
    for e in exprs:
        img = render_latex(sp.latex(e), size=20)
        assert img.width() > 10


def test_bad_latex_raises_latex_error():
    with pytest.raises(LatexError):
        latex_to_svg(r"\frac{1}{")


def test_split_text_math():
    segs = split_text_math(r"初值定理 $f(0^+)$ 用在 $$\int x\,dx$$ 價格 \$5")
    assert segs == [
        Segment("text", "初值定理 "),
        Segment("inline", "f(0^+)"),
        Segment("text", " 用在 "),
        Segment("display", r"\int x\,dx"),
        Segment("text", " 價格 $5"),
    ]


def test_unpaired_dollar_is_text():
    assert split_text_math("只有一個 $ 符號") == [Segment("text", "只有一個 $ 符號")]
