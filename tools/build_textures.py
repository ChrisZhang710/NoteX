"""把 ambientCG 的 CC0 材質（Color 貼圖）處理成 NoteX 用的拼貼材質，寫到 notex/resources/textures/。

用法：
    1. 從 ambientCG 下載 1K-JPG：Wood066、Wood092、Fabric036、Leather030（https://ambientcg.com/get?file=<ID>_1K-JPG.zip）
    2. 解壓縮出 <ID>_1K-JPG_Color.jpg 放到同一個資料夾
    3. .venv\\Scripts\\python tools\\build_textures.py <資料夾>

處理：原圖都可以無縫拼貼，只做「轉向、縮小、調成 skin.py 色票的平均色」，不裁切（裁了就不能無縫拼貼）。
授權：ambientCG 的素材是 CC0（公眾領域），可以重新散布，不需標示出處（仍記在 notex/resources/ASSETS.md）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "notex" / "resources" / "textures"

BLUR = {"wood": 1.2}  # 原圖的細毛孔在螢幕上 1:1 看起來像雜訊，稍微柔化

# 名稱 → (來源 ID, 轉 90 度, 邊長, 目標平均色 RGB, 對比)
SPECS = {
    "wood": ("Wood066", False, 1024, (0x5C, 0x38, 0x1C), 0.80),     # 書櫃背板：深胡桃木，橫紋
    "plank": ("Wood092", True, 1024, (0xA8, 0x72, 0x3E), 1.40),     # 層板：亮一點的木頭，原圖直紋 → 轉成橫紋
    "linen": ("Fabric036", False, 1024, (0x3B, 0x3E, 0x44), 1.30),  # 閱讀器背景、鉛筆盒：深灰亞麻布（有粗細不均的紗）
    "leather": ("Leather030", False, 512, (0x6B, 0x42, 0x26), 1.15),  # 抽屜、面板標題：棕色皮革
}


def build(src: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (asset, rotate, size, target, contrast) in SPECS.items():
        im = Image.open(src / f"{asset}_1K-JPG_Color.jpg").convert("RGB")
        if rotate:
            im = im.transpose(Image.Transpose.ROTATE_90)
        if im.size[0] != size:
            im = im.resize((size, size), Image.Resampling.LANCZOS)
        if name in BLUR:  # 環繞補邊再模糊，拼貼的接縫才不會出現
            pad = 8
            wrapped = Image.new("RGB", (size + 2 * pad, size + 2 * pad))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    wrapped.paste(im, (pad + dx * size, pad + dy * size))
            im = wrapped.filter(ImageFilter.GaussianBlur(BLUR[name])).crop((pad, pad, pad + size, pad + size))
        a = np.asarray(im).astype(float)
        mean = a.reshape(-1, 3).mean(0)
        lum = a.mean(2, keepdims=True)
        rel = (lum / lum.mean() - 1) * contrast + 1               # 保留明暗紋理
        chroma = a / np.maximum(lum, 1) / (mean / mean.mean())    # 保留一點原本的色差
        out = np.array(target, float)[None, None, :] * rel * (0.75 + 0.25 * chroma)
        Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(OUT / f"{name}.jpg", quality=88, optimize=True)
        print(f"{name}.jpg ← {asset} ({(OUT / f'{name}.jpg').stat().st_size // 1024} KB)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    build(Path(sys.argv[1]))
