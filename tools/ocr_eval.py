"""手寫公式辨識的評分：同一份題目比較不同模型（或改過的排序規則）。

    .venv\\Scripts\\python tools\\ocr_eval.py [模型資料夾名稱 …] [--synth N] [--mw N] [--printed] [--fast]

題目有三種：
- synth：用筆畫模擬的「容易認錯的符號」（5、⊂、x、大括號…），加隨機歪斜、抖動、大小；每題 N 份。
- mw：MathWriting 的 test 真人手寫（devdata\\mathwriting，見 training\\README.md），取前 N 題。
- printed（--printed）：NoteX 自己排版的 20 個教科書式子，確認微調手寫沒有把「框選印刷公式」練壞。
手寫兩種都用 NoteX 自己的 ink.strokes_image 畫成圖，和實際使用時送進模型的圖一樣。

比的是「整條算式完全一樣」（去掉空白、\\mathrm、\\left \\right 這類不影響意思的寫法，見 normalize），
第一名對幾題、前三名裡有幾題。--fast 只做一次貪婪解碼（不 beam search），快很多但只有第一名。
"""

from __future__ import annotations

import math
import os
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


# ---- 模擬手寫的符號（字高 1、左上 (0, 0)）--------------------------------------------
def _arc(cx, cy, rx, ry, a0, a1, n=14):
    return [(cx + rx * math.cos(a0 + (a1 - a0) * i / n), cy + ry * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + 1)]


GLYPHS = {
    "5": lambda: [[(0.75, 0), (0.15, 0)], [(0.15, 0), (0.1, 0.45)] + _arc(0.4, 0.68, 0.32, 0.3, -2.4, 2.6)],
    "5b": lambda: [[(0.15, 0), (0.1, 0.45)] + _arc(0.4, 0.68, 0.32, 0.3, -2.4, 2.6), [(0.15, 0.02), (0.75, 0)]],
    "sub": lambda: [[(0.85, 0.15), (0.45, 0.15)] + _arc(0.45, 0.5, 0.35, 0.35, -math.pi / 2, -3 * math.pi / 2, 12)[1:]
                    + [(0.85, 0.85)]],
    "x": lambda: [[(0, 0.3), (0.6, 1)], [(0.6, 0.3), (0, 1)]],
    "A": lambda: [[(0, 1), (0.35, 0), (0.7, 1)], [(0.15, 0.6), (0.55, 0.6)]],
    "B": lambda: [[(0, 0), (0, 1)], [(0, 0)] + _arc(0.25, 0.25, 0.3, 0.25, -math.pi / 2, math.pi / 2, 8)
                  + _arc(0.28, 0.75, 0.35, 0.25, -math.pi / 2, math.pi / 2, 8)[1:] + [(0, 1)]],
    "+": lambda: [[(0.1, 0.5), (0.8, 0.5)], [(0.45, 0.15), (0.45, 0.85)]],
    "2": lambda: [_arc(0.38, 0.3, 0.3, 0.27, -2.8, 0.5, 8) + [(0.05, 1), (0.75, 1)]],
    "3": lambda: [_arc(0.35, 0.27, 0.27, 0.24, -2.6, 1.5, 7) + _arc(0.35, 0.74, 0.3, 0.26, -1.5, 2.6, 7)],
    "=": lambda: [[(0.1, 0.38), (0.75, 0.38)], [(0.1, 0.65), (0.75, 0.65)]],
    "1": lambda: [[(0.35, 0), (0.35, 1)]],
    ",": lambda: [[(0.2, 0.85), (0.15, 1.1)]],
    "{": lambda: [_arc(0.55, 0.2, 0.2, 0.2, -1.2, -math.pi, 5) + [(0.35, 0.42)]
                  + _arc(0.15, 0.5, 0.2, 0.08, -math.pi / 2, math.pi / 2, 4)[2:] + [(0.35, 0.58)]
                  + _arc(0.55, 0.8, 0.2, 0.2, math.pi, 1.2, 5)],
    "}": lambda: [_arc(0.05, 0.2, 0.2, 0.2, -1.95, 0, 5) + [(0.25, 0.42)]
                  + _arc(0.45, 0.5, 0.2, 0.08, -math.pi / 2, -3 * math.pi / 2, 4)[2:] + [(0.25, 0.58)]
                  + _arc(0.05, 0.8, 0.2, 0.2, 0, 1.95, 5)],
}
SYNTH = {  # 正確答案 → 字
    "5": ["5"], "5（先豎後橫）": ["5b"], "25": ["2", "5"], "5+2": ["5", "+", "2"], "x=5": ["x", "=", "5"],
    "A\\subset B": ["A", "sub", "B"], "x\\subset A": ["x", "sub", "A"],
    "\\{1,2\\}": ["{", "1", ",", "2", "}"], "\\{x\\}": ["{", "x", "}"], "\\{3\\}": ["{", "3", "}"],
}
SYNTH_ANSWER = {"5（先豎後橫）": "5"}


