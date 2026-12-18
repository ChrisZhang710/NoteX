"""命題真假判定（mathx/logic.py，經 hw_compute.compute）。"""

import pytest

from notex.mathx import hw_compute, logic


def verdict(tex, mode="auto"):
    r = hw_compute.compute(tex, mode)
    assert r["ok"], r
    assert r["kind"] == "truth", r
    return r


@pytest.mark.parametrize("tex, paste", [
    # 使用者回報的寫法：定義域寫在括號裡
    (r"\forall x(x \in R, x\times0=0)", "T"),
    (r"\forall x\in\mathbb{R}, x^{2}\geq0", "T"),
    (r"\forall x\in\mathbb{R}, x^{2}>0", "F"),
    (r"\exists x\in\mathbb{Z}, x^{2}=2", "F"),
    (r"\exists x\in\mathbb{R}, x^{2}=2", "T"),
    (r"\exists! x\in\mathbb{R}, 2x+1=5", "T"),
    (r"\exists! x\in\mathbb{R}, x^{2}=4", "F"),
    (r"\forall n\in\mathbb{N}, n^{2}\geq n", "T"),
    (r"\forall n\in\mathbb{Z}, n^{2}\in\mathbb{Z}", "T"),
    (r"\sqrt{2}\in\mathbb{Q}", "F"),
    (r"\pi\notin\mathbb{Q}", "T"),
    (r"3>2\land 2>5", "F"),
    (r"3>2\lor 2>5", "T"),
    (r"1>2\Rightarrow 5<0", "T"),
    (r"\neg(1=1)", "F"),
    (r"1<2<3", "T"),
    (r"3<2<5", "F"),
    (r"\sin\frac{\pi}{6}=\frac{1}{2}", "T"),
    (r"\forall x>0, x+\frac{1}{x}\geq2", "T"),
    (r"\forall x\in[0,1], x^{2}\leq x", "T"),
    (r"\forall x\in\{1,2,3\}, x<4", "T"),
    (r"\forall x\in\mathbb{R}, \sin^{2}x+\cos^{2}x=1", "T"),
    (r"\mathbb{N}\subseteq\mathbb{Z}", "T"),
    (r"\forall x,y\in\mathbb{R}, (x+y)^{2}=x^{2}+2xy+y^{2}", "T"),
    (r"\forall x\in\mathbb{R}\exists y\in\mathbb{R}, x+y=0", "T"),
    (r"\exists y\in\mathbb{R}\forall x\in\mathbb{R}, x+y=0", "F"),
    (r"\forall x\in\mathbb{R}\exists y\in\mathbb{R}, xy=1", "F"),
    (r"\exists x\in\mathbb{R}\forall y\in\mathbb{R}, xy=0", "T"),
    ("∀x∈ℝ, x·0=0", "T"),                                 # 打字輸入 Unicode 也可以
])
def test_truth(tex, paste):
    assert verdict(tex)["paste"] == paste


def test_counterexample_and_example_are_shown():
    assert "反例：$x = 0$" in verdict(r"\forall x\in\mathbb{R}, x^{2}>0")["display"]
    assert "例如：" in verdict(r"\exists x\in\mathbb{R}, x^{2}=2")["display"]
    r = verdict(r"\forall x,y\in\mathbb{R}, x<y\Rightarrow x^{2}<y^{2}")
    assert r["paste"] == "F" and "$x = " in r["display"] and "$y = " in r["display"]


def test_free_variables_mean_any_real():
    r = verdict(r"(x+1)^{2}=x^{2}+2x+1", "truth")
    assert r["paste"] == "T" and "視為任意實數" in r["display"]
    assert verdict(r"x^{2}\geq x", "truth")["paste"] == "F"


def test_sampling_only_is_marked_unsure():
    r = verdict(r"\forall a,b\in\mathbb{R}, |a+b|\leq|a|+|b|")
    assert r["value"] is True
    assert r["paste"] in ("T", "T?")
    if r["paste"] == "T?":
        assert "大概" in r["display"] and not r["sure"]


def test_auto_keeps_old_behaviour():
    assert hw_compute.compute("x+1=4")["paste"] == "$x = 3$"
    assert hw_compute.compute("5+2=")["paste"] == "$7$"
    assert hw_compute.compute(r"\int_{0}^{1}x^{2}dx")["kind"] == "value"   # \int 不是 \in
    assert hw_compute.compute(r"\lim_{x\to0}\frac{\sin x}{x}=")["paste"] == "$1$"  # \to 在下標裡不是「推得」
    assert hw_compute.compute(r"x^{2}+1>0")["paste"] == r"$x \in \mathbb{R}$"


@pytest.mark.parametrize("tex", [r"\forall x", r"\forall x\in\mathbb{R}", r"x\in", r"\forall x\in\mathbb{R}, x^{2}"])
def test_bad_propositions_explain(tex):
    r = hw_compute.compute(tex, "truth")
    assert not r["ok"] and "命題" in r["error"]


def test_detection_helpers():
    assert logic.looks_logical(r"\forall x")
    assert logic.looks_logical(r"x\in\mathbb{Z}")
    assert not logic.looks_logical(r"\int_0^1 x dx")
    assert not logic.looks_logical(r"\infty")
