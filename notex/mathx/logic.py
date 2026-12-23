"""命題的真假判定：∀ ∃ ∈ 關係式 邏輯連接詞 → T／F（手寫計算板的「真假」）。

在計算核心行程裡跑（經 hw_compute.compute），算很久時使用者可以按「停止」。

支援的寫法（LaTeX，已經過 hw_compute.normalize）：
- 量詞：\\forall x\\in\\mathbb{R}, P　\\forall x(x\\in R, P)　\\exists x: P　\\exists! x …　\\forall x,y\\in Z …
  量詞的範圍延伸到最後（或到包住它的括號結束）。括號裡「x\\in R, P」的 x\\in R 會當作定義域；
  其他用逗號分開的前段當作前提：∀ 是「前提 ⇒ 最後一段」，∃ 是「前提 ∧ 最後一段」。
- 集合：\\mathbb{R} \\mathbb{Z} \\mathbb{N}（從 1 開始）\\mathbb{Q} \\mathbb{C}，單一大寫字母 R Z N Q C，
  R^+ 之類的正數部分，\\{1,2,3\\}，[a,b]，\\emptyset。
- 關係：= \\neq < > \\leq \\geq \\in \\notin \\subseteq \\subset，可以連寫（0<x<1）。
- 連接詞：\\neg \\land \\lor \\Rightarrow（\\implies \\to）\\iff（\\Leftrightarrow）。
- 沒有被量詞綁住的變數當作「任意實數」（等於外面多一個 ∀）。

判定順序：先用符號運算證明（SymPy 化簡、帶定義域假設、solveset 求滿足的集合），
都不行才在定義域裡抽樣。抽樣找到反例／例子時是確定的；只靠抽樣「都成立」時回報「大概是 T」。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..i18n import tr

_CMD_END = r"(?![a-zA-Z])"
QUANT_RE = re.compile(r"\\(forall|exists)" + _CMD_END + r"(!?)")
IFF_RE = re.compile(r"\\(iff|Leftrightarrow|leftrightarrow|Longleftrightarrow|longleftrightarrow)" + _CMD_END)
IMP_RE = re.compile(r"\\(implies|Rightarrow|rightarrow|to|Longrightarrow|longrightarrow)" + _CMD_END)
OR_RE = re.compile(r"\\(lor|vee)" + _CMD_END + r"|\\text\{or\}")
AND_RE = re.compile(r"\\(land|wedge)" + _CMD_END + r"|\\text\{and\}")
NOT_RE = re.compile(r"\\(neg|lnot)" + _CMD_END)
COMMA_RE = re.compile(r",")
REL_RE = re.compile(
    r"\\not(?:=|\\in" + _CMD_END + r")|\\(neq|ne|leq|geq|le|ge|leqslant|geqslant|notin|in|subseteq|subset"
    r"|supseteq|supset)" + _CMD_END + r"|<=|>=|!=|=|<|>")
# 判斷「這是命題」用：量詞、集合關係、連接詞、不等號
LOGIC_HINT_RE = re.compile(
    r"\\(forall|exists|notin|in|subseteq|subset|land|lor|wedge|vee|neg|lnot|implies|Rightarrow|iff"
    r"|Leftrightarrow|Longrightarrow|Longleftrightarrow)" + _CMD_END)
INEQ_RE = re.compile(r"\\(neq|ne|leq|geq|le|ge|leqslant|geqslant)" + _CMD_END + r"|\\not=|[<>]")

_UNICODE = {"∀": r"\forall ", "∃": r"\exists ", "∈": r"\in ", "∉": r"\notin ", "≠": r"\neq ", "≤": r"\leq ",
            "≥": r"\geq ", "¬": r"\neg ", "∧": r"\land ", "∨": r"\lor ", "⇒": r"\Rightarrow ", "→": r"\to ",
            "⇔": r"\iff ", "↔": r"\iff ", "⊆": r"\subseteq ", "⊂": r"\subset ", "ℝ": r"\mathbb{R}",
            "ℤ": r"\mathbb{Z}", "ℕ": r"\mathbb{N}", "ℚ": r"\mathbb{Q}", "ℂ": r"\mathbb{C}", "×": r"\times ",
            "·": r"\cdot ", "÷": r"\div ", "π": r"\pi ", "°": r"^{\circ}", "∅": r"\emptyset "}

SAMPLES = 48          # 單一變數抽樣點數
NESTED_SAMPLES = 14   # 外層量詞（裡面還有量詞）抽樣點數


def from_unicode(s: str) -> str:
    for k, v in _UNICODE.items():
        s = s.replace(k, v)
    return s


def looks_logical(src: str) -> bool:
    return bool(LOGIC_HINT_RE.search(src))


def has_inequality(src: str) -> bool:
    return bool(INEQ_RE.search(src))


class LogicError(ValueError):
    pass


# ── 字串掃描（只看最外層：括號、大括號、中括號裡的不算） ──────────────────────

def _depths(s: str) -> list[int]:
    out, d = [], 0
    for ch in s:
        if ch in "([{":
            d += 1
        out.append(d)
        if ch in ")]}":
            d = max(0, d - 1)
    return out


def _quant_pos(s: str, depth: list[int]) -> int:
    """最外層第一個量詞的位置（之後的東西都在它的範圍內）。"""
    return next((m.start() for m in QUANT_RE.finditer(s) if depth[m.start()] == 0), len(s))


def _find_top(s: str, pattern: re.Pattern):
    """最外層、而且在第一個量詞之前，第一個符合 pattern 的位置。"""
    depth = _depths(s)
    stop = _quant_pos(s, depth)
    for m in pattern.finditer(s):
        if m.start() >= stop:
            return None
        if depth[m.start()] == 0:
            return m
    return None


def _split_top(s: str, pattern: re.Pattern) -> list[str]:
    """在最外層切開（第一個量詞之後不切：那整段屬於量詞）。"""
    depth = _depths(s)
    stop = _quant_pos(s, depth)
    parts, last = [], 0
    for m in pattern.finditer(s):
        if m.start() >= stop:
            break
        if depth[m.start()] == 0:
            parts.append(s[last:m.start()])
            last = m.end()
    parts.append(s[last:])
    return parts


def _strip_wrap(s: str) -> str:
    """整段被一對括號包住就拿掉（\\left( … \\right) 也算）。"""
    s = s.strip()
    while True:
        t = re.sub(r"^\\left\(", "(", s)
        t = re.sub(r"\\right\)$", ")", t)
        if len(t) >= 2 and t[0] in "({" and t[-1] == {"(": ")", "{": "}"}[t[0]]:
            inner = t[1:-1]
            if all(d >= 1 for d in _depths(t)[:-1]):
                s = inner.strip()
                continue
        return s


# ── 語法樹 ─────────────────────────────────────────────────────────────

@dataclass
class Node:
    kind: str                      # and or not imp iff rel quant const
    args: list = field(default_factory=list)
    op: str = ""                   # rel：關係符號；quant：forall／exists／unique
    var: str = ""
    domain: object = None          # SymPy Set


def _var_name(tex: str) -> str:
    return tex.replace("{", "").replace("}", "")


VAR_RE = re.compile(r"[a-zA-Z](?:_\{?[a-zA-Z0-9]+\}?)?")


def parse(src: str) -> Node:
    s = _strip_wrap(src)
    if not s:
        raise LogicError(tr("空的命題"))
    if QUANT_RE.match(s):
        return _parse_quant(s)
    for pattern, kind in ((IFF_RE, "iff"), (IMP_RE, "imp"), (OR_RE, "or"), (AND_RE, "and"), (COMMA_RE, "and")):
        m = _find_top(s, pattern)
        if m:
            left, right = s[:m.start()], s[m.end():]
            if not left.strip() or not right.strip():
                raise LogicError(tr("「{op}」兩邊要有東西", op=m.group(0)))
            return Node(kind, [parse(left), parse(right)])
    m = NOT_RE.match(s)
    if m:
        return Node("not", [parse(s[m.end():])])
    return _parse_relation(s)


def _parse_quant(s: str) -> Node:
    m = QUANT_RE.match(s)
    kind = "forall" if m.group(1) == "forall" else ("unique" if m.group(2) else "exists")
    rest = s[m.end():].lstrip()
    names = []
    vm = VAR_RE.match(rest)
    if not vm:
        raise LogicError(tr("量詞後面要接變數，例如 \\forall x"))
    names.append(_var_name(vm.group(0)))
    rest = rest[vm.end():]
    # 「x,y\in R」：逗號後面還是變數，而且接著是逗號或 \in 才算多個變數
    while True:
        mm = re.match(r",\s*(" + VAR_RE.pattern + r")\s*(?=,|\\in" + _CMD_END + r")", rest)
        if not mm:
            break
        names.append(_var_name(mm.group(1)))
        rest = rest[mm.end():]
    domain = None
    hyps = []
    mm = re.match(r"\s*\\in" + _CMD_END, rest)
    if mm:
        domain, rest = _take_set(rest[mm.end():])
    elif len(names) == 1 and re.match(r"\s*(<|>|\\(leq|geq|le|ge|neq|ne)" + _CMD_END + ")", rest):
        # 「\forall x>0, …」：範圍寫成不等式，當作前提
        cut = _find_top(rest, re.compile(r",|:|\\colon" + _CMD_END))
        if cut is None:
            raise LogicError(tr("量詞的範圍後面要有逗號或冒號，再接命題"))
        hyps.append(parse(vm.group(0) + rest[:cut.start()]))
        rest = rest[cut.start():]
    rest = re.sub(r"^\s*(,|:|\.|\\colon|\\mid|\\text\{s\.t\.\})", "", rest).strip()
    if not rest:
        raise LogicError(tr("量詞後面沒有命題"))
    body_src = _strip_wrap(rest)
    pieces = _split_top(body_src, COMMA_RE)
    domains = {n: domain for n in names}
    if len(pieces) > 1 and not QUANT_RE.match(body_src):
        for p in pieces[:-1]:
            dm = re.fullmatch(r"\s*(" + VAR_RE.pattern + r")\s*\\in" + _CMD_END + r"(.+)", p)
            if dm and _var_name(dm.group(1)) in domains and domains[_var_name(dm.group(1))] is None:
                dset, left = _take_set(dm.group(2))
                if not left.strip():
                    domains[_var_name(dm.group(1))] = dset
                    continue
            hyps.append(parse(p))
        body = parse(pieces[-1])
    else:
        body = parse(body_src)
    if hyps:
        h = hyps[0]
        for extra in hyps[1:]:
            h = Node("and", [h, extra])
        body = Node("imp", [h, body]) if kind == "forall" else Node("and", [h, body])
    node = body
    for n in reversed(names):
        node = Node("quant", [node], op=kind, var=n, domain=domains[n])
    return node


def _parse_relation(s: str) -> Node:
    depth = _depths(s)
    cuts = [m for m in REL_RE.finditer(s) if depth[m.start()] == 0]
    if not cuts:
        raw = s.strip()
        if raw in (r"\top", "T", r"\text{T}"):
            return Node("const", [True])
        if raw in (r"\bot", "F", r"\text{F}"):
            return Node("const", [False])
        raise LogicError(tr("「{raw}」不是命題（沒有 =、<、\\in 之類的關係）", raw=raw[:40]))
    parts, ops, last = [], [], 0
    for m in cuts:
        parts.append(s[last:m.start()])
        ops.append(_rel_name(m.group(0)))
        last = m.end()
    parts.append(s[last:])
    if any(not p.strip() for p in parts):
        raise LogicError(tr("關係符號兩邊要有東西"))
    nodes = [Node("rel", [parts[i], parts[i + 1]], op=ops[i]) for i in range(len(ops))]
    node = nodes[0]
    for extra in nodes[1:]:
        node = Node("and", [node, extra])
    return node


def _rel_name(tok: str) -> str:
    tok = tok.lstrip("\\")
    return {"neq": "ne", "ne": "ne", "not=": "ne", "!=": "ne", "leq": "le", "le": "le", "leqslant": "le",
            "<=": "le", "geq": "ge", "ge": "ge", "geqslant": "ge", ">=": "ge", "<": "lt", ">": "gt", "=": "eq",
            "in": "in", "notin": "notin", "not\\in": "notin", "subseteq": "sub", "subset": "sub",
            "supseteq": "sup", "supset": "sup"}.get(tok, tok)


# ── 集合 ──────────────────────────────────────────────────────────────

_SET_LETTERS = {"R": "Reals", "Z": "Integers", "N": "Naturals", "Q": "Rationals", "C": "Complexes"}
_SET_HEAD = re.compile(r"\s*(?:\\(?:mathbb|mathbf|mathrm|mathcal|Bbb|bm)\s*\{?([RZNQC])\}?|([RZNQC])(?![a-zA-Z]))"
                       r"(?:\s*\^\s*\{?\s*([+*\-])\s*\}?|\s*_\s*\{?\s*(>|\\geq|\\ge|\\geq)\s*0\s*\}?)?")


def _take_set(s: str):
    """從 s 開頭讀一個集合，回傳 (SymPy Set, 剩下的字串)。"""
    import sympy as sp

    m = _SET_HEAD.match(s)
    if m:
        letter = m.group(1) or m.group(2)
        base = getattr(sp.S, _SET_LETTERS[letter])
        sign = m.group(3) or ("+" if m.group(4) == ">" else ("0+" if m.group(4) else None))
        if sign in ("+", "*"):
            base = sp.Intersection(base, sp.Interval.open(0, sp.oo)) if letter != "N" else base
        elif sign == "-":
            base = sp.Intersection(base, sp.Interval.open(-sp.oo, 0))
        elif sign == "0+":
            base = sp.Intersection(base, sp.Interval(0, sp.oo))
        return base, s[m.end():]
    m = re.match(r"\s*\\(emptyset|varnothing)" + _CMD_END + r"|\s*\\\{\s*\\\}", s)
    if m:
        return sp.S.EmptySet, s[m.end():]
    m = re.match(r"\s*\\\{", s)
    if m:
        end = s.find("\\}", m.end())
        if end < 0:
            raise LogicError(tr("集合的 \\{ 沒有關上"))
        items = [p for p in _split_top(s[m.end():end], COMMA_RE) if p.strip()]
        return sp.FiniteSet(*[_expr(p) for p in items]), s[end + 2:]
    m = re.match(r"\s*(\\left)?([\[(])", s)
    if m:  # 區間 [a,b]、(a,b]、\left[ … \right)
        depth = _depths(s)
        start = m.end() - 1
        close = next((i for i in range(start + 1, len(s)) if s[i] in ")]" and depth[i] == depth[start]), None)
        if close is not None:
            inner = s[start + 1:close]
            inner = re.sub(r"\\right$", "", inner)
            ends = _split_top(inner, COMMA_RE)
            if len(ends) == 2:
                a, b = (_expr(e) for e in ends)
                return sp.Interval(a, b, left_open=s[start] == "(", right_open=s[close] == ")"), s[close + 1:]
    raise LogicError(tr("看不懂這個集合：{text}", text=s.strip()[:30]))


def _expr(tex: str):
    from .hw_compute import _parse  # 共用：e、\pi 當常數

    return _parse(tex.strip())


# ── 轉成 SymPy 布林式 ─────────────────────────────────────────────────

def _to_sympy(node: Node, env: dict):
    """沒有量詞的部分轉成 SymPy 布林式；env：變數名 → 代入的值（或帶假設的符號）。"""
    import sympy as sp

    if node.kind == "const":
        return sp.true if node.args[0] else sp.false
    if node.kind in ("and", "or", "imp", "iff"):
        a, b = (_to_sympy(x, env) for x in node.args)
        return {"and": sp.And, "or": sp.Or, "imp": sp.Implies, "iff": sp.Equivalent}[node.kind](a, b)
    if node.kind == "not":
        return sp.Not(_to_sympy(node.args[0], env))
    if node.kind == "rel":
        left, right = node.args
        if node.op in ("in", "notin"):
            item = _subst(_expr(left), env)
            the_set, extra = _take_set(right)
            if extra.strip():
                raise LogicError(tr("集合後面多了：{text}", text=extra.strip()[:20]))
            the_set = _subst(the_set, env)
            c = _contains(item, the_set)
            return sp.Not(c) if node.op == "notin" else c
        if node.op in ("sub", "sup"):
            a, extra_a = _take_set(left)
            b, extra_b = _take_set(right)
            if node.op == "sup":
                a, b = b, a
            r = a.is_subset(b)
            if r is None:
                raise LogicError(tr("無法判斷這兩個集合的包含關係"))
            return sp.true if r else sp.false
        lhs, rhs = _subst(_expr(left), env), _subst(_expr(right), env)
        rel = {"eq": sp.Eq, "ne": sp.Ne, "lt": sp.Lt, "le": sp.Le, "gt": sp.Gt, "ge": sp.Ge}[node.op]
        return rel(lhs, rhs)
    raise LogicError("量詞要另外處理")


def _subst(obj, env: dict):
    import sympy as sp

    if not env:
        return obj
    rep = {sp.Symbol(k): v for k, v in env.items()}
    return obj.subs(rep) if hasattr(obj, "subs") else obj


def _contains(item, the_set):
    import sympy as sp

    r = the_set.contains(item)
    if r in (sp.true, sp.false):
        return r
    # x\in\mathbb{Z} 而 x 是帶假設的符號：用假設判斷
    flag = {sp.S.Integers: item.is_integer, sp.S.Rationals: item.is_rational, sp.S.Reals: item.is_extended_real,
            sp.S.Complexes: item.is_complex, sp.S.Naturals: (item.is_integer and item.is_positive)
            if item.is_integer is not None and item.is_positive is not None else None}.get(the_set)
    if flag is True:
        return sp.true
    if flag is False:
        return sp.false
    return r


def _quantifiers(node: Node) -> bool:
    return node.kind == "quant" or any(isinstance(a, Node) and _quantifiers(a) for a in node.args)


def _names(node: Node) -> set[str]:
    """命題裡出現、沒被量詞綁住的變數名。"""
    if node.kind == "quant":
        return _names(node.args[0]) - {node.var}
    if node.kind == "rel":
        left, right = node.args
        if node.op in ("in", "notin"):
            objs = [_expr(left), _take_set(right)[0]]
        elif node.op in ("sub", "sup"):
            objs = [_take_set(left)[0], _take_set(right)[0]]
        else:
            objs = [_expr(left), _expr(right)]
        return {str(x) for o in objs for x in getattr(o, "free_symbols", set())}
    out = set()
    for a in node.args:
        if isinstance(a, Node):
            out |= _names(a)
    return out


# ── 判定 ──────────────────────────────────────────────────────────────

@dataclass
class Verdict:
    value: bool | None            # True／False／None（無法判定）
    sure: bool = True             # False：只靠抽樣
    note: str = ""                # 反例、例子、說明（便利貼格式）


def _assumed(name: str, domain):
    import sympy as sp

    kw = {}
    if domain == sp.S.Integers:
        kw = {"integer": True}
    elif domain == sp.S.Naturals:
        kw = {"integer": True, "positive": True}
    elif domain == sp.S.Rationals:
        kw = {"rational": True}
    elif domain == sp.S.Reals or domain is None:
        kw = {"real": True}
    elif domain == sp.S.Complexes:
        kw = {"complex": True}
    elif isinstance(domain, sp.Set) and domain.is_subset(sp.S.Reals):
        kw = {"real": True}
    return sp.Symbol(name, **kw)


def _bool_value(b):
    """沒有自由變數的布林式 → True／False／None（數值比較有容差）。"""
    import sympy as sp

    if b is sp.true or b is True:
        return True
    if b is sp.false or b is False:
        return False
    if isinstance(b, sp.And):
        vals = [_bool_value(a) for a in b.args]
        return False if False in vals else (None if None in vals else True)
    if isinstance(b, sp.Or):
        vals = [_bool_value(a) for a in b.args]
        return True if True in vals else (None if None in vals else False)
    if isinstance(b, sp.Not):
        v = _bool_value(b.args[0])
        return None if v is None else not v
    if isinstance(b, sp.Implies):
        a, c = (_bool_value(x) for x in b.args)
        return True if a is False or c is True else (False if a is True and c is False else None)
    if isinstance(b, sp.Equivalent):
        vals = [_bool_value(a) for a in b.args]
        return None if None in vals else len(set(vals)) == 1
    if isinstance(b, sp.core.relational.Relational):
        try:
            diff = sp.simplify(b.lhs - b.rhs)
            if diff.is_zero is not None and isinstance(b, (sp.Eq, sp.Ne)):
                return diff.is_zero if isinstance(b, sp.Eq) else not diff.is_zero
            d = complex(sp.N(diff, 30))
            scale = 1e-9 * (1 + abs(complex(sp.N(b.lhs))) + abs(complex(sp.N(b.rhs))))
            if abs(d.imag) > scale:
                return None if not isinstance(b, (sp.Eq, sp.Ne)) else isinstance(b, sp.Ne)
            d = d.real
            if isinstance(b, sp.Eq):
                return abs(d) <= scale
            if isinstance(b, sp.Ne):
                return abs(d) > scale
            if isinstance(b, sp.Lt):
                return d < -scale
            if isinstance(b, sp.Le):
                return d <= scale
            if isinstance(b, sp.Gt):
                return d > scale
            if isinstance(b, sp.Ge):
                return d >= -scale
        except (TypeError, ValueError, ZeroDivisionError):
            return None
    try:
        s = sp.simplify(b)
        if s is sp.true:
            return True
        if s is sp.false:
            return False
    except Exception:
        pass
    return None


def _samples(domain, count: int):
    """在定義域裡挑幾個代表值（小整數、分數、無理數、很大很小的數）。"""
    import sympy as sp

    if isinstance(domain, sp.FiniteSet):
        return list(domain.args)
    if domain == sp.S.Naturals:
        base = list(range(1, 31)) + [50, 97, 100, 1000]
    elif domain.is_subset(sp.S.Integers):
        base = [0, 1, -1, 2, -2, 3, -3] + [k for k in range(4, 21)] + [-k for k in range(4, 21)] + [100, -100, 1001]
    elif domain == sp.S.Complexes:
        base = [0, 1, -1, sp.I, -sp.I, 1 + sp.I, 2 - 3 * sp.I, sp.Rational(1, 2), 3, -5]
    else:
        base = [0, 1, -1, 2, -2, sp.Rational(1, 2), -sp.Rational(1, 2), 3, -3, sp.Rational(1, 3), 10, -10,
                sp.Rational(1, 10), -sp.Rational(1, 10), sp.pi, -sp.pi, sp.E, sp.sqrt(2), -sp.sqrt(2), 5, -7,
                sp.Rational(3, 2), sp.Rational(-5, 2), 100, -100, sp.Rational(1, 1000), -sp.Rational(1, 1000),
                1000, sp.pi / 2, sp.pi / 6, 4, 6, -4, 7, sp.Rational(7, 3), -sp.Rational(9, 4)]
        if isinstance(domain, sp.Interval) and domain.inf.is_finite and domain.sup.is_finite:
            lo, hi = domain.inf, domain.sup
            base = [lo + (hi - lo) * sp.Rational(k, 16) for k in range(17)] + base
    out = []
    for v in base:
        v = sp.sympify(v)
        if domain.contains(v) is sp.true:
            out.append(v)
        if len(out) >= count:
            break
    return out


def _pick(s, domain):
    """從集合 s 裡挑一個好看的元素當例子／反例。"""
    import sympy as sp

    if isinstance(s, sp.FiniteSet) and s.args:
        def size(v):
            try:
                return abs(complex(sp.N(v)))
            except TypeError:  # 含符號（裡層量詞把外層變數當符號時）
                return float("inf")
        return sorted(s.args, key=lambda v: (size(v), str(v)))[0]
    for v in _samples(domain, 200) + [sp.Rational(1, 7), 42]:
        try:
            if s.contains(v) is sp.true:
                return v
        except Exception:
            continue
    if isinstance(s, sp.Interval):
        a, b = s.inf, s.sup
        if a.is_finite and b.is_finite:
            return (a + b) / 2
        if a.is_finite:
            return a + 1
        if b.is_finite:
            return b - 1
        return sp.Integer(0)
    if isinstance(s, sp.Union):
        return _pick(s.args[0], domain)
    return None


def _solution_set(b, sym, domain):
    """滿足布林式 b 的 sym 值構成的集合（在 domain 裡）；做不到回傳 None。"""
    import sympy as sp

    if b is sp.true:
        return domain
    if b is sp.false:
        return sp.S.EmptySet
    if sym not in b.free_symbols:
        v = _bool_value(b)
        return None if v is None else (domain if v else sp.S.EmptySet)
    if isinstance(b, sp.And):
        parts = [_solution_set(a, sym, domain) for a in b.args]
        return None if None in parts else sp.Intersection(*parts)
    if isinstance(b, sp.Or):
        parts = [_solution_set(a, sym, domain) for a in b.args]
        return None if None in parts else sp.Union(*parts)
    if isinstance(b, sp.Not):
        a = _solution_set(b.args[0], sym, domain)
        return None if a is None else sp.Complement(domain, a)
    if isinstance(b, sp.Implies):
        a, c = (_solution_set(x, sym, domain) for x in b.args)
        return None if a is None or c is None else sp.Union(sp.Complement(domain, a), c)
    if isinstance(b, sp.Equivalent):
        a, c = (_solution_set(x, sym, domain) for x in b.args)
        if a is None or c is None:
            return None
        return sp.Union(sp.Intersection(a, c), sp.Complement(domain, sp.Union(a, c)))
    if isinstance(b, sp.Contains) and b.args[0] == sym:
        return sp.Intersection(b.args[1], domain)
    if isinstance(b, sp.core.relational.Relational):
        base = sp.S.Complexes if domain == sp.S.Complexes else sp.S.Reals
        if base == sp.S.Complexes and not isinstance(b, (sp.Eq, sp.Ne)):
            return None
        try:
            sol = sp.solveset(b, sym, base)
        except Exception:
            return None
        if sol.has(sp.ConditionSet):
            return None
        return sol if domain == base else sp.Intersection(sol, domain)
    return None


def _plain(b, names: dict):
    """把帶假設的符號換回一般符號，讓 solveset 能用。"""
    import sympy as sp

    return b.xreplace({v: sp.Symbol(k) for k, v in names.items()})


def decide(node: Node, env: dict | None = None) -> Verdict:
    env = dict(env or {})
    if not _quantifiers(node):
        b = _to_sympy(node, env)
        if b.free_symbols:
            return Verdict(None, note=tr("還有沒指定的變數"))
        return Verdict(_bool_value(b))
    if node.kind == "quant":
        return _decide_quant(node, env)
    if node.kind == "not":
        r = decide(node.args[0], env)
        return Verdict(None if r.value is None else not r.value, r.sure)
    a, c = (decide(x, env) for x in node.args)
    if node.kind == "imp":
        a = Verdict(None if a.value is None else not a.value, a.sure)
    if node.kind in ("and", "or", "imp"):
        decisive = False if node.kind == "and" else True
        for r in (a, c):
            if r.value is decisive and r.sure:
                return Verdict(decisive)
        if None in (a.value, c.value):
            return Verdict(None)
        v = (a.value and c.value) if node.kind == "and" else (a.value or c.value)
        return Verdict(v, a.sure and c.sure)
    if None in (a.value, c.value):
        return Verdict(None)
    return Verdict(a.value == c.value, a.sure and c.sure)


def _decide_quant(node: Node, env: dict) -> Verdict:
    import sympy as sp

    body, name, kind = node.args[0], node.var, node.op
    domain = _subst(node.domain, env) if node.domain is not None else sp.S.Reals
    vlatex = sp.latex(sp.Symbol(name))
    if domain is sp.S.EmptySet:
        return Verdict(kind == "forall", note=tr("定義域是空集合"))

    if _quantifiers(body):
        return _decide_nested(node, env, domain, vlatex)

    sym = _assumed(name, domain)
    b = _to_sympy(body, {**env, name: sym})
    # 1. 帶定義域假設直接化簡（恆等式、n² 是整數之類）
    try:
        direct = sp.simplify(b)
    except Exception:
        direct = b
    if direct is sp.true and kind == "forall":
        return Verdict(True)
    if direct is sp.true and kind == "exists":
        return Verdict(True, note=_example_note(vlatex, _pick(domain, domain)))
    if direct is sp.false:
        if kind == "forall":
            return Verdict(False, note=_counter_note(vlatex, _pick(domain, domain)))
        return Verdict(False, note=tr("沒有任何值成立"))
    # 2. 求出「使它成立的值」構成的集合
    plain = sp.Symbol(name)
    sat = _solution_set(_plain(b, {name: sym}), plain, domain)
    if sat is not None:
        if kind == "forall":
            rest = sp.Complement(domain, sat)
            if rest.is_empty is True:
                return Verdict(True)
            if rest.is_empty is False:
                return Verdict(False, note=_counter_note(vlatex, _pick(rest, domain)))
            if isinstance(sat, sp.FiniteSet) and domain.is_finite_set is False:
                # 只有有限個值成立，定義域卻是無限的（含符號時 SymPy 判斷不了 Complement 是否為空）
                if sat.free_symbols:
                    return Verdict(False)
                bad = next((v for v in _samples(domain, 8) if v not in sat.args), None)
                return Verdict(False, note=_counter_note(vlatex, bad))
        elif sat.is_empty is True:
            return Verdict(False, note=tr("沒有任何值成立"))
        elif sat.is_empty is False:
            if kind == "exists":
                return Verdict(True, note=_example_note(vlatex, _pick(sat, domain)))
            if isinstance(sat, sp.FiniteSet):
                if len(sat) == 1:
                    return Verdict(True, note=_example_note(vlatex, sat.args[0], tr("唯一的值：")))
                return Verdict(False, note=tr("不只一個：{math}", math=f"${vlatex} \\in {sp.latex(sat)}$"))
            if isinstance(sat, sp.Interval):
                return Verdict(False, note=tr("不只一個：{math}", math=f"${vlatex} \\in {sp.latex(sat)}$"))

    # 3. 代值抽樣
    def one(v):
        return _bool_value(_to_sympy(body, {**env, name: v})), True, ""
    return _sample_decide(kind, vlatex, domain, one, SAMPLES)


def _decide_nested(node: Node, env: dict, domain, vlatex) -> Verdict:
    """量詞裡面還有量詞（∀x∀y、∀x∃y …）。"""
    import sympy as sp

    body, name, kind = node.args[0], node.var, node.op
    if kind == "forall":
        # ∀x∀y…：全部變數一起帶假設化簡（恆等式一次證完）
        chain, inner = [node], body
        while inner.kind == "quant" and inner.op == "forall":
            chain.append(inner)
            inner = inner.args[0]
        if not _quantifiers(inner):
            syms = dict(env)
            for q in chain:
                d = _subst(q.domain, syms) if q.domain is not None else sp.S.Reals
                syms[q.var] = _assumed(q.var, d)
            try:
                if sp.simplify(_to_sympy(inner, syms)) is sp.true:
                    return Verdict(True)
            except Exception:
                pass

    def nested(v):
        r = decide(body, {**env, name: v})
        return r.value, r.sure, r.note

    r = _sample_decide(kind, vlatex, domain, nested, NESTED_SAMPLES)
    if not r.sure and (kind, r.value) in (("forall", True), ("exists", False)):
        # 代值的結果一致：再把 x 當成一般的符號判斷裡層，得到同樣的確定結果就算證明了
        # （例：∀x∃y, x+y=0 → y = -x；∃x∀y, y>x → 對任何 x，y = x 都不行）
        try:
            sym = decide(body, {**env, name: _assumed(name, domain)})
            if sym.sure and sym.value is r.value:
                return Verdict(r.value)
        except Exception:
            pass
    return r


def _sample_decide(kind, vlatex, domain, fn, count) -> Verdict:
    """在定義域裡代值。找到反例（∀）或例子（∃）是確定的；只靠「都成立」則是大概。"""
    import sympy as sp

    pts = _samples(domain, count)
    if not pts:
        return Verdict(None, note=tr("定義域裡挑不出值來檢查"))
    rows = []
    for v in pts:
        try:
            val, sure, inner = fn(v)
        except Exception:
            val, sure, inner = None, False, ""
        if kind == "forall" and val is False and sure:
            return Verdict(False, note=_join(_counter_note(vlatex, v), inner, tr("反例：")))
        if kind == "exists" and val is True and sure:
            return Verdict(True, note=_join(_example_note(vlatex, v), inner, tr("例如：")))
        rows.append((v, val, sure))
    known = [r for r in rows if r[1] is not None]
    if not known:
        return Verdict(None, note=tr("代值也判斷不出來"))
    exhaustive = isinstance(domain, sp.FiniteSet) and len(known) == len(rows) and all(r[2] for r in rows)
    trues = [r[0] for r in known if r[1]]
    falses = [r[0] for r in known if not r[1]]
    if kind == "forall":
        if falses:
            return Verdict(False, sure=False, note=_counter_note(vlatex, falses[0]))
        if exhaustive:
            return Verdict(True)
        return Verdict(True, sure=False, note=tr("代了 {n} 個值都成立，沒有嚴格證明", n=len(known)))
    if kind == "exists":
        if trues:
            return Verdict(True, sure=False, note=_example_note(vlatex, trues[0]))
        if exhaustive:
            return Verdict(False, note=tr("沒有任何值成立"))
        return Verdict(False, sure=False, note=tr("代了 {n} 個值都找不到成立的例子", n=len(known)))
    sure_trues = [r[0] for r in known if r[1] and r[2]]
    if len(sure_trues) >= 2:
        pair = f"${vlatex} = {sp.latex(sure_trues[0])}$" + tr("、") + f"${sp.latex(sure_trues[1])}$"
        return Verdict(False, note=tr("不只一個：{math}", math=pair))
    if exhaustive:
        if len(trues) == 1:
            return Verdict(True, note=_example_note(vlatex, trues[0], tr("唯一的值：")))
        return Verdict(False, note=tr("沒有任何值成立") if not trues else "")
    return Verdict(None, sure=False, note=tr("代值無法確定是否唯一"))


def _join(note: str, inner: str, label: str) -> str:
    """外層的反例／例子接上裡層的（x = -1、y = 0）。"""
    return note + tr("、") + inner[len(label):] if note and inner.startswith(label) else note


def _example_note(vlatex, v, label: str | None = None) -> str:
    import sympy as sp

    return "" if v is None else (label or tr("例如：")) + f"${vlatex} = {sp.latex(v)}$"


def _counter_note(vlatex, v) -> str:
    import sympy as sp

    return "" if v is None else tr("反例：") + f"${vlatex} = {sp.latex(v)}$"


def evaluate(src: str) -> dict:
    """命題 → hw_compute 的結果格式（kind = "truth"）。src 要先經過 hw_compute.normalize。"""
    from . import hw_compute

    src = from_unicode(src)
    node = parse(src)
    if "i" in _bound(node):  # \forall i\in\mathbb{Z}：這裡的 i 是變數，不是虛數單位
        hw_compute._imaginary_i[0] = False
        try:
            return _evaluate(parse(src), src)
        finally:
            hw_compute._imaginary_i[0] = True
    return _evaluate(node, src)


def _bound(node: Node) -> set[str]:
    """被量詞綁住的變數名。"""
    out = {node.var} if node.kind == "quant" else set()
    for a in node.args:
        if isinstance(a, Node):
            out |= _bound(a)
    return out


def _evaluate(node: Node, src: str) -> dict:
    free = sorted(_names(node))
    for n in reversed(free):
        node = Node("quant", [node], op="forall", var=n, domain=None)
    v = decide(node)
    if v.value is None:
        verdict, paste = tr("無法判定"), "?"
    elif v.value:
        verdict, paste = (tr("T（真）"), "T") if v.sure else (tr("大概是 T（真）"), "T?")
    else:
        verdict, paste = (tr("F（假）"), "F") if v.sure else (tr("大概是 F（假）"), "F?")
    notes = [n for n in (v.note,) if n]
    if free:
        notes.append(tr("（{names} 視為任意實數）", names=tr("、").join(f"${n}$" for n in free)))
    return {"ok": True, "kind": "truth", "value": v.value, "sure": v.sure, "verdict": verdict,
            "display": f"${src}$　⇒　{verdict}" + ("\n" + "　".join(notes) if notes else ""),
            "paste": paste, "full": f"${src}$ ⇒ {paste}"}
