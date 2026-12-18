"""MathWriting 的 InkML 整理成訓練用的大陣列，並畫好一批印刷公式（D36）。

    .venv-train\\Scripts\\python training\\prepare.py [--synthetic 150000] [--printed 60000] [--user <書庫資料夾>]
    .venv-train\\Scripts\\python training\\prepare.py --synthetic 400000 --no-printed   # 第三輪：合成全部、印刷沿用
    .venv-train\\Scripts\\python training\\prepare.py --user-only <書庫資料夾>   # 只更新使用者自己的字（MathWriting 已經整理過）

輸出 devdata\\train\\：
- ink_<split>\\：points（float32 N×2，已縮放成字高約 22 point）、stroke_end（每筆最後一點的下一個位置）、
  sample_end（每題最後一筆的下一個位置）、labels.json（LaTeX）、weights（抽樣權重：容易認錯的符號加重）。
  split：train（真人 train＋symbols＋部分 synthetic）、valid。
- printed.npz：印刷公式的 PNG（NoteX 自己的 render_latex 畫的）與 LaTeX，防止模型忘了印刷體。
- ink_user\\（有 --user 時）：使用者自己的字（書庫 ocr_memory 資料表裡有筆跡的那些）。

InkML 要解析 60 萬個檔，用多個行程平行做。
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
import random
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MW = ROOT / "devdata" / "mathwriting" / "mathwriting-2024"
OUT = ROOT / "devdata" / "train"
NS = {"i": "http://www.w3.org/2003/InkML"}
HEIGHT_PT = 22.0
MAX_LABEL = 220          # 字元數；太長的式子模型本來就認不好，也拖慢訓練

# 使用者回報容易認錯的符號：含這些的題目抽樣權重加倍（D36）
HARD = ("\\subset", "\\supset", "\\subseteq", "\\supseteq", "\\{", "\\}", "\\in", "\\times", "5", "x")


def parse(path: str):
    """InkML → (LaTeX, [N×2 陣列…])；壞掉或太長的回傳 None。"""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return None
    label = norm = ""
    for a in root.findall("i:annotation", NS):
        if a.get("type") == "normalizedLabel":
            norm = a.text or ""
        elif a.get("type") == "label":
            label = a.text or ""
    tex = (norm or label).strip()
    if not tex or len(tex) > MAX_LABEL:
        return None
    strokes = []
    for tr in root.findall("i:trace", NS):
        pts = [v[:2] for v in (item.split() for item in (tr.text or "").split(",")) if len(v) >= 2]
        if pts:
            strokes.append(np.array(pts, np.float32))
    if not strokes:
        return None
    return tex, normalize(strokes)


def normalize(strokes: list[np.ndarray]) -> list[np.ndarray]:
    """平移到左上 (0, 0)，縮放成字高約 HEIGHT_PT（用筆畫高度的中位數估字高，長式子才不會被縮很小）。"""
    allp = np.concatenate(strokes)
    lo = allp.min(axis=0)
    hs = sorted(float(s[:, 1].max() - s[:, 1].min()) for s in strokes)
    ref = max(hs[len(hs) // 2] * 1.6, float(allp[:, 1].max() - lo[1]) * 0.25, 1e-3)
    k = HEIGHT_PT / ref
    return [((s - lo) * k).astype(np.float32) for s in strokes]


def save(folder: Path, items: list[tuple[str, list[np.ndarray]]]) -> None:
    """存成一個資料夾：陣列是 .npy（訓練時用 mmap 讀，多個 DataLoader 行程共用不會各吃一份記憶體），LaTeX 是 JSON。"""
    data = pack(items)
    folder.mkdir(parents=True, exist_ok=True)
    for k in ("points", "stroke_end", "sample_end", "weights"):
        np.save(folder / f"{k}.npy", data[k])
    (folder / "labels.json").write_text(json.dumps(list(data["labels"]), ensure_ascii=False), encoding="utf-8")


def pack(items: list[tuple[str, list[np.ndarray]]]) -> dict:
    labels, points, stroke_end, sample_end = [], [], [], []
    n_pts = n_strokes = 0
    for tex, strokes in items:
        labels.append(tex)
        for s in strokes:
            points.append(s)
            n_pts += len(s)
            stroke_end.append(n_pts)
            n_strokes += 1
        sample_end.append(n_strokes)
    weights = np.array([2.0 if any(h in t for h in HARD) else 1.0 for t in labels], np.float32)
    return {"points": np.concatenate(points), "stroke_end": np.array(stroke_end, np.int64),
            "sample_end": np.array(sample_end, np.int64), "labels": np.array(labels, dtype=object),
            "weights": weights}


def parse_dir(names: list[str], pool) -> list:
    return [r for r in pool.imap(parse, names, chunksize=256) if r is not None]


def render_printed(tex: str):
    """印刷公式：NoteX 的 render_latex（透明底）→ 白底 PNG。排版不了的回傳 None。"""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter

    from notex.mathx.latex import LatexError, render_latex

    try:
        img = render_latex(tex, size=random.uniform(16, 30), color="#000000", inline=random.random() < 0.6)
    except (LatexError, Exception):
        return None
    pad = random.randint(4, 16)
    out = QImage(img.width() + 2 * pad, img.height() + 2 * pad, QImage.Format.Format_RGB32)
    out.fill(QColor("white"))
    p = QPainter(out)
    p.drawImage(pad, pad, img)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    out.save(buf, "PNG")
    return tex, bytes(buf.data())


def _init_printed() -> None:
    sys.path.insert(0, str(ROOT))
    from PySide6.QtGui import QGuiApplication

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    global _app
    _app = QGuiApplication.instance() or QGuiApplication([])


def user_samples(library_dir: Path) -> list[tuple[str, list[np.ndarray]]]:
    import sqlite3

    db = sqlite3.connect(library_dir / "library.db")
    out = []
    for tex, ink in db.execute("SELECT tex, ink FROM ocr_memory WHERE ink != ''"):
        strokes = [np.array(s, np.float32).reshape(-1, 2) for s in json.loads(ink) if len(s) >= 2]
        if strokes:
            out.append((tex, normalize(strokes)))
    db.close()
    return out


def main() -> None:
    args = sys.argv[1:]
    if "--user-only" in args:
        user = user_samples(Path(args[args.index("--user-only") + 1]))
        print(f"使用者自己的字 {len(user)}")
        if user:
            save(OUT / "ink_user", user)
        return
    n_syn = int(args[args.index("--synthetic") + 1]) if "--synthetic" in args else 150_000
    n_printed = int(args[args.index("--printed") + 1]) if "--printed" in args else 60_000
    OUT.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(0)
    with mp.Pool(max(2, os.cpu_count() - 2)) as pool:
        train = parse_dir([str(p) for p in (MW / "train").glob("*.inkml")], pool)
        print(f"train 真人 {len(train)}")
        symbols = parse_dir([str(p) for p in (MW / "symbols").glob("*.inkml")], pool)
        print(f"symbols 單一符號 {len(symbols)}")
        syn_files = sorted(str(p) for p in (MW / "synthetic").glob("*.inkml"))
        rnd.shuffle(syn_files)
        synthetic = parse_dir(syn_files[:n_syn], pool)
        print(f"synthetic 合成 {len(synthetic)}")
        valid = parse_dir([str(p) for p in (MW / "valid").glob("*.inkml")], pool)
        print(f"valid {len(valid)}")
    save(OUT / "ink_train", train + symbols + synthetic)
    save(OUT / "ink_valid", valid)
    if "--user" in args:
        user = user_samples(Path(args[args.index("--user") + 1]))
        print(f"使用者自己的字 {len(user)}")
        if user:
            save(OUT / "ink_user", user)
    if "--no-printed" in args and (OUT / "printed.npz").exists():   # 印刷公式已經畫過，不重畫
        return
    # 印刷：從真人 train 的 LaTeX 挑不重複的
    texs = sorted({t for t, _ in train})
    rnd.shuffle(texs)
    with mp.Pool(max(2, os.cpu_count() - 2), initializer=_init_printed) as pool:
        printed = [r for r in pool.imap(render_printed, texs[:n_printed], chunksize=64) if r is not None]
    print(f"印刷公式 {len(printed)}")
    np.savez(OUT / "printed.npz", labels=np.array([t for t, _ in printed], dtype=object),
             png=np.array([b for _, b in printed], dtype=object))


if __name__ == "__main__":
    main()
