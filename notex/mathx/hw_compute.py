"""手寫（或框選）公式的計算：LaTeX → SymPy → 算出等號右邊，或解出未知數（M6）。

在計算核心行程裡執行（閱讀器送 `run(tex, mode)` 給 KernelWorker），所以算很久時可以按「中斷」，
也不會卡住介面。`compute` 是純函式，測試直接呼叫。

- mode = "auto"：有等號且右邊不是空的 → 解方程；否則 → 求值。
- mode = "eval"：求值（尾巴的「=」會去掉）。
- mode = "solve"：解方程；沒有等號的式子當作「= 0」。多條方程式用 \\\\ 分行（cases、aligned 也可以）。
  不等式（x^2-4<0）解出範圍。
- mode = "truth"：判斷命題真假，回傳 T／F（見 logic.py）；沒被量詞綁住的變數當作任意實數。
  auto 遇到 ∀ ∃ ∈ ∧ ∨ ¬ ⇒ ⇔，或不含變數的等式、不等式，也會走這條。

已知限制：SymPy 的 parse_latex 不認識矩陣；dx 前面要有乘號以外的東西時偶爾解析錯，請在確認小窗裡改。
"""

from __future__ import annotations

import json
import re

MARKER = "\x00NOTEX_HW\x00"
_PREFERRED = "xyztsuvwabcnkmpqr"  # 解方程時，未知數優先順序（x 先）


def normalize(tex: str) -> str:
    """把辨識結果整理成 parse_latex 讀得懂的樣子。"""
    s = tex.strip().strip("$").strip()
    s = re.sub(r"\\operatorname\*?\{([a-zA-Z ]+)\}", lambda m: "\\" + m.group(1).replace(" ", "") + " ", s)
    s = re.sub(r"\\(begin|end)\{(cases|aligned|align\*?|array|gathered)\}(\{[a-z]*\})?", "", s)
    s = re.sub(r"\\mathrm\{([a-zA-Z ]*)\}", lambda m: m.group(1).replace(" ", ""), s)
    s = re.sub(r"\\[,!;:]|~|\\quad|\\qquad", " ", s)
    s = s.replace("&", "").replace("\\dfrac", "\\frac").replace("\\div", "/").replace("\\le ", "\\leq ")
    # 指令後面接字母時要留一個空白（\sin x），其他空白都拿掉（2 y → 2y、d t → dt）
    s = re.sub(r"(\\[a-zA-Z]+)\s+(?=[a-zA-Z0-9])", "\\1\x00", s)
    s = re.sub(r"\s+", "", s).replace("\x00", " ")
    return s


def _parse(tex: str):
    import sympy as sp
    from sympy.parsing.latex import parse_latex

    expr = parse_latex(tex)
    consts = {sp.Symbol("e"): sp.E, sp.Symbol("pi"): sp.pi}  # 手寫的 e 幾乎都是自然常數；\pi 有時被解析成符號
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


def full_line(body: str, answer: str) -> str:
    """整條算式連答案（手寫計算板「貼到書頁」用）：$x^2-4=0$ ⇒ $x = -2,\\; 2$。聯立的每行各自一段公式。"""
    eqs = "，".join(f"${line.strip()}$" for line in _split_lines(body) if line.strip()) or f"${body}$"
    return f"{eqs} ⇒ {answer}"


def compute(tex: str, mode: str = "auto") -> dict:
    """回傳 {"ok", "kind": "value"|"solve"|"truth", "display": 確認小窗顯示, "paste": 只有答案,
    "full": 整條算式連答案, "error"}。

    display／paste／full 都是便利貼格式的文字（數學放在 $…$ 裡，外面可以有中文）。
    paste 給書頁上的套索辨識用（手寫已經在書頁上，只補答案）；full 給手寫計算板（算式不在書頁上）。
    """
    import sympy as sp

    from . import logic

    src = normalize(logic.from_unicode(tex))
    if not src:
        return {"ok": False, "error": "沒有內容"}
    if re.search(r"[+\-*/^_]$|\\(times|cdot|div)$", src.rstrip("=")):
        return {"ok": False, "error": "式子好像沒寫完（最後是運算符號）", "normalized": src}
    trailing_eq = src.endswith("=")
    body = src.rstrip("=")
    has_rhs = bool(_top_level_eq(body))
    try:
        if mode == "truth" or (mode == "auto" and logic.looks_logical(body)):
            return logic.evaluate(body)
        if logic.has_inequality(body):
            return _inequality(body, mode)
    except logic.LogicError as exc:
        return {"ok": False, "error": f"看不懂這個命題（{exc}）", "normalized": src}
    except Exception as exc:
        msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        return {"ok": False, "error": f"判斷不出來（{msg[:160]}）", "normalized": src}
    if mode == "auto":
        mode = "solve" if has_rhs else "eval"
    try:
        if mode == "eval" and not has_rhs:
            outs = []
            for variant in _expand_pm(body):  # ±：正負兩個都算
                value = sp.simplify(_parse(variant).doit())
                out = sp.latex(value)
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
            if cut:
                lhs, rhs = line[:cut[0]], line[cut[0] + 1:]
                eqs.append(_parse(lhs) - _parse(rhs))
            else:
                eqs.append(_parse(line))
        eqs = [sp.sympify(e).doit() for e in eqs]
        syms = _unknowns(eqs, len(eqs))
        if not set().union(*(e.free_symbols for e in eqs)):  # 沒有未知數：判斷等式真假
            return logic.evaluate(body)
        try:
            sols = sp.solve(eqs, syms, dict=True)
        except NotImplementedError:
            sols = []
            if len(eqs) == 1 and len(syms) == 1:  # 解析解找不到：數值解
                sols = [{syms[0]: sp.nsolve(eqs[0], syms[0], 1)}]
        if not sols:
            return {"ok": True, "kind": "solve", "display": f"${body}$　無解", "paste": "無解",
                    "full": full_line(body, "無解")}
        if len(syms) == 1:
            s = syms[0]
            vals = [sol[s] for sol in sols if s in sol]
            out = f"{sp.latex(s)} = " + r",\; ".join(sp.latex(v) for v in vals)
        else:
            parts = []
            for sol in sols:
                parts.append(r",\; ".join(f"{sp.latex(k)} = {sp.latex(v)}" for k, v in sol.items()))
            out = r"\quad / \quad ".join(parts)
        return {"ok": True, "kind": "solve", "display": f"${body}$　⇒　${out}$", "paste": f"${out}$",
                "full": full_line(body, f"${out}$")}
    except Exception as exc:  # 解析或計算失敗：給使用者看原因，讓他改 LaTeX
        msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        return {"ok": False, "error": f"看不懂這個式子（{msg[:160]}）", "normalized": src}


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
        out, paste = "無解", "無解"
    elif sat == sp.S.Reals:
        out = f"${name} \\in \\mathbb{{R}}$（任意實數都成立）"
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
                return {"ok": False, "error": "已中斷"}
            return {"ok": False, "error": f"{o.get('ename')}: {o.get('evalue')}"}
    return None
