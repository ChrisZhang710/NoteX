"""手寫的常微分方程（D51）：y''+4y=0、\\frac{dy}{dx}=y、\\dot{x}+x=\\sin t，可以加初始條件（逗號或換行）。

parse_latex 把 y'' 當成另一個變數、把 dy/dx 裡的 y 當常數（微分變 0），所以自己找出微分記號換成代號，
解析後再換成 SymPy 的微分，交給 dsolve。
"""

from __future__ import annotations

import re

from ..i18n import tr

_PRIMES = re.compile(r"([a-zA-Z])\^(?:\{((?:\\prime\s*)+)\}|(\\prime))")
_ORDER = re.compile(r"([a-zA-Z])\^\{\((\d)\)\}")
_DOTS = re.compile(r"\\(d*)dot(?:\{([a-zA-Z])\}|\s*([a-zA-Z]))")
_FRAC = re.compile(r"\\frac\{d(?:\^\{?(\d)\}?)?\s*([a-zA-Z])(?:\([a-zA-Z]\))?\}\{d\s*([a-zA-Z])(?:\^\{?(\d)\}?)?\}")
_OPER = re.compile(r"\\frac\{d(?:\^\{?(\d)\}?)?\}\{d\s*([a-zA-Z])(?:\^\{?(\d)\}?)?\}([a-zA-Z])(?=[+\-=]|$)")
_PARTIAL = re.compile(r"\\frac\{\\partial(?:\^\{?\d\}?)?\s*[a-zA-Z]\}\{\\partial")
_MARK = re.compile(r"([a-zA-Z])('+)")
_START = re.compile(r"^([a-zA-Z])('*)(?:\\left)?\(([^()=]*?)(?:\\right)?\)=(.+)$")
SLOT = 910  # 佔位代號 \theta_{911} = 一階、\theta_{912} = 二階…


class OdeError(ValueError):
    pass


def _unify(src: str) -> tuple[str, set[str]]:
    """各種微分記號都寫成 y'、y''。回傳（改寫後, 從 d/dx、點記號看出來的自變數）。"""
    variables: set[str] = set()

    def frac(m) -> str:
        if (m.group(1) or "1") != (m.group(4) or "1") or m.group(2) == m.group(3):
            return m.group(0)
        variables.add(m.group(3))
        return m.group(2) + "'" * int(m.group(1) or 1)

    def oper(m) -> str:
        if (m.group(1) or "1") != (m.group(3) or "1") or m.group(2) == m.group(4):
            return m.group(0)
        variables.add(m.group(2))
        return m.group(4) + "'" * int(m.group(1) or 1)

    def dots(m) -> str:
        variables.add("t")
        return (m.group(2) or m.group(3)) + "'" * (len(m.group(1)) + 1)

    s = src.replace("′", "'").replace("″", "''").replace("’", "'")
    s = _PRIMES.sub(lambda m: m.group(1) + "'" * (m.group(2) or m.group(3)).count("prime"), s)
    s = _FRAC.sub(frac, s)
    s = _OPER.sub(oper, s)
    s = _DOTS.sub(dots, s)
    if "=" in s:
        s = _ORDER.sub(lambda m: m.group(1) + "'" * int(m.group(2)), s)
    return s, variables


def has_derivative(src: str) -> bool:
    """有沒有「某個未知函數的微分」（\\frac{d}{dx}x^{3} 這種直接算得出來的不算）。"""
    return bool(_MARK.search(_unify(src)[0]) or _PARTIAL.search(src))


def _rows(s: str) -> list[str]:
    """用換行、分號、大括號外的逗號切開。"""
    out, depth, cur = [], 0, ""
    for ch in s.replace("\\\\", ";").replace("，", ";").replace("、", ";"):
        depth += (ch in "{([") - (ch in "})]")
        if ch == ";" or (ch == "," and depth == 0):
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return [r for r in [*out, cur] if r.strip()]


