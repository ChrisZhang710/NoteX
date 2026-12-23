"""手寫（或框選）公式的計算：LaTeX → SymPy → 算出等號右邊，或解出未知數（M6）。

在計算核心行程裡執行（閱讀器送 `run(tex, mode)` 給 KernelWorker），所以算很久時可以按「中斷」，
也不會卡住介面。`compute` 是純函式，測試直接呼叫。

- mode = "auto"：有等號且右邊不是空的 → 解方程；否則 → 求值。
- mode = "eval"：求值（尾巴的「=」會去掉）。
- mode = "solve"：解方程；沒有等號的式子當作「= 0」。多條方程式用 \\\\ 分行（cases、aligned 也可以）。
  手寫的聯立大括號常被認成 \\{\\begin{matrix}…\\end{matrix}：每一列都有等號（或不等號）的 matrix／array
  當作聯立方程式，不當矩陣（_system）。
  不等式（x^2-4<0）解出範圍。
- mode = "truth"：判斷命題真假，回傳 T／F（見 logic.py）；沒被量詞綁住的變數當作任意實數。
  auto 遇到 ∀ ∃ ∈ ∧ ∨ ¬ ⇒ ⇔，或不含變數的等式、不等式，也會走這條。

矩陣：SymPy 的 parse_latex 不認識矩陣，所以矩陣另外處理（_matrix_compute）：每個矩陣先算出來，
外面的運算（相乘、加減、純量倍、^{T}、^{-1}、\\det、|A|、向量的 \\cdot 內積與 \\times 外積）自己解析，
才能保住相乘的先後順序（parse_latex 會把相乘的順序重排）。

i 當作虛數單位（e^{i\\pi}+1 = 0）；被量詞綁住的 i（\\forall i\\in\\mathbb{Z}）例外，見 logic.evaluate。

讀法的修正（帶分數、角度、組合、拉氏轉換…）在 reading.py，解方程式在 solver.py，微分方程在 ode.py。

已知限制：dx 前面要有乘號以外的東西時偶爾解析錯，請在確認小窗裡改。
"""

from __future__ import annotations

import json
import re

from ..i18n import is_english, tr

MARKER = "\x00NOTEX_HW\x00"
_PREFERRED = "xyztsuvwabcnkmpqr"  # 解方程時，未知數優先順序（x 先）


def _spaced(*names: str) -> str:
    return "|".join(r"\s*".join(n) for n in names)


# 辨識結果有時把函數名寫成一個個字母（l i m_{x\to 0}、s i n x），沒有反斜線就會被當成變數相乘
_FUNC_RE = re.compile(r"(?<![\\a-zA-Z])(" + _spaced("sinh", "cosh", "tanh", "sin", "cos", "tan", "cot", "sec", "csc",
                                                     "log", "ln") + r")(?![a-zA-Z])\s*")
_LIM_RE = re.compile(r"(?<![\\a-zA-Z])" + _spaced("lim") + r"(?=\s*_)")


def normalize(tex: str) -> str:
    """把辨識結果整理成 parse_latex 讀得懂的樣子。"""
    s = tex.strip().strip("$").strip()
    s = re.sub(r"\\operatorname\*?\{([a-zA-Z ]+)\}", lambda m: "\\" + m.group(1).replace(" ", "") + " ", s)
    s = _FUNC_RE.sub(lambda m: "\\" + re.sub(r"\s+", "", m.group(1)) + " ", s)
    s = _LIM_RE.sub(r"\\lim", s)
    s = re.sub(r"\\(begin|end)\{(cases|aligned|align\*?|array|gathered)\}(\{[a-z]*\})?", "", s)
    s = re.sub(r"\\mathrm\{([a-zA-Z ]*)\}", lambda m: m.group(1).replace(" ", ""), s)
    s = re.sub(r"\\[,!;:]|~|\\quad|\\qquad", " ", s)
    s = s.replace("&", "").replace("\\dfrac", "\\frac").replace("\\div", "/").replace("\\le ", "\\leq ")
    # 指令後面接字母時要留一個空白（\sin x），其他空白都拿掉（2 y → 2y、d t → dt）
    s = re.sub(r"(\\[a-zA-Z]+)\s+(?=[a-zA-Z0-9])", "\\1\x00", s)
    s = re.sub(r"\s+", "", s).replace("\x00", " ")
    return s


