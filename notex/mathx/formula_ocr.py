"""公式圖片 → LaTeX（離線）：Pix2Text-MFR（TrOCR 架構，ONNX），手寫與印刷都可以。

和誰互動：M6 手寫辨識與「框選印刷公式轉 LaTeX」在背景執行緒呼叫 `FormulaOCR.recognize`。
只用 onnxruntime + numpy + Pillow，不需要 PyTorch／transformers／tokenizers（byte-level BPE 解碼自己做，見 _ByteDecoder）。

模型檔（約 118 MB）：encoder_model.onnx、decoder_model.onnx、tokenizer.json、config.json，
來源 huggingface.co/breezedeus/pix2text-mfr（MIT 授權）。

前處理照 TrOCRProcessor／DeiTImageProcessor：RGB → 直接縮成 384×384（bicubic，不保持比例）→ (x/255-0.5)/0.5。
解碼：貪婪解碼、不用 KV cache（decoder_model.onnx 沒有 past 輸入）；起始與結束 token 都是 2。

手寫：`candidates(image, handwritten=True)` 把圖補成正方形（另外再試一份加粗的），各做 beam search，
合併後用 `rank` 依「像不像能拿來算的式子」重新排序。實測（滑鼠寫的 5+2=、2+6、5×4=）
第一猜測只對 1／3，但正確答案都在前 3 名，所以介面一定要讓使用者從候選裡挑、也能直接改。

已知限制：一次只辨識一個公式（多行請先切開）；很長的式子會被壓扁而變差；不是執行緒安全，同時只能一個執行緒用。
"""

from __future__ import annotations

import io
import json
import re
import threading
import time
from pathlib import Path

import numpy as np

SIZE = 384
START_ID = 2
EOS_ID = 2
MAX_TOKENS = 256


class FormulaOCR:
    def __init__(self, model_dir: str | Path, threads: int = 0):
        import onnxruntime as ort

        d = Path(model_dir)
        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        prov = ["CPUExecutionProvider"]
        self.encoder = ort.InferenceSession(str(d / "encoder_model.onnx"), opts, providers=prov)
        self.decoder = ort.InferenceSession(str(d / "decoder_model.onnx"), opts, providers=prov)
        self.tokenizer = _ByteDecoder(d / "tokenizer.json")

    @staticmethod
    def preprocess(image) -> np.ndarray:
        """image：PIL.Image。回傳 (1, 3, 384, 384) float32。"""
        from PIL import Image

        img = image.convert("RGB").resize((SIZE, SIZE), Image.Resampling.BICUBIC)
        x = np.asarray(img, dtype=np.float32) / 255.0
        x = (x - 0.5) / 0.5
        return x.transpose(2, 0, 1)[None]

    def _beam(self, pixels: np.ndarray, k: int, cancelled) -> list[tuple[str, float]]:
        """回傳 [(LaTeX, 平均 log 機率)]，好的在前。"""
        hidden = self.encoder.run(None, {"pixel_values": pixels})[0]
        beams: list[tuple[list[int], float, bool]] = [([START_ID], 0.0, False)]
        for _ in range(MAX_TOKENS):
            if cancelled() or all(done for *_, done in beams):
                break
            live = [b for b in beams if not b[2]]
            ids = np.array([b[0] for b in live], dtype=np.int64)  # 同長度，可以一次算
            logits = self.decoder.run(None, {"input_ids": ids,
                                             "encoder_hidden_states": np.repeat(hidden, len(live), axis=0)})[0][:, -1]
            logits = logits - logits.max(axis=1, keepdims=True)
            logp = logits - np.log(np.exp(logits).sum(axis=1, keepdims=True))
            cand = [b for b in beams if b[2]]
            for (seq, score, _), lp in zip(live, logp, strict=True):
                for t in np.argsort(lp)[-k:]:
                    cand.append((seq + [int(t)], score + float(lp[t]), int(t) == EOS_ID))
            beams = sorted(cand, key=lambda b: b[1] / len(b[0]), reverse=True)[:k]
        return [(clean_latex(self.tokenizer.decode(seq[1:])), score / len(seq)) for seq, score, _ in beams]

    def candidates(self, image, handwritten: bool = True, k: int = 5, cancelled=lambda: False) -> list[str]:
        """多個候選答案，最可能的在前（已去重）。"""
        variants = [image]
        if handwritten:
            variants = [pad_square(image), pad_square(thicken(image))]
        scored: dict[str, float] = {}
        for v in variants:
            for tex, score in self._beam(self.preprocess(v), k, cancelled):
                if tex and score > scored.get(tex, -1e9):
                    scored[tex] = score
        return rank(scored) if handwritten else sorted(scored, key=scored.get, reverse=True)

    def recognize(self, image, cancelled=lambda: False) -> tuple[str, float]:
        """回傳 (LaTeX, 秒數)。"""
        t0 = time.perf_counter()
        hidden = self.encoder.run(None, {"pixel_values": self.preprocess(image)})[0]
        ids = [START_ID]
        for _ in range(MAX_TOKENS):
            if cancelled():
                break
            logits = self.decoder.run(None, {"input_ids": np.array([ids], dtype=np.int64),
                                             "encoder_hidden_states": hidden})[0]
            nxt = int(logits[0, -1].argmax())
            if nxt == EOS_ID:
                break
            ids.append(nxt)
        text = self.tokenizer.decode(ids[1:])
        return clean_latex(text), time.perf_counter() - t0