def synth_strokes(names: list[str], rnd: random.Random) -> list[list[tuple[float, float]]]:
    """一串字的筆畫（point 座標），每個點約 1.5 point 一個（像滑鼠）。"""
    strokes, x = [], 0.0
    size, slant = rnd.uniform(14, 30), rnd.uniform(-0.25, 0.2)
    for n in names:
        sc = rnd.uniform(0.85, 1.15)
        for st in GLYPHS[n]():
            pts = [((x + (px + rnd.gauss(0, 0.035) + slant * (1 - py)) * sc) * size,
                    (py + rnd.gauss(0, 0.035)) * sc * size) for px, py in st]
            dense = []
            for (a, b), (c, d) in zip(pts, pts[1:], strict=False):
                k = max(1, int(math.hypot(c - a, d - b) / 1.5))
                dense += [(a + (c - a) * i / k, b + (d - b) * i / k) for i in range(k)]
            dense.append(pts[-1])
            strokes.append(dense)
        x += (0.5 if n == "1" else 0.9) * sc + rnd.uniform(0.15, 0.4)
    return strokes


# ---- MathWriting ----------------------------------------------------------------
def mathwriting_dir() -> Path:
    return ROOT / "devdata" / "mathwriting" / "mathwriting-2024"


def read_inkml(path: Path) -> tuple[str, list[list[tuple[float, float]]]]:
    """(正規化後的 LaTeX, 筆畫)。座標單位是 MathWriting 的原始單位，畫圖前會縮放。"""
    import xml.etree.ElementTree as ET

    root = ET.parse(path).getroot()
    ns = {"i": "http://www.w3.org/2003/InkML"}
    label = ""
    for a in root.findall("i:annotation", ns):
        if a.get("type") == "normalizedLabel":
            label = a.text or ""
        elif a.get("type") == "label" and not label:
            label = a.text or ""
    strokes = []
    for tr in root.findall("i:trace", ns):
        pts = []
        for item in (tr.text or "").split(","):
            v = item.split()
            if len(v) >= 2:
                pts.append((float(v[0]), float(v[1])))
        if pts:
            strokes.append(pts)
    return label, strokes