_imaginary_i = [True]  # logic.evaluate 遇到被量詞綁住的 i 時暫時關掉


def _parse(tex: str):
    import sympy as sp
    from sympy.parsing.latex import parse_latex

    from . import reading

    tex, slots = reading.take_laplace(tex, _parse)
    expr = parse_latex(reading.rewrite(tex))
    reading.check_names(expr)
    consts = {sp.Symbol("e"): sp.E, sp.Symbol("pi"): sp.pi}  # 手寫的 e 幾乎都是自然常數；\pi 有時被解析成符號
    if _imaginary_i[0]:
        consts[sp.Symbol("i")] = sp.I  # 沒被 \sum 之類綁住的 i 當虛數單位
    consts.update(slots)
    hit = {k: v for k, v in consts.items() if k in expr.free_symbols}
    return expr.subs(hit) if hit else expr


def _expand_pm(tex: str) -> list[str]:
    """parse_latex 不認識 ±：把第一個 \\pm 換成 + 與 - 各算一次（\\mp 反過來）。"""
    m = re.search(r"\\(pm|mp)", tex)
    if not m:
        return [tex]
    first, second = ("+", "-") if m.group(1) == "pm" else ("-", "+")
    head, tail = tex[:m.start()], tex[m.end():]
    return _expand_pm(head + first + tail) + _expand_pm(head + second + tail)


def _split_lines(tex: str) -> list[str]:
    return [p for p in re.split(r"\\\\|;", tex) if p.strip()]


def _top_level_eq(s: str) -> list[int]:
    """大括號外面的「=」位置（\\sum_{k=1} 裡的不算）。"""
    depth, out = 0, []
    for i, ch in enumerate(s):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == "=" and depth == 0:
            out.append(i)
    return out


def _unknowns(eqs, count: int):
    free = set().union(*(e.free_symbols for e in eqs))

    def order(sym):
        name = str(sym)
        return (_PREFERRED.index(name) if name in _PREFERRED else len(_PREFERRED), name)

    return sorted(free, key=order)[:max(1, count)]


def _shown(body: str) -> str:
    """確認小窗顯示用：多條方程式畫成大括號（cases），一條照原樣。"""
    lines = [line.strip() for line in _split_lines(body) if line.strip()]
    if len(lines) < 2:
        return body
    return r"\begin{cases}" + r"\\".join(lines) + r"\end{cases}"


def full_line(body: str, answer: str) -> str:
    """整條算式連答案（手寫計算板「貼到書頁」用）：$x^2-4=0$ ⇒ $x = -2,\\; 2$。聯立的每行各自一段公式。"""
    eqs = tr("，").join(f"${line.strip()}$" for line in _split_lines(body) if line.strip()) or f"${body}$"
    return f"{eqs} ⇒ {answer}"


