"""官方 Pix2Text-MFR 只發布 ONNX：把權重填回 HuggingFace 的 VisionEncoderDecoderModel，才能用 PyTorch 微調。

    .venv-train\\Scripts\\python training\\onnx_to_torch.py [來源模型資料夾名稱]   # 預設 pix2text-mfr-1.5

有名字的權重（embeddings.cls_token、decoder.model.decoder.embed_tokens.weight…）直接對應；
匯出時被改名成 onnx::MatMul_N 的線性層權重，用「用它的 MatMul 節點名稱」推回參數名稱，並轉置（ONNX 存的是 W^T）。
最後用同一份隨機輸入比對 PyTorch 與 ONNX 的輸出，差太多就失敗。輸出到 devdata\\train\\base\\。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import onnx
import torch
from onnx import numpy_helper
from transformers import VisionEncoderDecoderConfig, VisionEncoderDecoderModel

ROOT = Path(__file__).resolve().parents[1]


def onnx_weights(path: Path, prefix: str) -> dict[str, np.ndarray]:
    """ONNX 檔 → {PyTorch 參數名稱: 陣列}。prefix：encoder／decoder 在 VisionEncoderDecoderModel 裡的前綴。"""
    model = onnx.load(str(path))
    users: dict[str, str] = {}
    for node in model.graph.node:
        for name in node.input:
            if name.startswith("onnx::") and node.op_type == "MatMul":
                users[name] = node.name
    out = {}
    for init in model.graph.initializer:
        arr = numpy_helper.to_array(init)
        if not init.name.startswith("onnx::"):
            out[prefix + init.name if prefix == "encoder." else init.name] = arr
            continue
        node = users.get(init.name)
        if node is None:
            continue                      # 常數（形狀之類），不是權重
        # /encoder/layer.0/attention/attention/key/MatMul → encoder.layer.0.attention.attention.key.weight
        # /decoder/decoder/layers.0/self_attn/q_proj/MatMul → decoder.model.decoder.layers.0.self_attn.q_proj.weight
        parts = node.strip("/").split("/")[:-1]
        if prefix == "decoder.":
            if parts[:2] == ["decoder", "decoder"]:
                parts = ["decoder", "model", "decoder"] + parts[2:]
            name = ".".join(parts) + ".weight"
        else:
            name = "encoder." + ".".join(parts) + ".weight"
        out[name] = arr.T
    return out


def main() -> None:
    src = ROOT / "models" / (sys.argv[1] if len(sys.argv) > 1 else "pix2text-mfr-1.5")
    dest = ROOT / "devdata" / "train" / "base"
    config = VisionEncoderDecoderConfig.from_pretrained(src)
    model = VisionEncoderDecoderModel(config).eval()
    state = model.state_dict()
    weights = {**onnx_weights(src / "encoder_model.onnx", "encoder."), **onnx_weights(src / "decoder_model.onnx", "decoder.")}
    missing = [k for k in state if k not in weights and "pooler" not in k]
    unknown = [k for k in weights if k not in state]
    if unknown:
        raise SystemExit(f"ONNX 有對不上的權重：{unknown[:10]}")
    if missing:
        raise SystemExit(f"PyTorch 模型有沒填到的參數：{missing[:10]}")
    new = {k: torch.from_numpy(np.ascontiguousarray(v)).reshape(state[k].shape) for k, v in weights.items()}
    model.load_state_dict(new, strict=False)
    print(f"填了 {len(new)} 個參數（沒用到的只有 pooler）")

    # 比對：同一張隨機圖、同一串 token
    import onnxruntime as ort

    rng = np.random.default_rng(0)
    pixels = rng.uniform(-1, 1, (1, 3, 384, 384)).astype(np.float32)
    ids = np.array([[config.decoder_start_token_id, 40, 41, 52, 60]], np.int64)
    enc = ort.InferenceSession(str(src / "encoder_model.onnx"), providers=["CPUExecutionProvider"])
    dec = ort.InferenceSession(str(src / "decoder_model.onnx"), providers=["CPUExecutionProvider"])
    hidden_ref = enc.run(None, {"pixel_values": pixels})[0]
    logits_ref = dec.run(None, {"input_ids": ids, "encoder_hidden_states": hidden_ref})[0]
    with torch.no_grad():
        hidden = model.encoder(pixel_values=torch.from_numpy(pixels)).last_hidden_state
        logits = model.decoder(input_ids=torch.from_numpy(ids), encoder_hidden_states=hidden).logits
    d1 = float(np.abs(hidden.numpy() - hidden_ref).max())
    d2 = float(np.abs(logits.numpy() - logits_ref).max())
    print(f"和 ONNX 的差：encoder {d1:.2e}，decoder logits {d2:.2e}")
    if d1 > 1e-3 or d2 > 1e-2:
        raise SystemExit("差太多，對應錯了")
    dest.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(dest)
    for f in ("tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "preprocessor_config.json",
              "generation_config.json"):
        (dest / f).write_bytes((src / f).read_bytes())
    print(f"存到 {dest}")


if __name__ == "__main__":
    main()