def fit_strokes(strokes, height_pt: float = 22.0):
    """縮放成大約一行字高（中位數筆畫高度當字高的估計，長式子才不會被縮得很小）。"""
    hs = sorted(max(y for _, y in s) - min(y for _, y in s) for s in strokes)
    ref = max(hs[len(hs) // 2], 1e-6) * 1.6
    k = height_pt / ref
    return [[(x * k, y * k) for x, y in s] for s in strokes]


def mathwriting_items(split: str, n: int, seed: int = 0):
    files = sorted((mathwriting_dir() / split).glob("*.inkml"))
    random.Random(seed).shuffle(files)
    for f in files[:n]:
        label, strokes = read_inkml(f)
        if strokes:
            yield label, fit_strokes(strokes)


# ---- 評分 ---------------------------------------------------------------------
def normalize(tex: str) -> str:
    """只看意思：去掉空白、\\mathrm{x}、\\left \\right、\\displaystyle，統一幾個同義寫法。"""
    s = tex
    for _ in range(3):
        s = re.sub(r"\\(?:mathrm|operatorname\*?|mathit|text)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\(sin|cos|tan|cot|sec|csc|sinh|cosh|tanh|arcsin|arccos|arctan|log|ln|exp|lim|det|max|min)(?![a-zA-Z])",
               r"\1", s)                         # \sin x 和 sin x 一樣
    s = s.replace("\\iint", "\\int\\int").replace("\\varepsilon", "\\epsilon")
    s = re.sub(r"\\(left|right|displaystyle|big|Big|bigl|bigr)(?![a-zA-Z])", "", s)
    s = s.replace("\\leq", "\\le").replace("\\geq", "\\ge").replace("\\neq", "\\ne").replace("\\to", "\\rightarrow")
    s = re.sub(r"\\[,;:! ]|~", "", s)
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"\{([^{}\\])\}", r"\1", s)        # x^{2} → x^2
    return s


# 「框選印刷公式」：微調手寫之後不能把印刷體練壞（D36），用 NoteX 自己排版的教科書常見式子
PRINTED = [
    r"x=\frac{-b\pm\sqrt{b^{2}-4ac}}{2a}", r"\int_{0}^{\infty}e^{-st}f(t)\,dt", r"\sum_{n=1}^{\infty}\frac{1}{n^{2}}=\frac{\pi^{2}}{6}",
    r"\frac{d^{2}y}{dx^{2}}+4y=0", r"\lim_{x\to0}\frac{\sin x}{x}=1", r"A\subset B", r"\{1,2,3\}",
    r"f(x)=x^{3}-5x+2", r"\nabla\cdot\mathbf{E}=\frac{\rho}{\varepsilon_{0}}", r"e^{i\theta}=\cos\theta+i\sin\theta",
    r"\det(A-\lambda I)=0", r"\frac{\partial u}{\partial t}=k\frac{\partial^{2}u}{\partial x^{2}}", r"y=Ce^{-2x}+\frac{1}{5}",
    r"\alpha+\beta=\gamma", r"\sqrt{x^{2}+y^{2}}", r"x\in\mathbb{R}", r"a_{n+1}=2a_{n}+5", r"\log_{2}8=3",
    r"F(s)=\frac{1}{s^{2}+1}", r"\int\!\!\int_{D}xy\,dA",
]


def render_printed(tex: str) -> bytes:
    from PySide6.QtGui import QColor, QImage, QPainter

    from notex.mathx.latex import render_latex
    from notex.ui.ai_panel import image_png

    m = render_latex(tex, size=28, inline=False)
    img = QImage(m.width() + 40, m.height() + 40, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.drawImage(20, 20, m)
    p.end()
    return image_png(img)


def render(strokes) -> bytes:
    from notex.core.annotations import Stroke
    from notex.ui import ink
    from notex.ui.ai_panel import image_png

    return image_png(ink.strokes_image([Stroke.new("", "pen", "#000000", 1.2, s) for s in strokes]))


def evaluate(model_dir: Path, items, fast: bool = False) -> dict:
    import io

    from PIL import Image

    from notex.mathx.formula_ocr import FormulaOCR, pad_square

    ocr = FormulaOCR(model_dir)
    total = top1 = top3 = 0
    by_group: dict[str, list[int]] = {}
    wrong: list[tuple[str, str]] = []
    t0 = time.perf_counter()
    for group, answer, png in items:
        want = normalize(answer)
        hand = group != "printed"
        if fast:
            img = Image.open(io.BytesIO(png))
            got = [ocr.recognize(pad_square(img) if hand else img)[0]]
        else:
            got = ocr.candidates(Image.open(io.BytesIO(png)), handwritten=hand)
        got = [normalize(g) for g in got[:3]]
        ok1, ok3 = bool(got) and got[0] == want, want in got
        total, top1, top3 = total + 1, top1 + ok1, top3 + ok3
        g = by_group.setdefault(group, [0, 0, 0])
        g[0], g[1], g[2] = g[0] + 1, g[1] + ok1, g[2] + ok3
        if not ok1 and len(wrong) < 400:
            wrong.append((answer, got[0] if got else ""))
    return {"total": total, "top1": top1, "top3": top3, "groups": by_group, "wrong": wrong,
            "sec": time.perf_counter() - t0}


def build_items(synth_n: int, mw_n: int, printed: bool = False, seed: int = 7) -> list[tuple[str, str, bytes]]:
    rnd = random.Random(seed)
    items = [("printed", tex, render_printed(tex)) for tex in PRINTED] if printed else []
    for answer, names in SYNTH.items():
        for _ in range(synth_n):
            items.append((f"synth {answer}", SYNTH_ANSWER.get(answer, answer), render(synth_strokes(names, rnd))))
    if mw_n:
        for label, strokes in mathwriting_items("test", mw_n):
            items.append(("mathwriting test", label, render(strokes)))
    return items


def main() -> None:
    from PySide6.QtWidgets import QApplication

    args = sys.argv[1:]
    synth_n = int(args[args.index("--synth") + 1]) if "--synth" in args else 10
    mw_n = int(args[args.index("--mw") + 1]) if "--mw" in args else 0
    fast = "--fast" in args
    names = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] not in ("--synth", "--mw"))]
    names = names or ["pix2text-mfr"]
    _app = QApplication.instance() or QApplication([])
    items = build_items(synth_n, mw_n, "--printed" in args)
    for name in names:
        r = evaluate(ROOT / "models" / name, items, fast)
        print(f"\n== {name}：第一名對 {r['top1']}/{r['total']}（{r['top1'] / r['total']:.1%}），"
              f"前三名有 {r['top3']}/{r['total']}（{r['top3'] / r['total']:.1%}），每題 {r['sec'] / r['total']:.2f} 秒")
        for group, (n, a, b) in r["groups"].items():
            print(f"   {group:24s} {a:4d}/{n:<4d} 前三 {b:4d}/{n}")
        out = ROOT / "spikes" / "out" / f"ocr_eval_{name}.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(f"{a}\t{b}" for a, b in r["wrong"]), encoding="utf-8")


if __name__ == "__main__":
    main()