def solve(src: str, parse) -> str:
    """回傳解的 LaTeX（y = …）。parse：LaTeX → SymPy。解不出來丟 OdeError。"""
    import sympy as sp

    from .solver import abs_logs, tex

    if _PARTIAL.search(src):
        raise OdeError(tr("偏微分方程還不會解"))
    s, variables = _unify(src)
    starts, mains = [], []
    for row in _rows(s):
        m = _START.match(row)
        # y(0)=1 是初始條件；y'(t)=… 是方程式本身
        if m and not re.fullmatch(r"[a-zA-Z]", m.group(3)):
            starts.append(m.groups())
        else:
            mains.append(row)
    names = {m.group(1) for row in mains for m in _MARK.finditer(row)}
    if len(mains) != 1 or len(names) != 1:
        raise OdeError(tr("一次只能解一條微分方程，而且只能有一個未知函數"))
    main, fn = mains[0], names.pop()
    if main.count("=") != 1:
        raise OdeError(tr("微分方程要有一個等號"))
    called = re.findall(rf"{fn}'*(?:\\left)?\(([a-zA-Z])(?:\\right)?\)", main)
    variables |= set(called)
    main = re.sub(rf"({fn}'*)(?:\\left)?\([a-zA-Z](?:\\right)?\)", r"\1", main)
    if len(variables) > 1:
        raise OdeError(tr("一次只能解一條微分方程，而且只能有一個未知函數"))
    main = _MARK.sub(lambda m: rf"\theta_{{{SLOT + len(m.group(2))}}}", main)
    left, right = main.split("=")
    expr = parse(left) - parse(right)
    letters = {sym.name for sym in expr.free_symbols}
    if variables:
        var = variables.pop()
    else:  # 只寫 y''：式子裡有 t 就是 t，不然是 x（未知函數是 x 時一定是 t）
        var = "t" if fn == "x" or ("t" in letters and fn != "t") else "x"
    v = sp.Symbol(var)
    f = sp.Function(fn)(v)
    # 其他字母當正數：y''+ω²y=0 才會寫成 sin、cos，而不是複數指數
    rest = {sym: sp.Symbol(sym.name, positive=True) for sym in expr.free_symbols
            if sym.name not in (var, fn) and not re.fullmatch(rf"theta_\{{{SLOT // 10}\d\}}", sym.name)}
    swap = {sp.Symbol(fn): f, **rest}
    for k in range(1, 10):
        swap[sp.Symbol(f"theta_{{{SLOT + k}}}")] = f.diff(v, k)
    ics = {}
    for name, primes, at, value in starts:
        if name != fn:
            raise OdeError(tr("一次只能解一條微分方程，而且只能有一個未知函數"))
        point = parse(at).subs(rest)
        key = f.subs(v, point) if not primes else f.diff(v, len(primes)).subs(v, point)
        ics[key] = parse(value).subs(rest)
    try:
        found = sp.dsolve(sp.Eq(expr.subs(swap), 0), f, ics=ics or None)
    except (NotImplementedError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise OdeError(tr("這個微分方程找不到公式解")) from exc
    given = {log.args[0] for log in expr.atoms(sp.log)}

    def tidy(value):
        """化簡；乘開之後沒有比較長就用乘開的（C₁e^{-x} + C₂e^{-2x} 比提出公因式好讀）。"""
        short = sp.simplify(value)
        wide = sp.expand_mul(short)
        return abs_logs(wide if len(tex(wide)) <= len(tex(short)) + 12 else short, given)

    parts = []
    for eq in found if isinstance(found, list) else [found]:
        if eq.lhs == f:
            parts.append(f"{fn} = {tex(tidy(eq.rhs))}")
        else:  # 隱函數解
            parts.append(tex(eq.subs(f, sp.Symbol(fn))))
    if not parts:
        raise OdeError(tr("這個微分方程找不到公式解"))
    return r",\; ".join(parts)
