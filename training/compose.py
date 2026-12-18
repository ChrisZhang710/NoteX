"""把 MathWriting 的「單一符號」真人筆跡拼成短式子：{3}、{1,2,x}、A⊂B、x∈A、x=5、25+3= …（D36）。

    .venv-train\\Scripts\\python training\\compose.py [--n 60000]

為什麼：MathWriting 的整條式子多半很長，「大括號裡只有一兩個字」「兩個大寫字母中間一個 ⊂」這種
手寫計算板最常見的短式子很少，第一次微調後 {3} 反而常認成 \\hat{3} 或矩陣。
符號筆跡是真人寫的（symbols 每種約 30 份），位置照手寫習慣排：小寫字母只有大寫的六成高、坐在基線上，
括號比字高、運算子在中間，所以 x（小）和 X（大）分得出來。

輸出 devdata\\train\\ink_short\\（格式同 prepare.py 的 ink_train），train.py `--short 0.2` 會混進去。
"""

from __future__ import annotations

import multiprocessing as mp
import random
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare import HEIGHT_PT, MW, OUT, parse, save  # noqa: E402

# 每類符號的上緣、下緣（字高 1 的單位，往下為正，基線在 1）
TALL = (0.0, 1.0)
PLACE = {
    **{d: TALL for d in "0123456789"},
    **{c: TALL for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
    **{c: (0.4, 1.0) for c in "acemnorsuvwxz"},     # 小寫：實際高度在 place() 裡再隨機 0.5–0.65
    **{c: (0.0, 1.0) for c in "bdhklt"},
    **{c: (0.4, 1.35) for c in "gpqy"},
    "\\{": (-0.15, 1.2), "\\}": (-0.15, 1.2), "(": (-0.15, 1.2), ")": (-0.15, 1.2),
    "=": (0.4, 0.75), "+": (0.25, 0.85), "\\times": (0.32, 0.8), "\\subset": (0.25, 0.85),
    "\\subseteq": (0.2, 0.95), "\\in": (0.25, 0.85), ",": (0.8, 1.2), "-": None,
}
DIGITS = list("0123456789")
LOWER = list("abcnxyzt") + ["x"] * 3        # x 和 X 最常混：多抽一些
UPPER = list("ABCNRSXY") + ["X"]


def _strokes_of(path: str):
    r = parse(path)
    return r if r and r[0] in PLACE else None


def load_symbols() -> dict[str, list[list[np.ndarray]]]:
    files = [str(p) for p in (MW / "symbols").glob("*.inkml")]
    with mp.Pool(max(2, mp.cpu_count() - 2)) as pool:
        found = [r for r in pool.map(_strokes_of, files, chunksize=64) if r]
    out: dict[str, list[list[np.ndarray]]] = {}
    for tex, strokes in found:
        out.setdefault(tex, []).append(strokes)
    return out


def place(strokes: list[np.ndarray], sym: str, x: float, rnd: random.Random) -> tuple[list[np.ndarray], float]:
    """把一個符號縮放、移到 x 開始的位置；回傳筆畫與右緣。"""
    allp = np.concatenate(strokes)
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    w, h = max(float(hi[0] - lo[0]), 1e-3), max(float(hi[1] - lo[1]), 1e-3)
    jitter = rnd.uniform(-0.06, 0.06)
    size = rnd.uniform(0.9, 1.1)
    if PLACE[sym] is None:                                  # 減號：照寬度
        k = 0.5 * size / w
        top = 0.55 - h * k / 2 + jitter
    else:
        top, bottom = PLACE[sym]
        if (top, bottom) == (0.4, 1.0):
            top = 1.0 - rnd.uniform(0.5, 0.65)
        k = (bottom - top) * size / h
        top += jitter
    k = min(k, 1.3 / w) if w * k > 1.3 else k               # 太寬的（被壓扁寫的）不要變更寬
    moved = [((s - lo) * k + np.array([x, top])).astype(np.float32) for s in strokes]
    return moved, x + w * k


def expression(rnd: random.Random) -> list[str]:
    """隨機短式子，回傳符號序列。"""
    def num(n_max=2):
        return [rnd.choice(DIGITS[1:])] + [rnd.choice(DIGITS) for _ in range(rnd.randrange(n_max))]

    def item():
        r = rnd.random()
        return num() if r < 0.5 else [rnd.choice(LOWER)] if r < 0.8 else [rnd.choice(UPPER)]

    kind = rnd.random()
    if kind < 0.35:                                         # 集合
        out = ["\\{"]
        for i in range(rnd.choice([1, 1, 2, 2, 3, 4])):
            out += ([","] if i else []) + item()
        return out + ["\\}"]
    if kind < 0.55:                                         # 包含、屬於
        rel = rnd.choice(["\\subset", "\\subset", "\\subseteq", "\\in"])
        left = [rnd.choice(LOWER)] if rel == "\\in" or rnd.random() < 0.3 else [rnd.choice(UPPER)]
        return left + [rel, rnd.choice(UPPER)]
    if kind < 0.85:                                         # 算式、方程式
        a, b = num(2), num(1) if rnd.random() < 0.5 else [rnd.choice(LOWER)]
        op = rnd.choice(["+", "-", "\\times", "="])
        tail = rnd.choice([[], ["="], ["="] + num(1)])
        return a + [op] + b + (tail if op != "=" else [])
    return num(3)                                           # 單純的數字（25、5、530）


def label_of(seq: list[str]) -> str:
    """符號之間空一格（train.target_text 會再切成 token，空格不影響）。"""
    return " ".join(seq)


def make(rnd: random.Random, symbols) -> tuple[str, list[np.ndarray]] | None:
    seq = expression(rnd)
    if any(s not in symbols for s in seq):
        return None
    strokes, x = [], 0.0
    for s in seq:
        moved, right = place(rnd.choice(symbols[s]), s, x, rnd)
        strokes += moved
        x = right + rnd.uniform(0.12, 0.35) + (0.15 if s == "," else 0.0)
    return label_of(seq), [s * HEIGHT_PT for s in strokes]


def main() -> None:
    a = sys.argv[1:]
    n = int(a[a.index("--n") + 1]) if "--n" in a else 60_000
    symbols = load_symbols()
    print("符號：", {k: len(v) for k, v in sorted(symbols.items())})
    rnd = random.Random(11)
    items = []
    while len(items) < n:
        r = make(rnd, symbols)
        if r:
            items.append(r)
    for tex, _ in items[:12]:
        print("  ", tex)
    save(OUT / "ink_short", items)
    print(f"存了 {len(items)} 題到 {OUT / 'ink_short'}")


if __name__ == "__main__":
    main()