def compute(tex: str, mode: str = "auto") -> dict:
    """回傳 {"ok", "kind": "value"|"solve"|"truth", "display": 確認小窗顯示, "paste": 只有答案,
    "full": 整條算式連答案, "error"}。

    display／paste／full 都是便利貼格式的文字（數學放在 $…$ 裡，外面可以有中文）。
    paste 給書頁上的套索辨識用（手寫已經在書頁上，只補答案）；full 給手寫計算板（算式不在書頁上）。
    """
    import sympy as sp

    from . import logic, ode, reading, solver

    raw = logic.from_unicode(tex).strip().strip("$").strip()
    raw = _system(raw)
    if _MATRIX_RE.search(raw):
        return _matrix_compute(raw)
    src = normalize(raw)
    if not src:
        return {"ok": False, "error": tr("沒有內容")}
    if re.search(r"[+\-*/^_]$|\\(times|cdot|div)$", src.rstrip("=")):
        return {"ok": False, "error": tr("式子好像沒寫完（最後是運算符號）"), "normalized": src}
    trailing_eq = src.endswith("=")
    body = src.rstrip("=")
    has_rhs = bool(_top_level_eq(body))
    try:
        if mode == "truth" or (mode == "auto" and logic.looks_logical(body)):
            return logic.evaluate(body)
        if logic.has_inequality(body):
            return _inequality(body, mode)
    except logic.LogicError as exc:
        return {"ok": False, "error": tr("看不懂這個命題（{exc}）", exc=exc), "normalized": src}
    except Exception as exc:
        msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        return {"ok": False, "error": tr("判斷不出來（{msg}）", msg=msg[:160]), "normalized": src}
    if mode == "auto":
        mode = "solve" if has_rhs else "eval"
    try:
        if ode.has_derivative(body):
            return _differential(body, has_rhs)
        if mode == "eval" and not has_rhs:
            outs = []
            for variant in _expand_pm(body):  # ±：正負兩個都算
                expr = _parse(variant)
                try:
                    value = sp.simplify(expr.doit())
                except ValueError:
                    if not expr.has(sp.Limit):
                        raise
                    value = sp.nan  # 左右極限不同：SymPy 直接丟錯
                if value.has(sp.nan, sp.zoo, sp.AccumBounds):
                    return _undefined(body, expr)
                value, constant = _antiderivative(expr, value)
                out = solver.tex(value) + constant
                if value.is_number and not value.is_Rational and value.is_finite:
                    approx = sp.N(value, 8)
                    if sp.latex(approx) != out:
                        out += r" \approx " + sp.latex(approx)
                outs.append(out)
            out = r",\; ".join(dict.fromkeys(outs))
            paste = f"${out}$" if trailing_eq else f"$= {out}$"
            return {"ok": True, "kind": "value", "display": f"${body} = {out}$", "paste": paste,
                    "full": f"${body} = {out}$"}
        eqs = []
        for line in _split_lines(body):
            cut = _top_level_eq(line)
            sides = [line[a + 1:b] for a, b in zip([-1, *cut], [*cut, len(line)], strict=True)]
            values = [_parse(side) for side in sides]
            # x=y=2 這種連等拆成 x=y、y=2
            eqs += [a - b for a, b in zip(values, values[1:], strict=False)] if cut else values
        eqs = [sp.sympify(e).doit() for e in eqs]
        syms = _unknowns(eqs, len(eqs))
        if not set().union(*(e.free_symbols for e in eqs)):  # 沒有未知數：判斷等式真假
            return logic.evaluate(body)
        if len(eqs) == 1 and has_rhs and solver.is_identity(eqs[0]):
            return logic.evaluate(body)  # sin²x+cos²x=1：每個值都成立，不是「無解」
        got = solver.solve_one(eqs[0], syms[0]) if len(eqs) == 1 else solver.solve_system(eqs, syms)
        note = _paren(got.note) if got.note else ""
        if not got.latex:
            none = got.note or tr("無解")  # 或「沒有實數解」
            why = _each_alone(eqs, syms) if len(eqs) > 1 else ""
            return {"ok": True, "kind": "solve", "display": f"${_shown(body)}$　{none}" + (_paren(why) if why else ""),
                    "paste": none, "full": full_line(body, none)}
        return _solved(body, got.latex, note)
    except (solver.CannotSolve, ode.OdeError, reading.Unreadable) as exc:  # 看得懂但解不出來：不要說成「無解」
        return {"ok": False, "error": str(exc), "normalized": src}
    except Exception as exc:  # 解析或計算失敗：給使用者看原因，讓他改 LaTeX
        msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        return {"ok": False, "error": tr("看不懂這個式子（{msg}）", msg=msg[:160]), "normalized": src}


def _solved(body: str, out: str, note: str = "") -> dict:
    """note 是提醒（可能還有其他解），只出現在確認畫面，不貼到書頁。"""
    return {"ok": True, "kind": "solve", "display": f"${_shown(body)}$　⇒　${out}$" + note, "paste": f"${out}$",
            "full": full_line(body, f"${out}$")}


