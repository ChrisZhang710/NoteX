"""訓練好的模型 → ONNX，格式和官方 Pix2Text-MFR 一樣（formula_ocr.py 直接讀）。

    .venv-train\\Scripts\\python training\\export_onnx.py [來源資料夾] [輸出模型名稱]
    預設：devdata\\train\\run\\best → models\\notex-mfr\\

encoder_model.onnx：pixel_values (B,3,384,384) → last_hidden_state
decoder_model.onnx：input_ids (B,T)、encoder_hidden_states (B,S,384) → logits (B,T,V)（沒有 KV cache，和原本一樣）
匯出後用隨機輸入比對 PyTorch 與 ONNX。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import numpy as np
import torch
from transformers import VisionEncoderDecoderModel

ROOT = Path(__file__).resolve().parents[1]


class _Encoder(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.encoder = model.encoder

    def forward(self, pixel_values):
        return self.encoder(pixel_values=pixel_values).last_hidden_state


class _Decoder(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.decoder = model.decoder

    def forward(self, input_ids, encoder_hidden_states):
        return self.decoder(input_ids=input_ids, encoder_hidden_states=encoder_hidden_states, use_cache=False).logits


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "devdata" / "train" / "run" / "best"
    dest = ROOT / "models" / (sys.argv[2] if len(sys.argv) > 2 else "notex-mfr")
    model = VisionEncoderDecoderModel.from_pretrained(src).eval().float()
    dest.mkdir(parents=True, exist_ok=True)
    # 範例輸入的 batch、長度都不要用 1：用 1 追蹤時形狀會被寫死，之後 beam search 一次送多個就算錯
    pixels = torch.randn(2, 3, 384, 384)
    ids = torch.tensor([[model.config.decoder_start_token_id, 40, 41, 52], [1, 9, 8, 7]])
    with torch.no_grad():
        hidden = _Encoder(model)(pixels)
    torch.onnx.export(_Encoder(model), (pixels,), str(dest / "encoder_model.onnx"), input_names=["pixel_values"],
                      output_names=["last_hidden_state"], dynamic_axes={"pixel_values": {0: "batch"},
                                                                        "last_hidden_state": {0: "batch"}},
                      opset_version=17, dynamo=False)
    torch.onnx.export(_Decoder(model), (ids, hidden), str(dest / "decoder_model.onnx"),
                      input_names=["input_ids", "encoder_hidden_states"], output_names=["logits"],
                      dynamic_axes={"input_ids": {0: "batch", 1: "seq"}, "encoder_hidden_states": {0: "batch"},
                                    "logits": {0: "batch", 1: "seq"}}, opset_version=17, dynamo=False)
    model.eval()      # torch.onnx.export 之後模型會留在訓練模式（dropout 開著），比對前要切回來
    import onnxruntime as ort

    enc = ort.InferenceSession(str(dest / "encoder_model.onnx"), providers=["CPUExecutionProvider"])
    dec = ort.InferenceSession(str(dest / "decoder_model.onnx"), providers=["CPUExecutionProvider"])
    one = pixels[:1].numpy()
    h2 = enc.run(None, {"pixel_values": one})[0]
    d1 = float(np.abs(h2 - hidden[:1].numpy()).max())
    d2 = 0.0
    rng = np.random.default_rng(0)
    for b, t in ((1, 1), (1, 6), (3, 2), (5, 9)):          # beam search 會送的各種形狀
        ids_t = rng.integers(5, 1000, (b, t)).astype(np.int64)
        ids_t[:, 0] = model.config.decoder_start_token_id
        h = np.repeat(h2, b, axis=0)
        l2 = dec.run(None, {"input_ids": ids_t, "encoder_hidden_states": h})[0]
        with torch.no_grad():
            l1 = _Decoder(model)(torch.from_numpy(ids_t), torch.from_numpy(h)).numpy()
        d2 = max(d2, float(np.abs(l2 - l1).max()))
    print(f"ONNX 和 PyTorch 的差：encoder {d1:.2e}，decoder {d2:.2e}（batch 1–5、長度 1–9）")
    if d1 > 1e-3 or d2 > 1e-2:
        raise SystemExit("匯出結果不一致")
    base = ROOT / "devdata" / "train" / "base"
    for f in ("tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "preprocessor_config.json",
              "generation_config.json"):
        shutil.copy(base / f, dest / f)
    model.config.to_json_file(dest / "config.json")
    for f in dest.glob("*.onnx.data"):
        raise SystemExit(f"不該有外部權重檔：{f}")
    print(f"存到 {dest}：" + "、".join(f"{p.name} {p.stat().st_size / 1e6:.1f} MB" for p in sorted(dest.glob("*.onnx"))))


if __name__ == "__main__":
    main()
