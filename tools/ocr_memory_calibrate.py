"""ocr_memory.NEAR 的依據：同一個式子不同抖動的特徵相似度 vs 不同式子的相似度（用 ocr_eval 的模擬手寫）。

2026-12-19（pix2text-mfr-1.5）：同式子中位數 0.92、最低 0.74；不同式子中位數 0.70、最高 0.98。
試過 CLS、蒸餾 token、平均、4×4 格、減去平均、縮小的畫素，都分不開，所以 NEAR 只用來認「同一份筆跡」。

    .venv\\Scripts\\python tools\\ocr_memory_calibrate.py [模型資料夾名稱]
"""

from __future__ import annotations

import io
import random
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]


def main() -> None:
    from PIL import Image
    from PySide6.QtWidgets import QApplication

    from notex.mathx.formula_ocr import FormulaOCR, pad_square
    from ocr_eval import SYNTH, render, synth_strokes

    _app = QApplication.instance() or QApplication([])
    ocr = FormulaOCR(ROOT / "models" / (sys.argv[1] if len(sys.argv) > 1 else "pix2text-mfr-1.5"))
    rnd = random.Random(5)
    vecs: dict[str, list[np.ndarray]] = {}
    for answer, names in SYNTH.items():
        for _ in range(6):
            img = pad_square(Image.open(io.BytesIO(render(synth_strokes(names, rnd)))))
            hidden = ocr.encoder.run(None, {"pixel_values": ocr.preprocess(img)})[0][0].mean(axis=0)
            vecs.setdefault(answer, []).append(hidden / np.linalg.norm(hidden))
    same, diff = [], []
    keys = list(vecs)
    for i, a in enumerate(keys):
        for x in range(6):
            for y in range(x + 1, 6):
                same.append(float(vecs[a][x] @ vecs[a][y]))
            for b in keys[i + 1:]:
                diff += [float(vecs[a][x] @ v) for v in vecs[b]]
    same, diff = np.array(same), np.array(diff)
    print(f"同一式子：中位數 {np.median(same):.4f}，最低 {same.min():.4f}")
    print(f"不同式子：中位數 {np.median(diff):.4f}，最高 {diff.max():.4f}")
    for t in (0.97, 0.98, 0.985, 0.99, 0.995):
        print(f"  門檻 {t}：同一式子認得出 {np.mean(same >= t):.0%}，不同式子誤認 {np.mean(diff >= t):.1%}")


if __name__ == "__main__":
    main()