def _differential(body: str, has_rhs: bool) -> dict:
    from . import ode

    if not has_rhs:
        raise ode.OdeError(tr("不知道要微分的是什麼函數；微分方程請寫完整（要有等號）"))
    keep = _imaginary_i[0]
    if "i'" in ode._unify(body)[0]:  # 電路的電流 i(t)，不是虛數單位
        _imaginary_i[0] = False
    try:
        return _solved(body, ode.solve(body, _parse))
    finally:
        _imaginary_i[0] = keep


def _undefined(body: str, expr) -> dict:
    """1/0、左右極限不同、發散的瑕積分：SymPy 給 zoo／nan，換成看得懂的話。"""
    import sympy as sp

    if expr.has(sp.Limit):
        text = tr("極限不存在")
    elif expr.has(sp.Integral):
        text = tr("積分發散")
    else:
        text = tr("沒有定義")
    return {"ok": True, "kind": "value", "display": f"${body}$　⇒　{text}", "paste": text, "full": full_line(body, text)}


def _antiderivative(expr, value):
    """不定積分：積出來的 ln 要加絕對值、後面要 + C。回傳（值, 要接在後面的字）。"""
    import sympy as sp

    from . import reading, solver

    inner = {i for d in expr.atoms(sp.Derivative) for i in d.atoms(sp.Integral)}
    loose = [i for i in expr.atoms(sp.Integral) if i not in inner and any(len(lim) == 1 for lim in i.limits)]
    if not loose:
        return value, ""
    if value.has(sp.Integral):
        raise reading.Unreadable(tr("這個積分找不到公式解"))
    given = {log.args[0] for i in loose for log in i.function.atoms(sp.log)}
    return solver.abs_logs(value, given), " + C"


# 聯立方程式：前面可能有大括號（\{、\left\{、\lbrace），後面可能有 \right. 或 \right\}
_SYSTEM = re.compile(r"^(?:\\left\s*)?(?:\\\{|\\lbrace|\{)?\s*"
                     r"\\begin\{(?P<env>[bpvBV]?matrix|array|cases|aligned|gathered|align\*?)\}(?:\{[lcr| ]*\})?"
                     r"(?P<body>.*?)\\end\{(?P=env)\}\s*(?:\\right\s*(?:\.|\\\}|\\rbrace|\})|\\\}|\\rbrace)?\s*(?P<tail>=?)\s*$",
                     re.S)
_RELATION = re.compile(r"=|<|>|\\(?:leq?|geq?|neq?|ne)(?![a-zA-Z])")


def _paren(text: str) -> str:
    return f" ({text})" if is_english() else f"（{text}）"


def _each_alone(eqs, syms) -> str:
    """聯立無解時，每條單獨解出來給使用者看哪裡對不上：「第 1 條 x = 4/5、第 2 條 x = 5/4，不能同時成立」。"""
    import sympy as sp

    parts = []
    for n, eq in enumerate(eqs, 1):
        own = [s for s in syms if s in eq.free_symbols]
        if len(own) != 1:
            return ""  # 一條裡有好幾個未知數：單獨解沒有意義
        try:
            vals = sp.solve(eq, own[0])
        except Exception:
            return ""
        if not vals:
            return ""
        got = r",\; ".join(sp.latex(v) for v in vals)
        parts.append(tr("第 {n} 條", n=n) + f" ${sp.latex(own[0])} = {got}$")
    return (", " if is_english() else "、").join(parts) + tr("，不能同時成立")


def _unwrap(row: str) -> str:
    """{5x+2=6} → 5x+2=6（外面整個包一層大括號時，裡面的等號才看得到）。"""
    while row.startswith("{") and row.endswith("}"):
        depth = 0
        for i, ch in enumerate(row):
            depth += ch == "{"
            depth -= ch == "}"
            if depth == 0 and i < len(row) - 1:
                return row
        row = row[1:-1].strip()
    return row


def _system(raw: str) -> str:
    """整條是「大括號＋一欄多列、每列都有等號／不等號」：改寫成 a\\\\b 讓下面照多條方程式解。

    真的矩陣格子裡不會有等號，所以不會誤判；不是這種樣子就原樣回傳。
    """
    m = _SYSTEM.match(raw)
    if not m:
        return raw
    rows = [r.replace("&", " ").strip() for r in re.split(r"\\\\", m.group("body"))]
    rows = [_unwrap(r) for r in rows if r]
    if len(rows) < 2 or not all(_RELATION.search(r) for r in rows):
        return raw
    return "\\\\".join(rows)


