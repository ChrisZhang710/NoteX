"""parse_latex 讀錯或讀不懂的寫法，先改寫成它懂的（D51）。由 hw_compute._parse 呼叫，畫面上的算式照使用者寫的樣子。

- 帶分數 2\\frac{1}{2} → 2+1/2（parse_latex 當成相乘）
- 角度 30^{\\circ} → 30π/180；百分比 50\\% → 50/100
- 組合 C^{5}_{2}、排列 P^{5}_{2}
- \\log 沒寫底數 → 常用對數（自然對數寫 \\ln）
- \\frac{d^{2}}{dx^{2}} → 連微兩次（parse_latex 當成分數）
- 拉氏轉換 \\mathcal{L}\\{…\\}、反轉換 \\mathcal{L}^{-1}\\{…\\}：先算好，用代號 \\theta_{901} 佔位，解析後換回來
"""

from __future__ import annotations

import re

from ..i18n import tr

_NUM = r"\d+(?:\.\d+)?"
_MIXED = re.compile(r"(?<![\d.^_a-zA-Z)])(\d+)(\\frac(?:\{(\d+)\}\{(\d+)\}|(\d)(\d)))")
_DEGREE = re.compile(rf"({_NUM}|\\[a-z]+|[a-zA-Z]|\\left\([^()]*\\right\)|\([^()]*\))\^(?:\{{\\circ\s*\}}|\\circ(?![a-z])\s?)")
_PERCENT = re.compile(rf"({_NUM})\\%")
_ARG = r"(?:\{(\w+)\}|(\w))"
_CHOOSE = re.compile(rf"(?<![a-zA-Z\\])([CP])(?:_{_ARG}\^{_ARG}|\^{_ARG}_{_ARG})")
_PRE_CHOOSE = re.compile(rf"(?:\{{\}}|(?<![\w}}\)]))_{_ARG}([CP])_{_ARG}")
_LOG = re.compile(r"\\log(?![a-zA-Z])(?!\s*_)")
_D = r"(?:d|\\partial)"
_HIGHER = re.compile(rf"\\frac\{{({_D})\^\{{?(\d)\}}?\}}\{{((?:\s*{_D}\s*[a-zA-Z](?:\^\{{?\d\}}?)?)+)\}}")
_EACH_D = re.compile(rf"{_D}\s*([a-zA-Z])(?:\^\{{?(\d)\}}?)?")
_LAPLACE = re.compile(r"(?:\\(?:mathcal|mathscr|mathfrak|mathbb|mathbf|mathrm)\s*\{?L\}?|(?<![a-zA-Z\\_{])L(?=(?:\^\{-1\})?(?:\\left)?\\\{))"
                      r"(\^\{-1\})?(?:\\left)?\s*(\\\{|\\lbrace|\[|\()")
_CLOSE = {"\\{": "\\}", "\\lbrace": "\\rbrace", "[": "]", "(": ")"}
class Unreadable(ValueError):
    """看不懂或算不出來，訊息直接給使用者看。"""


SLOT = 900  # 佔位代號 \theta_{901} 起

_GREEK = {"alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa", "lambda", "mu", "nu",
          "xi", "omicron", "pi", "rho", "sigma", "tau", "upsilon", "phi", "chi", "psi", "omega"}
_NAMES = _GREEK | {g.capitalize() for g in _GREEK} | {"var" + g for g in _GREEK} | {"hbar", "ell"}


def _mixed(m) -> str:
    top, bottom = (int(m.group(3) or m.group(5)), int(m.group(4) or m.group(6)))
    return f"({m.group(1)}+{m.group(2)})" if 0 < top < bottom else m.group(0)


