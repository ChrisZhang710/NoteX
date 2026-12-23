"""解方程式：解析解＋數值對帳，不要默默漏掉答案（D51）。

SymPy 的 solve／solveset 會漏解而且不會說：|x-1|=3 在複數變數下直接放棄、2sin²x-sin x-1=0 的 solveset 少兩個根、
超越方程式只給一個分支。所以只有一個未知數（沒有其他字母）、又不是多項式時，另外在實數線上掃描一次，
掃到而解析解沒有的根會補上；沒辦法保證找齊時 note 會寫「可能還有其他解」。

solve_one、solve_system 回傳 Solved；解不出來丟 CannotSolve（訊息給使用者看），真的無解才是 Solved(latex="")。
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from fractions import Fraction

from ..i18n import tr

UGLY = 90          # 一個根的 LaTeX 比這個長（卡爾達諾公式那種）就改顯示小數
MAX_SHOWN = 8      # 數值解最多列幾個（離 0 最近的）
SPAN = 30.0        # 有三角函數時掃描的範圍；沒有的話外面再掃到 FAR
FAR = 1000.0


class CannotSolve(ValueError):
    pass


@dataclass
class Solved:
    latex: str        # 「x = 2,\; 3」；空字串 = 無解
    note: str = ""    # 只給確認畫面看的提醒（不會貼到書頁）


def tex(value) -> str:
    """SymPy → LaTeX；自然對數寫成 \\ln（輸入的 \\log 是常用對數，兩個不能長得一樣）。"""
    import sympy as sp

    return sp.latex(value, ln_notation=True, inv_trig_style="full")


def number(value) -> str:
    """8 位有效數字（實數或複數）。"""
    c = complex(value)
    if abs(c.imag) <= 1e-12 * max(1.0, abs(c)):
        text = f"{c.real:.8g}"
        if "e" in text:
            head, power = text.split("e")
            return rf"{head} \cdot 10^{{{int(power)}}}"
        return text
    sign = "-" if c.imag < 0 else "+"
    size = f"{number(abs(c.imag))} i"
    if abs(c.real) <= 1e-12 * abs(c):
        return f"- {size}" if c.imag < 0 else size
    return f"{number(c.real)} {sign} {size}"


def abs_logs(value, given=()):
    """積分積出來的 ln 要加絕對值：ln x → ln|x|。given：題目本來就有的 ln 的內容，照原樣。"""
    import sympy as sp

    real = {s: sp.Symbol(s.name, real=True) for s in value.free_symbols}

    def fix(*a):
        if len(a) != 1 or a[0] in given or a[0].has(sp.I) or not a[0].free_symbols or a[0].subs(real).is_nonnegative:
            return sp.log(*a)
        return sp.log(sp.Abs(a[0]))

    return value.replace(sp.log, fix)


# ── 數值掃描 ──────────────────────────────────────────────────────────

def real_roots(expr, x, lo: float | None = None, hi: float | None = None) -> list[float]:
    """expr = 0 在 [lo, hi]（沒給就是整條實數線的常用範圍）的實根：變號的用二分，碰到軸又彈回去的用極小值。"""
    import numpy as np
    import sympy as sp
    from scipy.optimize import brentq, minimize_scalar

    raw = sp.lambdify(x, expr, "numpy")

    def f(v):
        with np.errstate(all="ignore"):
            try:
                out = np.asarray(raw(v))
            except (TypeError, ValueError, ZeroDivisionError, OverflowError, AttributeError):
                return np.full(np.shape(v), np.nan)
        out = np.broadcast_to(out, np.shape(v))
        if np.iscomplexobj(out):
            out = np.where(np.abs(out.imag) < 1e-12, out.real, np.nan)
        out = out.astype(float)
        return np.where(np.isfinite(out), out, np.nan)

    if lo is None or hi is None:
        grid = np.linspace(-SPAN, SPAN, 12011)  # 點數選不整除的，極點比較不會剛好落在格點上
        if not expr.has(sp.functions.elementary.trigonometric.TrigonometricFunction):
            far = np.geomspace(SPAN, FAR, 3000)[1:]
            grid = np.concatenate([-far[::-1], grid, far])
    else:
        grid = np.linspace(lo, hi, 6007)
    vals = f(grid)
    found: list[float] = []

    def one(v: float) -> float:
        return float(f(np.float64(v)))

    zero = vals == 0
    for i in np.flatnonzero(zero):  # 一整段都是 0 是數值下溢（e^x 在很左邊），不是根
        if not (i > 0 and zero[i - 1]) and not (i + 1 < len(grid) and zero[i + 1]):
            found.append(float(grid[i]))
    a, b = vals[:-1], vals[1:]
    sign = np.sign(vals)
    for i in np.flatnonzero(sign[:-1] * sign[1:] < 0):
        try:
            r = brentq(one, grid[i], grid[i + 1], xtol=1e-14, rtol=1e-14, maxiter=200)
        except (ValueError, RuntimeError):
            continue
        if abs(one(r)) <= 1e-7 * max(1.0, min(abs(a[i]), abs(b[i]))):  # 極點也會變號，但函數值很大
            found.append(r)
    mag = np.abs(vals)
    mid = mag[1:-1]
    dips = np.flatnonzero((mid < mag[:-2]) & (mid <= mag[2:]) & (sign[:-2] * sign[2:] > 0) & (mid > 0)) + 1
    for i in dips[np.argsort(mag[dips])][:200]:
        got = minimize_scalar(lambda v: abs(one(v)), bounds=(grid[i - 1], grid[i + 1]), method="bounded",
                              options={"xatol": 1e-13})
        # 真的碰到 0：函數值要比旁邊的格點小非常多（e^{-x²} 那種只是很小的不算）
        if got.fun <= 1e-9 * max(mag[i - 1], mag[i + 1]) and got.fun < 1e-9:
            found.append(float(got.x))
    out: list[float] = []
    for r in sorted(found):
        if not out or abs(r - out[-1]) > 1e-7 * max(1.0, abs(r)):
            out.append(0.0 if abs(r) < 1e-12 else r)
    return out


def _tidy(expr, x, r: float, unit=None):
    """數值根其實是漂亮的數（1/2、π/6）就還原成精確值；要代回去真的等於 0 才算。"""
    import sympy as sp

    for base in ([unit] if unit is not None else []) + [sp.Integer(1)]:
        q = sp.nsimplify(r / float(base), rational=True, tolerance=1e-9)
        if q.q <= 60 and abs(float(q * base) - r) < 1e-7 * max(1.0, abs(r)):
            try:  # 40 位精度代回去（simplify 遇到 sin(3π/7) 之類會化簡很久）
                if abs(complex(expr.subs(x, q * base).evalf(40))) < 1e-30:
                    return q * base
            except (TypeError, ValueError):
                pass
    return None


# ── 一條方程式 ────────────────────────────────────────────────────────

def _is_real(v) -> bool:
    try:
        c = complex(v)
    except (TypeError, ValueError):
        return False
    return abs(c.imag) <= 1e-10 * max(1.0, abs(c))


def _holds(expr, x, v) -> bool:
    """代回去檢查；算不出數字（還有其他字母）就相信它。"""
    try:
        left, size = abs(complex(expr.subs(x, v).evalf(20))), abs(complex(v))
    except (TypeError, ValueError):
        return True
    return math.isnan(left) or left < 1e-6 * max(1.0, size ** 2)


def _in_hole(expr, x, r: float) -> bool:
    """(x²-1)/(x-1)=2 的 x=1：旁邊看起來是根，可是分母是 0，式子在那裡沒有定義。"""
    import sympy as sp

    try:
        return abs(complex(sp.denom(sp.together(expr)).subs(x, r).evalf())) < 1e-6
    except (TypeError, ValueError):
        return False


def _ugly(v) -> bool:
    import sympy as sp

    return v.has(sp.LambertW, sp.CRootOf) or len(tex(v)) > UGLY


def _with_abs(eqs):
    """有絕對值時把變數當實數，SymPy 才解得出來（畫出來的名字一樣）。"""
    import sympy as sp

    if not any(e.has(sp.Abs, sp.sign, sp.Max, sp.Min) for e in eqs):
        return eqs, {}
    swap = {s: sp.Symbol(s.name, real=True) for e in eqs for s in e.free_symbols}
    return [e.subs(swap) for e in eqs], swap


def _whole_range(expr, x) -> str:
    """|x-1|+|x+1|=2 這種整段都是解的：回傳「x \\in [-1, 1]」；解是一個個點就回傳空字串。"""
    import sympy as sp

    try:
        found = sp.solveset(expr, x, sp.S.Reals)
    except Exception:
        found = None
    if isinstance(found, sp.Interval | sp.Union) and found.atoms(sp.Interval) and not found.atoms(sp.ConditionSet):
        return rf"{tex(x)} \in {tex(found)}"
    checks = [sp.Rational(k, 7) for k in range(-70, 71)]
    if sum(expr.subs(x, c) == 0 for c in checks) > 8:
        raise CannotSolve(tr("有無限多個解（一整段範圍），請改用不等式分段來看"))
    return ""


def _exact(expr, x):
    """solve 的解；做不到回傳 None（和「無解」的空串列不同）。"""
    import sympy as sp

    try:
        found = sp.solve(expr, x)
    except (NotImplementedError, TypeError, ValueError, AttributeError, sp.PolynomialError):
        return None
    if not isinstance(found, list) or any(not isinstance(v, sp.Expr) for v in found):
        return None
    if any(v.has(x) or v.has(sp.nan, sp.zoo) for v in found):
        return None
    return [v for v in found if _holds(expr, x, v)]


def _joined(name: str, exact: list[str], approx: list[str]) -> str:
    parts = []
    if exact:
        parts.append(f"{name} = " + r",\; ".join(exact))
    if approx:
        parts.append(f"{name} \\approx " + r",\; ".join(approx))
    return r",\; ".join(parts)


def _exact_text(v, decimal: bool) -> str | None:
    """精確值怎麼寫；None = 要改寫成約等於的小數。decimal：題目用小數，答案也用小數。"""
    if not v.is_number:
        return tex(v)
    if decimal and not v.is_Integer:
        short = number(v)
        return short if v.is_Rational and "cdot" not in short and Fraction(short) == Fraction(v.p, v.q) else None
    return None if _ugly(v) else tex(v)


def _rational(eqs) -> tuple[list, bool]:
    """小數換成分數再解（浮點數會讓 SymPy 冒出 1e-27 i 這種雜訊）。回傳（方程式, 題目有沒有小數）。"""
    import sympy as sp

    if not any(e.has(sp.Float) for e in eqs):
        return eqs, False
    return [sp.nsimplify(e, rational=True) for e in eqs], True


def _show(x, values, extra=(), decimal: bool = False) -> str:
    """exact 的值照寫；太醜或沒有公式的改小數。extra：只有數值的根。"""
    texts = [(v, _exact_text(v, decimal)) for v in values]
    exact = [t for _, t in texts if t is not None]
    rough = [complex(v) for v, t in texts if t is None] + [complex(r) for r in extra]
    rough.sort(key=lambda c: (abs(c.imag) > 1e-10 * max(1.0, abs(c)), c.real, c.imag))
    return _joined(tex(x), exact, [number(c) for c in rough])


def _one_angle(expr) -> bool:
    """三角函數的角度都一樣（sin x、cos x）。sin 2x = cos 3x 這種混合的，SymPy 的公式解會跑很久又很醜。"""
    import sympy as sp

    kind = sp.functions.elementary.trigonometric.TrigonometricFunction
    return len({f.args[0] for f in expr.atoms(kind)}) <= 1


def _periodic(expr, x, period, decimal: bool) -> Solved:
    """週期函數：找齊一個週期 [0, P) 裡的根，寫成通解。

    根的個數以數值掃描為準（SymPy 的 solveset 會漏），再把每個根還原成精確值：
    先試 π 的倍數，不行才請 solve 給公式（asin(1/3)），都沒有就用小數。
    """
    import sympy as sp

    p = float(period)
    n = sp.Symbol("k" if x.name == "n" else "n")

    def apart(a: float, b: float) -> float:
        d = abs(a - b) % p
        return min(d, p - d)

    found: list[float] = []
    for r in real_roots(expr, x, -p * 1e-3, p * (1 + 1e-3)):  # 兩端多看一點，0 才不會漏
        r = 0.0 if apart(r, 0.0) < 1e-7 * p else r % p
        if all(apart(r, k) > 1e-6 * p for k in found) and not _in_hole(expr, x, r):
            found.append(r)
    known: dict[float, object] = {r: _tidy(expr, x, r, sp.pi) for r in found}
    if (not found or None in known.values()) and _one_angle(expr):
        for v in _exact(expr, x) or []:
            if not v.is_number or not _is_real(v):
                continue
            turns = math.floor(complex(v).real / p + 1e-9)
            v = v - turns * period
            near = [r for r in known if apart(r, complex(v).real) < 1e-6 * p]
            if not near:
                known[complex(v).real] = v
            elif known[near[0]] is None:
                known[near[0]] = v
    rough = [r for r, v in known.items() if v is None]
    if not known:
        return Solved("", tr("沒有實數解"))
    for m in (6, 5, 4, 3, 2):  # 根每隔 P/m 就重複（cos x = 0）：合併成一條通解
        step = p / m
        if len(known) % m == 0 and all(
                any(abs((r + step) % p - k) < 1e-6 * p or p - abs((r + step) % p - k) < 1e-6 * p for k in known)
                for r in known):
            period, p = period / m, step
            known = {r: v for r, v in known.items() if r < step * (1 - 1e-7)}
            rough = [r for r in rough if r in known]
            break
    turn = tex(sp.nsimplify(period) * n)
    exact, approx = [], []
    for r in sorted(known):
        if r in rough or _exact_text(known[r], decimal) is None:
            approx.append(f"{number(r)} + {turn}")
        else:
            exact.append(turn if r < 1e-12 else f"{tex(known[r])} + {turn}")
    return Solved(_joined(tex(x), exact, approx) + rf"\;\;({n.name} \in \mathbb{{Z}})")


def is_identity(expr) -> bool:
    """對任何值都成立（sin²x+cos²x-1）。先代幾個數，都是 0 才花時間化簡。"""
    import sympy as sp

    free = sorted(expr.free_symbols, key=str)
    for seed in (0.37, 1.93, 2.71):
        try:
            v = complex(expr.subs({s: sp.Float(seed + 0.61 * i) for i, s in enumerate(free)}).evalf())
        except (TypeError, ValueError):
            return False
        if not abs(v) < 1e-9:
            return False
    return sp.simplify(expr) == 0


def solve_one(expr, x) -> Solved:
    """expr = 0 解出 x。"""
    import sympy as sp

    (expr,), decimal = _rational([expr])
    (expr,), swap = _with_abs([expr])
    x = swap.get(x, x)
    if expr.free_symbols != {x}:  # 還有其他字母：只能靠解析解
        found = _exact(expr, x)
        if found is None:
            raise CannotSolve(tr("找不到公式解；式子裡還有其他字母，也沒辦法用數值解"))
        trig = expr.has(sp.functions.elementary.trigonometric.TrigonometricFunction)
        return Solved(f"{tex(x)} = " + r",\; ".join(tex(v) for v in found) if found else "",
                      tr("可能還有其他解") if trig and found else "")
    if expr.is_polynomial(x):
        found = _exact(expr, x)
        if found is None or not found:
            found = [sp.sympify(v) for v in sp.Poly(expr, x).nroots(n=15)]
            return Solved(_show(x, [], found))
        return Solved(_show(x, found, decimal=decimal))
    if expr.has(sp.functions.elementary.trigonometric.TrigonometricFunction):
        try:
            period = sp.periodicity(expr, x)
        except Exception:
            period = None
        if period is not None and period.is_number and period.is_positive:
            return _periodic(expr, x, period, decimal)
    if swap:
        span = _whole_range(expr, x)
        if span:
            return Solved(span)
    if expr.has(sp.factorial, sp.binomial):  # x!=6、C(n,2)=10：未知數是整數，一個個試
        whole = [sp.Integer(k) for k in range(61) if expr.subs(x, k) == 0]
        if not whole:
            raise CannotSolve(tr("0 到 60 的整數裡沒有找到解"))
        return Solved(_show(x, whole))
    trig = expr.has(sp.functions.elementary.trigonometric.TrigonometricFunction)
    exact = _exact(expr, x) if _one_angle(expr) else None
    algebraic = expr.is_algebraic_expr(x) and not swap
    real = [v for v in exact or [] if _is_real(v)]
    values = list(exact or []) if algebraic or not real else real  # e^{2x}=5 的複數分支不列
    if not real and values and (swap or any(v.has(sp.LambertW) for v in values)):
        values = []  # 只有複數根，而且是無限多個裡的一個
    missed = []
    for r in real_roots(expr, x):
        if not any(abs(complex(v).real - r) < 1e-6 * max(1.0, abs(r)) for v in real) \
                and not _in_hole(expr, x, r):
            missed.append(r)
    extra = []
    for r in sorted(missed, key=abs):
        nice = _tidy(expr, x, r, sp.pi if expr.has(sp.sin, sp.cos, sp.tan) else None)
        if nice is None:
            extra.append(r)
        else:
            values.append(nice)
    if not values and not extra:
        if exact is None:
            raise CannotSolve(tr("沒有公式解，用數值找也沒有找到實數解"))
        return Solved("", tr("沒有實數解") if exact else "")
    more = len(extra) > MAX_SHOWN
    if len(values) > MAX_SHOWN:
        values, more = sorted(values, key=lambda v: abs(complex(v)))[:MAX_SHOWN], True
    lossy = exact is None or bool(extra) or more or trig or any(v.has(sp.LambertW) for v in values)
    if all(v.is_number for v in values) and all(_is_real(v) for v in values):
        values.sort(key=lambda v: float(complex(v).real))
    return Solved(_show(x, values, sorted(extra[:MAX_SHOWN]), decimal), tr("可能還有其他解") if lossy else "")


# ── 聯立 ──────────────────────────────────────────────────────────────

def _numeric_system(eqs, syms) -> list[dict]:
    """從一組起點各跑一次牛頓法，收集不同的實數解。"""
    import sympy as sp

    found: list[dict] = []
    points = (0.5, -0.7, 2.1, -2.6, 5.3) if len(syms) <= 2 else (0.6, -1.3, 2.7)
    for start in itertools.islice(itertools.product(points, repeat=len(syms)), 40):
        try:
            got = sp.nsolve(eqs, syms, start, maxsteps=40)
        except Exception:  # 這個起點不收斂：換下一個
            continue
        vals = [complex(v) for v in got]
        if any(abs(v.imag) > 1e-9 for v in vals):
            continue
        vals = [0.0 if abs(v.real) < 1e-10 else v.real for v in vals]
        if not any(all(abs(a - b) < 1e-6 * max(1.0, abs(a)) for a, b in zip(vals, old.values(), strict=True))
                   for old in found):
            found.append(dict(zip(syms, vals, strict=True)))
    return sorted(found, key=lambda d: list(d.values()))


def solve_system(eqs, syms) -> Solved:
    import sympy as sp

    eqs, decimal = _rational(eqs)
    eqs, swap = _with_abs(eqs)
    syms = [swap.get(s, s) for s in syms]
    try:
        sols = sp.solve(eqs, syms, dict=True)
        failed = False
    except (NotImplementedError, TypeError, ValueError, AttributeError):
        sols, failed = [], True
    free = set().union(*(e.free_symbols for e in eqs))
    polynomial = all(e.is_polynomial(*syms) for e in eqs)
    trig = any(e.has(sp.functions.elementary.trigonometric.TrigonometricFunction) for e in eqs)
    if failed or (not sols and not polynomial):
        if free == set(syms) and len(eqs) == len(syms):
            rough = _numeric_system(eqs, syms)
            if rough:
                text = r"\quad / \quad ".join(
                    r",\; ".join(f"{tex(k)} \\approx {number(v)}" for k, v in sol.items()) for sol in rough[:MAX_SHOWN])
                return Solved(text, tr("可能還有其他解"))
        raise CannotSolve(tr("這組聯立方程式沒有公式解，用數值找也沒有找到"))
    parts = []
    for sol in sols:
        row = []
        for k, v in sol.items():
            text = _exact_text(v, decimal)
            row.append(f"{tex(k)} \\approx {number(v)}" if text is None else f"{tex(k)} = {text}")
        parts.append(r",\; ".join(row))
    return Solved(r"\quad / \quad ".join(parts), tr("可能還有其他解") if trig else "")
