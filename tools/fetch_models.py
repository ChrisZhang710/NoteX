"""下載 NoteX 內建的離線模型到 models\\（開發與打包前執行一次）。

    .venv\\Scripts\\python tools\\fetch_models.py

目前只有手寫／印刷公式辨識模型 Pix2Text-MFR 1.5（MIT 授權，約 120 MB），
固定在某個 commit 並檢查 SHA-256，換版本時要同時改 REVISION 與 FILES。
自己微調的 models\notex-mfr 不在網路上，要照 training\README.md 自己訓練（有它的話 NoteX 會優先用它）。
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "breezedeus/pix2text-mfr-1.5"
REVISION = "1cef9f0bdcd6a4c63df7de1311fb0894593340cc"
FILES = {
    "config.json": "fe4076f08f6ca75940f6af9268d51928b834979a69bc2145dacee62633a5d53d",
    "tokenizer.json": "4ffbeb2143e6a38324bb6111b7a8109530d38a076a8439aa5777535f0a32758a",
    "decoder_model.onnx": "917deb98e91a0453c5f234f58a0f32f9fb037de8527c7eb4ed394daf9e692f2a",
    "encoder_model.onnx": "080a3f660f08bc9ebcacdd96e34be6b6400f8c7e62d7cd0dd8251badc37f610b",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    dest = ROOT / "models" / "pix2text-mfr-1.5"
    dest.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        path = dest / name
        if path.exists() and sha256(path) == digest:
            print(f"已有 {name}")
            continue
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
        print(f"下載 {name} …")
        tmp = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        if sha256(tmp) != digest:
            tmp.unlink()
            print(f"{name} 的 SHA-256 不符，已刪除", file=sys.stderr)
            return 1
        tmp.replace(path)
    print(f"完成：{dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