def _choose(s: str) -> str:
    """C^5_2。數字的情況要整個式子沒有別的字母才算（不然 C_1^2 可能是常數 C₁ 的平方）；C^n_k 一定是組合。"""
    bare = re.sub(r"\\[a-zA-Z]+", "", _PRE_CHOOSE.sub("", _CHOOSE.sub("", s)))
    alone = not re.search(r"[a-zA-Z]", bare)

    def write(kind: str, n: str, k: str, whole: str) -> str:
        if n.isdigit() and k.isdigit():
            if not alone or int(k) > int(n):
                return whole
        elif kind == "P" or n not in ("n", "N") or not (k.isdigit() or k in "krijm"):
            return whole
        return rf"\binom{{{n}}}{{{k}}}" if kind == "C" else rf"(\frac{{{n}!}}{{({n}-{k})!}})"

    def usual(m) -> str:
        g = m.groups()
        low, up = (g[1] or g[2], g[3] or g[4]) if (g[1] or g[2]) else (g[7] or g[8], g[5] or g[6])
        return write(g[0], up, low, m.group(0))

    s = _CHOOSE.sub(usual, s)
    return _PRE_CHOOSE.sub(lambda m: write(m.group(3), m.group(1) or m.group(2), m.group(4) or m.group(5), m.group(0)), s)


def _higher(m) -> str:
    ops = [(v, int(n or 1)) for v, n in _EACH_D.findall(m.group(3))]
    if sum(n for _, n in ops) != int(m.group(2)):
        return m.group(0)
    return "".join(rf"\frac{{{m.group(1)}}}{{{m.group(1)} {v}}}".replace("{d ", "{d") * n for v, n in ops)


def rewrite(tex: str) -> str:
    s = re.sub(r"\\(?:mathbf|boldsymbol|bm)\{([^{}]*)\}", r"\1", tex)
    s = _HIGHER.sub(_higher, s)
    s = _MIXED.sub(_mixed, s)
    s = _DEGREE.sub(lambda m: rf"(\frac{{{m.group(1)}\pi}}{{180}})", s)
    s = _PERCENT.sub(r"(\\frac{\1}{100})", s)
    s = _choose(s)
    return _LOG.sub(r"\\log_{10}", s)


def _matching(s: str, start: int, opener: str) -> int:
    """opener 後面的內容到哪裡結束（回傳收尾括號的位置，-1 = 沒有配對）。"""
    closer, depth, i = _CLOSE[opener], 1, start
    while i < len(s):
        if s.startswith(closer, i):
            depth -= 1
            if not depth:
                return i
            i += len(closer)
        elif s.startswith(opener, i):
            depth += 1
            i += len(opener)
        else:
            i += 1
    return -1


def _transform(inner, inverse: bool):
    import sympy as sp

    f = inner.replace(sp.Function("u"), sp.Heaviside).replace(sp.Function("delta"), sp.DiracDelta)
    t, s = sp.Symbol("t"), sp.Symbol("s")
    fail = Unreadable(tr("這個拉氏轉換算不出來"))
    if inverse:
        out = sp.inverse_laplace_transform(f, s, t)
        if out.has(sp.InverseLaplaceTransform):
            raise fail
        out = out.subs(sp.Heaviside(t), 1)
    else:
        out = sp.laplace_transform(f, t, s, noconds=True)
        if out.has(sp.LaplaceTransform):
            raise fail
        out = sp.simplify(out)
    return out.replace(sp.Heaviside, lambda *a: sp.Function("u")(a[0])).replace(sp.DiracDelta, sp.Function("delta"))


def take_laplace(tex: str, parse) -> tuple[str, dict]:
    """把每個拉氏轉換算好換成佔位代號。回傳（換好的字串, {代號: 值}）。parse：解析裡面那段用的函式。"""
    import sympy as sp

    values: dict = {}
    while m := _LAPLACE.search(tex):
        end = _matching(tex, m.end(), m.group(2))
        if end < 0:
            raise Unreadable(tr("括號沒有配對"))
        inner = tex[m.end():end].removesuffix("\\left").removesuffix("\\right")
        slot = SLOT + 1 + len(values)
        values[sp.Symbol(f"theta_{{{slot}}}")] = _transform(parse(inner), bool(m.group(1)))
        tex = tex[:m.start()] + rf"\theta_{{{slot}}}" + tex[end + len(_CLOSE[m.group(2)]):]
    return tex, values


def check_names(expr) -> None:
    """parse_latex 不認識的指令會變成一個叫 mathcal、circ 的「變數」：與其算出亂碼，不如說看不懂。"""
    for sym in expr.free_symbols:
        base = sym.name.split("_")[0]
        if len(base) > 1 and base.isalpha() and base not in _NAMES:
            raise Unreadable(tr("看不懂「{text}」", text=base))
        if "circ" in sym.name:
            raise Unreadable(tr("看不懂「{text}」", text="°"))