def _inequality(body: str, mode: str) -> dict:
    """不等式：沒有變數 → 真假；一個變數而且不是「求值」→ 解出範圍；其他 → 真假（變數視為任意實數）。"""
    import sympy as sp

    from . import logic

    node = logic.parse(body)
    names = sorted(logic._names(node))
    if len(names) != 1 or mode == "eval" or logic._quantifiers(node):
        return logic.evaluate(body)
    x = sp.Symbol(names[0])
    sat = logic._solution_set(logic._to_sympy(node, {}), x, sp.S.Reals)
    if sat is None:
        return logic.evaluate(body)
    name = sp.latex(x)
    if sat is sp.S.EmptySet:
        out = paste = tr("無解")
    elif sat == sp.S.Reals:
        out = f"${name} \\in \\mathbb{{R}}$" + tr("（任意實數都成立）")
        paste = f"${name} \\in \\mathbb{{R}}$"
    else:
        out = paste = f"${name} \\in {sp.latex(sat)}$"
    return {"ok": True, "kind": "solve", "display": f"${body}$　⇒　{out}", "paste": paste,
            "full": full_line(body, paste)}


def run(tex: str, mode: str = "auto") -> None:
    """在計算核心裡呼叫：結果用 MARKER 開頭的一行 JSON 印出來，閱讀器從 stdout 讀回。"""
    print(MARKER + json.dumps(compute(tex, mode), ensure_ascii=False))


def kernel_code(tex: str, mode: str) -> str:
    return f"from notex.mathx.hw_compute import run as _notex_hw\n_notex_hw({tex!r}, {mode!r})"


def parse_output(outputs: list[dict]) -> dict | None:
    """從核心的輸出裡找回 run() 印的結果。"""
    for o in outputs:
        if o.get("type") == "stream":
            for line in o.get("text", "").splitlines():
                if line.startswith(MARKER):
                    try:
                        return json.loads(line[len(MARKER):])
                    except ValueError:
                        return None
        if o.get("type") == "error":
            if o.get("ename") == "KeyboardInterrupt":
                return {"ok": False, "error": tr("已中斷")}
            return {"ok": False, "error": f"{o.get('ename')}: {o.get('evalue')}"}
    return None


# ── 矩陣 ──────────────────────────────────────────────────────────────

_ENV = r"\\begin\{(?P<env>[bpvBV]?matrix|array)\}(?:\{[^{}]*\})?(?P<body>.*?)\\end\{(?P=env)\}"
_MATRIX_RE = re.compile(r"\\begin\{(?:[bpvBV]?matrix)\}|\\left\s*[\[(|]\s*\\begin\{array\}|\[\s*\\begin\{array\}")
# 外面包著括號的 matrix／array（手寫的 [ ] 常被認成 [\begin{matrix}…\end{matrix}]）：左右括號都有才一起吃掉
_WRAPPED = re.compile(r"(?P<l>\\left\s*[\[(|]|[\[(|])\s*" + _ENV + r"\s*(?P<r>\\right\s*[\])|]|[\])|])", re.S)
_BARE = re.compile(_ENV, re.S)


class MatrixError(ValueError):
    pass


def _shape(m) -> str:
    return f"{m.rows}×{m.cols}"


def _is_matrix(v) -> bool:
    import sympy as sp

    return isinstance(v, sp.MatrixBase)


def _cells(body: str):
    import sympy as sp

    body = body.replace("\\hline", "")
    rows = [r for r in re.split(r"\\\\", body) if r.strip()]
    grid = [[c for c in row.split("&")] for row in rows]
    if not grid:
        raise MatrixError(tr("矩陣是空的"))
    width = max(len(r) for r in grid)
    if any(len(r) != width for r in grid):
        raise MatrixError(tr("矩陣每一列的個數不一樣"))
    out = []
    for row in grid:
        vals = []
        for c in row:
            c = normalize(c)
            if not c:
                raise MatrixError(tr("矩陣裡有空格沒填"))
            vals.append(_parse(c))
        out.append(vals)
    return sp.Matrix(out)


