"""權重平均（model soup）：同一條訓練路線上的幾個版本，參數直接平均成一個（D36）。

    .venv-train\\Scripts\\python training\\soup.py <輸出資料夾> <模型資料夾> <模型資料夾> [...]

2026-12-19：run3\\last 與 run4\\last 平均（soup34）比兩個各自都好，現在的 notex-mfr 就是它。
只適合從同一個起點微調出來的版本；不相干的模型平均會壞掉。
"""

from __future__ import annotations

import sys


def main() -> None:
    from transformers import VisionEncoderDecoderModel

    out, *srcs = sys.argv[1:]
    models = [VisionEncoderDecoderModel.from_pretrained(s) for s in srcs]
    states = [m.state_dict() for m in models]
    avg = {k: sum(s[k] for s in states) / len(states) if v.is_floating_point() else v for k, v in states[0].items()}
    models[0].load_state_dict(avg)
    models[0].save_pretrained(out)
    print(f"平均 {len(srcs)} 個 → {out}")


if __name__ == "__main__":
    main()