_engine: FormulaOCR | None = None
_engine_lock = threading.Lock()


def model_path() -> Path:
    from ..paths import models_dir

    return models_dir() / "pix2text-mfr"


def available() -> bool:
    d = model_path()
    return (d / "encoder_model.onnx").exists() and (d / "decoder_model.onnx").exists()


def recognize_png(png: bytes, handwritten: bool = True, cancelled=lambda: False) -> list[str]:
    """背景執行緒用：PNG → 候選 LaTeX。第一次呼叫時載入模型（約 0.3 秒）；同一時間只跑一個。"""
    from PIL import Image

    global _engine
    if not available():
        raise RuntimeError(f"找不到公式辨識模型：{model_path()}（開發時請執行 tools\\fetch_models.py）")
    with _engine_lock:
        if _engine is None:
            _engine = FormulaOCR(model_path())
        return _engine.candidates(Image.open(io.BytesIO(png)), handwritten=handwritten, cancelled=cancelled)


def pad_square(image):
    """補白邊成正方形：模型的輸入是 384×384，直接拉伸會把手寫字壓扁。"""
    from PIL import Image

    w, h = image.size
    side = max(w, h)
    out = Image.new("RGB", (side, side), "white")
    out.paste(image.convert("RGB"), ((side - w) // 2, (side - h) // 2))
    return out


def thicken(image):
    """把筆畫加粗（滑鼠寫的線很細，加粗後有時較好認）。"""
    from PIL import ImageFilter

    return image.convert("L").filter(ImageFilter.MinFilter(5)).convert("RGB")


# 計算常用的 LaTeX 指令：候選裡出現其他指令（\zeta、\varsigma、\star…）多半是把潦草的數字認錯了
COMMON_COMMANDS = {
    "frac", "dfrac", "sqrt", "times", "div", "cdot", "pm", "mp", "int", "iint", "oint", "sum", "prod", "lim", "to",
    "infty", "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "ln",
    "log", "exp", "pi", "theta", "alpha", "beta", "gamma", "lambda", "omega", "mu", "sigma", "phi", "partial",
    "left", "right", "le", "ge", "leq", "geq", "neq", "approx", "prime", "mathrm", "operatorname", "begin", "end",
    "matrix", "bmatrix", "pmatrix", "cases", "vec", "dot", "ddot", "bar", "hat", "Delta", "nabla", "circ",
    # 命題（真假判定）
    "forall", "exists", "in", "notin", "land", "lor", "wedge", "vee", "neg", "lnot", "Rightarrow", "implies",
    "iff", "Leftrightarrow", "mathbb", "subseteq", "subset", "emptyset", "varnothing", "mid",
}


def rank(scored: dict[str, float]) -> list[str]:
    """依 beam 分數＋「能不能拿來算」重新排序：少見的指令、多餘的上下標會扣分。"""
    def adjusted(tex: str) -> float:
        penalty = 0.0
        for cmd in re.findall(r"\\([a-zA-Z]+)", tex):
            if cmd not in COMMON_COMMANDS:
                penalty += 1.0
        if re.search(r"_\{[+\-=]", tex):  # z_{+b} 這種把運算子當下標
            penalty += 1.0
        return scored[tex] - penalty

    return sorted(scored, key=adjusted, reverse=True)


def _bytes_to_unicode() -> dict[int, str]:
    """GPT-2 byte-level BPE 的位元組 ↔ 可見字元對照（和 HuggingFace tokenizers 相同）。"""
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, map(chr, cs), strict=True))


class _ByteDecoder:
    """只做解碼：token id → 字串。特殊 token（<s> </s> <pad> …）略過。"""

    def __init__(self, path: Path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        vocab: dict[str, int] = data["model"]["vocab"]
        self.tokens = {i: t for t, i in vocab.items()}
        self.special = {a["id"] for a in data.get("added_tokens", []) if a.get("special")}
        self.byte_of = {c: b for b, c in _bytes_to_unicode().items()}

    def decode(self, ids: list[int]) -> str:
        chars = "".join(self.tokens.get(i, "") for i in ids if i not in self.special)
        raw = bytes(self.byte_of[c] for c in chars if c in self.byte_of)
        return raw.decode("utf-8", errors="replace")


def clean_latex(text: str) -> str:
    """去掉 tokenizer 留下的多餘空白與 \\, ~ 這類排版空白（`\\frac { a } { b }` → `\\frac{a}{b}`）；`\\times 4` 這種指令後面的空白會保留。"""
    s = re.sub(r"\\mathrm\{~*\}|\\[,!;:]|~", " ", text)  # 排版用的空白指令對計算沒有意義，候選也才不會只差空白
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s*([{}^_(),=+\-*/\[\]|])\s*", r"\1", s)
    return s