def _det(m):
    if not _is_matrix(m):
        raise MatrixError(tr("\\det 後面要接矩陣"))
    if m.rows != m.cols:
        raise MatrixError(tr("{shape} 不是方陣，沒有行列式", shape=_shape(m)))
    return m.det()


def _extract(raw: str):
    """把每個矩陣換成 @0@、@1@…，回傳（換好的字串, 每個矩陣的值）。| | 或 vmatrix 直接算成行列式。"""
    table: list = []

    def put(m, det: bool) -> str:
        table.append(_det(m) if det else m)
        return f"@{len(table) - 1}@"

    def wrapped(m):
        det = m.group("env") == "vmatrix" or m.group("l")[-1] == "|"
        return put(_cells(m.group("body")), det)

    def bare(m):
        return put(_cells(m.group("body")), m.group("env") == "vmatrix")

    s = _WRAPPED.sub(lambda m: wrapped(m) if m.group("env") in ("matrix", "array")
                     or m.group("l")[-1] == "|" else m.group(0), raw)
    s = _BARE.sub(bare, s)
    return s, table


class _Reader:
    """矩陣外面那層運算的小剖析器。純量的部分（2、\\frac{1}{2}、x）交給 _parse。"""

    _STOP = ("+", "-", "(", ")", "@", "^", "*")

    def __init__(self, s: str, table: list):
        self.s, self.i, self.table = s, 0, table

    def peek(self, word: str) -> bool:
        return self.s.startswith(word, self.i)

    def take(self, word: str) -> bool:
        if self.peek(word):
            self.i += len(word)
            return True
        return False

    def done(self) -> bool:
        return self.i >= len(self.s)

    def expr(self):
        negative = self.take("-")
        if not negative:
            self.take("+")
        value = self.term()
        value = -value if negative else value
        while not self.done():
            if self.take("+"):
                value = _add(value, self.term())
            elif self.take("-"):
                value = _add(value, -self.term())
            else:
                break
        return value

    def term(self):
        value = self.factor()
        while not self.done() and not self.peek(")") and not self.peek("\\right") \
                and not self.peek("+") and not self.peek("-"):
            if self.take("\\cdot") or self.take("*"):
                value = _dot(value, self.factor())
            elif self.take("\\times"):
                value = _cross(value, self.factor())
            else:
                value = _mul(value, self.factor())
        return value

    def factor(self):
        if self.take("-"):
            return -self.factor()
        value = self.atom()
        while self.take("^"):
            value = _power(value, self.group())
        return value

    def group(self) -> str:
        """^ 後面的東西：{…} 或一個字元（或一個指令）。"""
        if self.take("{"):
            depth, start = 1, self.i
            while not self.done() and depth:
                depth += {"{": 1, "}": -1}.get(self.s[self.i], 0)
                self.i += 1
            if depth:
                raise MatrixError(tr("大括號沒有配對"))
            return self.s[start:self.i - 1]
        m = re.match(r"\\[a-zA-Z]+|.", self.s[self.i:])
        if not m:
            raise MatrixError(tr("^ 後面是空的"))
        self.i += len(m.group(0))
        return m.group(0)

    def atom(self):
        if self.done():
            raise MatrixError(tr("式子好像沒寫完"))
        m = re.match(r"@(\d+)@", self.s[self.i:])
        if m:
            self.i += len(m.group(0))
            return self.table[int(m.group(1))]
        if self.take("\\det"):
            return _det(self.atom())
        if self.take("\\left(") or self.take("("):
            value = self.expr()
            if not (self.take("\\right)") or self.take(")")):
                raise MatrixError(tr("括號沒有配對"))
            return value
        return self.scalar()

    def scalar(self):
        """一段純量：讀到最外層的 + - ( ) @ ^ \\cdot \\times 為止。"""
        start, depth = self.i, 0
        while not self.done():
            ch = self.s[self.i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            elif depth == 0 and (ch in self._STOP or self.peek("\\cdot") or self.peek("\\times")
                                 or self.peek("\\left") or self.peek("\\right") or self.peek("\\det")):
                break
            self.i += 1
        text = self.s[start:self.i]
        if not text.strip():
            raise MatrixError(tr("看不懂「{text}」", text=self.s[start:start + 8]))
        return _parse(text)


def _add(a, b):
    if _is_matrix(a) != _is_matrix(b):
        raise MatrixError(tr("矩陣不能和數字直接相加"))
    if _is_matrix(a) and a.shape != b.shape:
        raise MatrixError(tr("大小不同的矩陣不能相加（{a} 和 {b}）", a=_shape(a), b=_shape(b)))
    return a + b


def _mul(a, b):
    if _is_matrix(a) and _is_matrix(b) and a.cols != b.rows:
        hint = tr("；要內積請在中間寫「·」") if 1 in a.shape and a.shape == b.shape else ""
        raise MatrixError(tr("矩陣大小對不上，不能相乘（{a} 乘 {b}）", a=_shape(a), b=_shape(b)) + hint)
    return a * b


def _vector(m) -> bool:
    return _is_matrix(m) and 1 in m.shape


def _dot(a, b):
    """「·」：兩個一樣長的向量 → 內積；其他照一般相乘。"""
    if _vector(a) and _vector(b) and len(a) == len(b):
        return sum(x * y for x, y in zip(a, b, strict=True))
    return _mul(a, b)


def _cross(a, b):
    """「×」：兩個三維向量 → 外積（形狀跟著第一個）；其他照一般相乘。"""
    if _vector(a) and _vector(b) and len(a) == len(b):
        if len(a) != 3:
            raise MatrixError(tr("外積只有三維向量才有"))
        return a.cross(b)
    return _mul(a, b)


def _power(base, exp_tex: str):
    import sympy as sp

    exp_tex = exp_tex.strip()
    if _is_matrix(base):
        if exp_tex in ("T", "\\top", "\\intercal", "t", "\\mathsf{T}", "\\mathrm{T}"):
            return base.T
        n = _parse(normalize(exp_tex))
        if not n.is_integer:
            raise MatrixError(tr("矩陣的次方要是整數（或 T 表示轉置）"))
        if base.rows != base.cols:
            raise MatrixError(tr("{shape} 不是方陣，不能算次方", shape=_shape(base)))
        if n < 0 and base.det() == 0:
            raise MatrixError(tr("這個矩陣的行列式是 0，沒有反矩陣"))
        return base ** int(n)
    return sp.Pow(base, _parse(normalize(exp_tex)))


def _matrix_compute(raw: str) -> dict:
    """有矩陣的式子：只會「求值」。"""
    import sympy as sp

    body = raw.rstrip().rstrip("=").rstrip()
    trailing_eq = raw.rstrip().endswith("=")
    try:
        s, table = _extract(body)
        s = re.sub(r"(@\d+@)\s*\.\s*(?=@)", r"\1\\cdot", normalize(s))  # 手寫的「·」常被認成句點
        if _top_level_eq(s):
            raise MatrixError(tr("有矩陣的方程式還不會解：請只寫要算的那一邊，或按「改」"))
        reader = _Reader(s, table)
        value = reader.expr()
        if not reader.done():
            raise MatrixError(tr("看不懂「{text}」", text=reader.s[reader.i:reader.i + 12]))
        if _is_matrix(value):
            value = value.applyfunc(sp.simplify)
            if value.shape == (1, 1):
                value = value[0, 0]
        else:
            value = sp.simplify(value)
        out = sp.latex(value)
    except MatrixError as exc:
        return {"ok": False, "error": str(exc), "normalized": body}
    except Exception as exc:
        msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        return {"ok": False, "error": tr("看不懂這個式子（{msg}）", msg=msg[:160]), "normalized": body}
    paste = f"${out}$" if trailing_eq else f"$= {out}$"
    return {"ok": True, "kind": "value", "display": f"${body} = {out}$", "paste": paste,
            "full": f"${body} = {out}$"}
