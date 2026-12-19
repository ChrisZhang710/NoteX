"""公式圖片 → LaTeX（離線）：Pix2Text-MFR（TrOCR 架構，ONNX），手寫與印刷都可以。

和誰互動：M6 手寫辨識與「框選印刷公式轉 LaTeX」在背景執行緒呼叫 `FormulaOCR.recognize`。
只用 onnxruntime + numpy + Pillow，不需要 PyTorch／transformers／tokenizers（byte-level BPE 解碼自己做，見 _ByteDecoder）。

模型檔（約 120 MB）：encoder_model.onnx、decoder_model.onnx、tokenizer.json、config.json。用 models\\ 底下
MODEL_NAMES 第一個有的（D36）：notex-mfr（用 MathWriting 微調過手寫，見 training\\；資料是 CC BY-NC-SA，不能商用）
→ pix2text-mfr-1.5（huggingface.co/breezedeus/pix2text-mfr-1.5，MIT）→ pix2text-mfr（1.0，MIT）。

前處理照 TrOCRProcessor／DeiTImageProcessor：RGB → 直接縮成 384×384（bicubic，不保持比例）→ (x/255-0.5)/0.5。
解碼：beam search、不用 KV cache（decoder_model.onnx 沒有 past 輸入）；起始／結束 token 讀 config.json
（1.0 都是 2；1.5 起始 1、結束 2）。

手寫：`candidates(image, handwritten=True)` 把圖補成正方形（另外再試一份加粗的），各做 beam search，
合併後用 `rank` 依「像不像能拿來算的式子」重新排序。實測（滑鼠寫的 5+2=、2+6、5×4=）
第一猜測只對 1／3，但正確答案都在前 3 名，所以介面一定要讓使用者從候選裡挑、也能直接改。

已知限制：一次只辨識一個公式（多行請先切開）；很長的式子會被壓扁而變差；不是執行緒安全，同時只能一個執行緒用。
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import threading
import time
from pathlib import Path

import numpy as np

from ..i18n import tr

SIZE = 384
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
        # 起始／結束 token 各版本不同（1.0 起始是 2、1.5 是 1），從 config.json 讀
        config = json.loads((d / "config.json").read_text(encoding="utf-8"))
        self.start_id = int(config.get("decoder_start_token_id", 2))
        self.eos_id = int(config.get("eos_token_id", 2))
        self.last_vector: np.ndarray | None = None

    @staticmethod
    def preprocess(image) -> np.ndarray:
        """image：PIL.Image。回傳 (1, 3, 384, 384) float32。"""
        from PIL import Image

        img = image.convert("RGB").resize((SIZE, SIZE), Image.Resampling.BICUBIC)
        x = np.asarray(img, dtype=np.float32) / 255.0
        x = (x - 0.5) / 0.5
        return x.transpose(2, 0, 1)[None]

    def _beam(self, pixels: np.ndarray, k: int, cancelled) -> list[tuple[str, float]]:
        """回傳 [(LaTeX, 平均 log 機率)]，好的在前。順便留下這張圖的特徵向量（self.last_vector，給 ocr_memory）。"""
        hidden = self.encoder.run(None, {"pixel_values": pixels})[0]
        v = hidden[0].mean(axis=0)
        self.last_vector = (v / (np.linalg.norm(v) + 1e-9)).astype(np.float32)
        beams: list[tuple[list[int], float, bool]] = [([self.start_id], 0.0, False)]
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
                    cand.append((seq + [int(t)], score + float(lp[t]), int(t) == self.eos_id))
            beams = sorted(cand, key=lambda b: b[1] / len(b[0]), reverse=True)[:k]
        return [(clean_latex(self.tokenizer.decode(seq[1:])), score / len(seq)) for seq, score, _ in beams]

    def candidates(self, image, handwritten: bool = True, k: int = 5, cancelled=lambda: False) -> list[str]:
        """多個候選答案，最可能的在前（已去重）。"""
        variants = [image]
        if handwritten:
            variants = [pad_square(image), pad_square(thicken(image))]
        scored: dict[str, float] = {}
        vector = None
        for v in variants:
            for tex, score in self._beam(self.preprocess(v), k, cancelled):
                if tex and score > scored.get(tex, -1e9):
                    scored[tex] = score
            vector = self.last_vector if vector is None else vector   # 用第一份（沒加粗）的特徵
        self.last_vector = vector
        return rank(scored) if handwritten else sorted(scored, key=scored.get, reverse=True)

    def recognize(self, image, cancelled=lambda: False) -> tuple[str, float]:
        """回傳 (LaTeX, 秒數)。"""
        t0 = time.perf_counter()
        hidden = self.encoder.run(None, {"pixel_values": self.preprocess(image)})[0]
        ids = [self.start_id]
        for _ in range(MAX_TOKENS):
            if cancelled():
                break
            logits = self.decoder.run(None, {"input_ids": np.array([ids], dtype=np.int64),
                                             "encoder_hidden_states": hidden})[0]
            nxt = int(logits[0, -1].argmax())
            if nxt == self.eos_id:
                break
            ids.append(nxt)
        text = self.tokenizer.decode(ids[1:])
        return clean_latex(text), time.perf_counter() - t0


_engine: FormulaOCR | None = None
_engine_lock = threading.Lock()


MODEL_NAMES = ("notex-mfr", "pix2text-mfr-1.5", "pix2text-mfr")


def model_path() -> Path:
    """models\\ 底下 MODEL_NAMES 第一個齊全的；都沒有就回傳第一個（available() 會是 False）。"""
    from ..paths import models_dir

    for name in MODEL_NAMES:
        d = models_dir() / name
        if (d / "encoder_model.onnx").exists() and (d / "decoder_model.onnx").exists():
            return d
    return models_dir() / MODEL_NAMES[0]


def available() -> bool:
    d = model_path()
    return (d / "encoder_model.onnx").exists() and (d / "decoder_model.onnx").exists()


def recognize_png(png: bytes, handwritten: bool = True, cancelled=lambda: False, memory=None) -> list[str]:
    """背景執行緒用：PNG → 候選 LaTeX。第一次呼叫時載入模型（約 0.3 秒）；同一時間只跑一個。

    memory（ocr_memory.OcrMemory）：用使用者以前的修正重排手寫的候選。這張圖的特徵向量留給 vector_of(png)。
    """
    from PIL import Image

    global _engine, _last
    if not available():
        raise RuntimeError(tr("找不到公式辨識模型：{path}（開發時請執行 tools\\fetch_models.py）", path=model_path()))
    with _engine_lock:
        if _engine is None:
            _engine = FormulaOCR(model_path())
        cands = _engine.candidates(Image.open(io.BytesIO(png)), handwritten=handwritten, cancelled=cancelled)
        vector = _engine.last_vector
        _last = (hashlib.sha1(png).hexdigest(), vector, cands[0] if cands else "")
    if memory is not None and handwritten:
        cands = memory.rerank(cands, vector)
    return cands


_last: tuple[str, np.ndarray | None, str] | None = None


def vector_of(png: bytes) -> tuple[np.ndarray | None, str]:
    """最近一次辨識的是這張圖的話，回傳 (特徵向量, 模型原本的第一名)；不是就 (None, "")。"""
    last = _last
    if last is not None and last[0] == hashlib.sha1(png).hexdigest():
        return last[1], last[2]
    return None, ""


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


# 常見認錯的改寫（D36）：(樣式, 換成, 原本扣幾分, 新的比原本少幾分)
REWRITES = [
    (re.compile(r"\\(?:bar|overline)\{(\d+)\}"), r"\1", 1.0, 0.0),          # 5 的那一橫被當成上橫線：\bar{5} → 5
    (re.compile(r"(^|[({=,])\\times(?![a-zA-Z])"), r"\1x", 1.0, 0.0),      # 開頭或括號、等號後面的 × 其實是 x
    (re.compile(r"(?<![a-zA-Z\\])([A-Z])C([A-Z])(?![a-zA-Z])"), r"\1\\subset \2", 0.0, 0.6),  # ⊂ 被當成 C
]


def expand(scored: dict[str, float]) -> dict[str, float]:
    """加上常見認錯改正後的候選（REWRITES），被改的那個扣分。原本就有的候選分數取高的。"""
    out = dict(scored)
    for tex, score in scored.items():
        for pattern, repl, penalty, lower in REWRITES:
            fixed = pattern.sub(repl, tex)
            if fixed != tex:
                out[fixed] = max(out.get(fixed, -1e9), score - lower)
                out[tex] = min(out[tex], score - penalty)
    return out


def rank(scored: dict[str, float]) -> list[str]:
    """依 beam 分數＋「能不能拿來算」重新排序：少見的指令、多餘的上下標會扣分；常見認錯先改一份（expand）。"""
    scored = expand(scored)

    def adjusted(tex: str) -> float:
        penalty = 0.0
        for cmd in re.findall(r"\\([a-zA-Z]+)", tex):
            if cmd not in COMMON_COMMANDS:
                penalty += 1.0
        if re.search(r"_\{[+\-=]", tex):  # z_{+b} 這種把運算子當下標
            penalty += 1.0
        if re.search(r"\\\d", tex):         # \5：反斜線接數字不是 LaTeX
            penalty += 2.0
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
