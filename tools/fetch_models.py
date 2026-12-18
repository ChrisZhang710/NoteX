"""下載 NoteX 內建的離線模型到 models\\（開發與打包前執行一次）。

    .venv\\Scripts\\python tools\\fetch_models.py

目前只有手寫／印刷公式辨識模型 Pix2Text-MFR（MIT 授權，約 113 MB），
固定在某個 commit 並檢查 SHA-256，換版本時要同時改 REVISION 與 FILES。
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "breezedeus/pix2text-mfr"
REVISION = "bea257edb2653f2ae413b084f2ac0e8299d08df0"
FILES = {
    "config.json": "9f3812441d397c871b9b2a74e8d956b939aec5f4f45745bba9214e968d56449d",
    "tokenizer.json": "3e2ab757277d22639bec28c9d7972e352d3d1dba223051fa674002dc5ab64df3",
    "decoder_model.onnx": "fd0f92d7a012f3dae41e1ac79421aea0ea888b5a66cb3f9a004e424f82f3daed",
    "encoder_model.onnx": "bd8d5c322792e9ec45793af5569e9748f82a3d728a9e00213dbfc56c1486f37d",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    dest = ROOT / "models" / "pix2text-mfr"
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
