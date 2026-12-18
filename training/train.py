"""微調公式辨識模型（D36）。先跑 onnx_to_torch.py、prepare.py。

    .venv-train\\Scripts\\python training\\train.py [--steps 30000] [--batch 32] [--lr 5e-5] [--resume]
        [--init <模型資料夾>] [--run <輸出資料夾名稱>] [--short 0.25] [--warmup 800] [--smooth 0.1]

第二階段（2026-12-19 實際用的）：--init devdata\\train\\run\\best --run run2 --short 0.25 --steps 5000 --lr 2e-5 --warmup 300，匯出 run2\\last
（--short：compose.py 拼的短式子佔多少，第一次微調後 {3} 變差才加的）。

每一批：約 75% 手寫（MathWriting，容易認錯的符號加重抽樣）、15% 印刷公式、10% 使用者自己的字（沒有的話用手寫補）。
手寫圖在 DataLoader 行程裡即時用 NoteX 的 ink.strokes_image 畫（每次都隨機筆寬、抖動、傾斜、點變稀），
所以同一題每次看到的樣子都不一樣。圖的前處理和 formula_ocr 一樣：補正方形 → 384×384 bicubic → (x/255-0.5)/0.5。

目標文字照原模型的習慣：token 之間用空白隔開（`\\frac { 1 } { 2 }`），結尾加 </s>。
每 --eval-every 步用 valid 的 600 題做貪婪解碼，「整條完全一樣」（tools/ocr_eval.normalize 之後）的比例最高的存成 best。
輸出 devdata\\train\\run\\（best\\、last\\、log.txt）。
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, IterableDataset

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
DATA = ROOT / "devdata" / "train"
RUN = DATA / "run"          # main() 依 --run 改
SIZE = 384
MAX_TOKENS = 256


def arg(name: str, default):
    a = sys.argv[1:]
    return type(default)(a[a.index(name) + 1]) if name in a else default


# ---- 資料 -------------------------------------------------------------------------
class InkSet:
    """prepare.py 存的資料夾（mmap 讀，要用時才開，給 DataLoader 行程用）。"""

    def __init__(self, folder: Path):
        self.folder = folder
        self.labels = json.loads((folder / "labels.json").read_text(encoding="utf-8"))
        self._arrays = None

    def arrays(self):
        if self._arrays is None:
            f = self.folder
            self._arrays = (np.load(f / "points.npy", mmap_mode="r"), np.load(f / "stroke_end.npy", mmap_mode="r"),
                            np.load(f / "sample_end.npy", mmap_mode="r"), np.load(f / "weights.npy"))
        return self._arrays

    def __len__(self) -> int:
        return len(self.labels)

    def strokes(self, i: int) -> list[np.ndarray]:
        points, stroke_end, sample_end, _ = self.arrays()
        s0 = int(sample_end[i - 1]) if i else 0
        s1 = int(sample_end[i])
        out = []
        for s in range(s0, s1):
            p0 = int(stroke_end[s - 1]) if s else 0
            out.append(np.array(points[p0:int(stroke_end[s])], np.float32))
        return out


def augment(strokes: list[np.ndarray], rnd: random.Random) -> list[np.ndarray]:
    """隨機變形：整體旋轉、傾斜、縮放、慢慢飄的抖動（像手不穩）、點變稀（像滑鼠）。"""
    a = math.radians(rnd.uniform(-4, 4))
    shear = rnd.uniform(-0.2, 0.2)
    sx, sy = rnd.uniform(0.85, 1.15), rnd.uniform(0.85, 1.15)
    m = np.array([[math.cos(a) * sx, -math.sin(a) * sy + shear * sy], [math.sin(a) * sx, math.cos(a) * sy]], np.float32)
    size = rnd.uniform(0.7, 1.35)                      # 字高 15–30 point
    wobble = rnd.uniform(0, 0.6)
    keep = rnd.choice([1, 1, 1, 2, 3])                 # 點變稀
    out = []
    for s in strokes:
        s = s @ m.T * size
        if len(s) > 4 and keep > 1:
            s = np.concatenate([s[::keep], s[-1:]])
        if wobble:
            n = len(s)
            drift = np.cumsum(np.random.default_rng(rnd.randrange(1 << 30)).normal(0, wobble * 0.25, (n, 2)), axis=0)
            drift -= np.linspace(0, 1, n)[:, None] * drift[-1:]   # 頭尾不動，中間飄
            s = s + drift.astype(np.float32)
        out.append(s)
    return out


def render_ink(strokes: list[np.ndarray], width: float) -> np.ndarray:
    """NoteX 的 strokes_image（白底黑字）→ 灰階 uint8。"""
    from notex.core.annotations import Stroke
    from notex.ui import ink

    img = ink.strokes_image([Stroke.new("", "pen", "#000000", width, [tuple(p) for p in s.tolist()]) for s in strokes])
    from PySide6.QtGui import QImage

    g = img.convertToFormat(QImage.Format.Format_Grayscale8)
    return np.frombuffer(g.constBits(), np.uint8).reshape(g.height(), g.bytesPerLine())[:, : g.width()].copy()


def to_pixels(gray: np.ndarray, square: bool, thicken: bool = False) -> np.ndarray:
    from PIL import Image, ImageFilter

    img = Image.fromarray(gray)
    if thicken:
        img = img.filter(ImageFilter.MinFilter(5))
    if square:
        w, h = img.size
        side = max(w, h)
        sq = Image.new("L", (side, side), 255)
        sq.paste(img, ((side - w) // 2, (side - h) // 2))
        img = sq
    img = img.resize((SIZE, SIZE), Image.Resampling.BICUBIC)
    x = (np.asarray(img, np.float32) / 255.0 - 0.5) / 0.5
    return np.repeat(x[None], 3, axis=0)


def target_text(tex: str) -> str:
    """token 之間空一格（原模型的習慣）；\\begin{matrix} 的環境名稱不能拆成 m a t r i x（拆了 LaTeX 就壞了）。"""
    sys.path.insert(0, str(ROOT))
    from notex.mathx.ocr_memory import tokens

    toks, out, i = tokens(tex), [], 0
    while i < len(toks):
        if toks[i] in ("\\begin", "\\end") and i + 1 < len(toks) and toks[i + 1] == "{":
            j = toks.index("}", i + 2) if "}" in toks[i + 2:] else len(toks)
            out += [toks[i], "{" + "".join(toks[i + 2:j]) + "}"]
            i = j + 1
        else:
            out.append(toks[i])
            i += 1
    return " ".join(out)


class Mixed(IterableDataset):
    def __init__(self, tokenizer_path: Path, seed: int, short: float = 0.0):
        self.tokenizer_path, self.seed = tokenizer_path, seed
        self.ink = InkSet(DATA / "ink_train")
        # compose.py 拼的短式子（{3}、A⊂B…）：佔 short 比例
        self.short_p = short if (DATA / "ink_short").exists() else 0.0
        self.short = InkSet(DATA / "ink_short") if self.short_p else None
        self.user = InkSet(DATA / "ink_user") if (DATA / "ink_user").exists() else None
        printed = np.load(DATA / "printed.npz", allow_pickle=True) if (DATA / "printed.npz").exists() else None
        self.printed = (list(printed["labels"]), list(printed["png"])) if printed is not None else None

    def __iter__(self):
        sys.path.insert(0, str(ROOT))
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from tokenizers import Tokenizer

        info = torch.utils.data.get_worker_info()
        rnd = random.Random(self.seed * 1000 + (info.id if info else 0))
        tok = Tokenizer.from_file(str(self.tokenizer_path))
        weights = self.ink.arrays()[3].astype(np.float64)
        cum = np.cumsum(weights / weights.sum())
        while True:
            r = rnd.random()
            try:
                if r < 0.15 and self.printed:
                    i = rnd.randrange(len(self.printed[0]))
                    from io import BytesIO

                    from PIL import Image

                    gray = np.asarray(Image.open(BytesIO(self.printed[1][i])).convert("L"))
                    pixels, tex = to_pixels(gray, square=rnd.random() < 0.3), self.printed[0][i]
                else:
                    src = self.user if (r > 0.9 and self.user is not None) else self.ink
                    if r < 0.15 + self.short_p:
                        src = self.short
                    i = (int(np.searchsorted(cum, rnd.random())) if src is self.ink else rnd.randrange(len(src)))
                    i = min(i, len(src) - 1)
                    strokes = augment(src.strokes(i), rnd)
                    gray = render_ink(strokes, rnd.uniform(0.7, 2.2))
                    pixels, tex = to_pixels(gray, square=True, thicken=rnd.random() < 0.15), src.labels[i]
            except Exception:  # 少數畫不出來的題目略過
                continue
            ids = tok.encode(target_text(tex), add_special_tokens=False).ids[: MAX_TOKENS - 1] + [2]
            yield torch.from_numpy(pixels), torch.tensor(ids, dtype=torch.long)


def collate(batch):
    pixels = torch.stack([b[0] for b in batch])
    n = max(len(b[1]) for b in batch)
    labels = torch.full((len(batch), n), -100, dtype=torch.long)
    for i, (_, ids) in enumerate(batch):
        labels[i, : len(ids)] = ids
    return pixels, labels


# ---- 驗證 -------------------------------------------------------------------------
def valid_items(n: int, seed: int = 1):
    vs = InkSet(DATA / "ink_valid")
    idx = list(range(len(vs)))
    random.Random(seed).shuffle(idx)
    out = []
    for i in idx[:n]:
        gray = render_ink(vs.strokes(i), 1.2)
        out.append((to_pixels(gray, square=True), vs.labels[i]))
    return out


@torch.no_grad()
def greedy(model, pixels: torch.Tensor, start: int, eos: int, max_len: int = 160) -> list[list[int]]:
    enc = model.encoder(pixel_values=pixels).last_hidden_state
    ids = torch.full((pixels.shape[0], 1), start, dtype=torch.long, device=pixels.device)
    done = torch.zeros(pixels.shape[0], dtype=torch.bool, device=pixels.device)
    for _ in range(max_len):
        logits = model.decoder(input_ids=ids, encoder_hidden_states=enc).logits[:, -1]
        nxt = logits.argmax(-1)
        nxt[done] = eos
        ids = torch.cat([ids, nxt[:, None]], 1)
        done |= nxt == eos
        if done.all():
            break
    return [[t for t in row[1:] if t != eos] for row in ids.tolist()]


def evaluate(model, items, tok, start, eos, device) -> float:
    sys.path.insert(0, str(ROOT / "tools"))
    from ocr_eval import normalize

    model.eval()
    ok = 0
    for b in range(0, len(items), 48):
        chunk = items[b:b + 48]
        pix = torch.from_numpy(np.stack([p for p, _ in chunk])).to(device)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            outs = greedy(model, pix, start, eos)
        for ids, (_, tex) in zip(outs, chunk, strict=True):
            ok += normalize(tok.decode(ids, skip_special_tokens=True)) == normalize(tex)
    model.train()
    return ok / len(items)


# ---- 訓練 -------------------------------------------------------------------------
SMOOTH = 0.0   # main() 依 --smooth 改（label smoothing）


def seq_loss(model, pixels: torch.Tensor, labels: torch.Tensor, start: int) -> torch.Tensor:
    """自己算 loss：解碼器輸入是 [start] + 答案去掉最後一個，和答案逐位比對。

    不用 model(labels=...)：transformers 4.57 的 VisionEncoderDecoderModel 會用 ForCausalLMLoss 再錯開一格，
    等於叫模型猜「下下個」token（第一次試跑 loss 從 11 開始、準確度掉到 0.5% 就是這個）。
    """
    inputs = torch.cat([torch.full_like(labels[:, :1], start), labels[:, :-1]], 1).clamp(min=0)
    logits = model(pixel_values=pixels, decoder_input_ids=inputs).logits
    return torch.nn.functional.cross_entropy(logits.float().reshape(-1, logits.shape[-1]), labels.reshape(-1),
                                             ignore_index=-100, label_smoothing=SMOOTH)


def main() -> None:
    from tokenizers import Tokenizer
    from transformers import VisionEncoderDecoderModel

    global RUN, SMOOTH
    SMOOTH = arg("--smooth", 0.0)
    steps, batch, lr = arg("--steps", 30000), arg("--batch", 32), arg("--lr", 5e-5)
    eval_every, workers = arg("--eval-every", 2000), arg("--workers", 10)
    warm, short = arg("--warmup", 800), arg("--short", 0.0)
    RUN = DATA / arg("--run", "run")
    RUN.mkdir(parents=True, exist_ok=True)
    device = "cuda"
    src = RUN / "last" if "--resume" in sys.argv and (RUN / "last").exists() else DATA / "base"
    if "--init" in sys.argv:                     # 從某次訓練的結果接著練（例如 run\best）
        src = Path(arg("--init", ""))
    model = VisionEncoderDecoderModel.from_pretrained(src).to(device)
    model.config.pad_token_id = 0
    start, eos = model.config.decoder_start_token_id, model.config.eos_token_id
    tok = Tokenizer.from_file(str(DATA / "base" / "tokenizer.json"))
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)

    def lr_at(step: int) -> float:
        if step < warm:
            return lr * step / warm
        return lr * 0.5 * (1 + math.cos(math.pi * min(1.0, (step - warm) / max(1, steps - warm))))

    loader = DataLoader(Mixed(DATA / "base" / "tokenizer.json", seed=int(time.time()) % 10000, short=short), batch_size=batch,
                        num_workers=workers, collate_fn=collate, persistent_workers=True, prefetch_factor=4)
    items = valid_items(600)
    log = (RUN / "log.txt").open("a", encoding="utf-8")

    def say(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    best = evaluate(model, items, tok, start, eos, device)
    say(f"開始：valid 完全正確 {best:.1%}（{src.name}）")
    model.train()
    t0, losses = time.time(), []
    for step, (pixels, labels) in enumerate(loader, 1):
        for g in opt.param_groups:
            g["lr"] = lr_at(step)
        pixels, labels = pixels.to(device, non_blocking=True), labels.to(device, non_blocking=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            loss = seq_loss(model, pixels, labels, start)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        losses.append(loss.item())
        if step % 100 == 0:
            rate = step * batch / (time.time() - t0)
            left = (steps - step) * batch / rate / 60
            say(f"第 {step} 步 loss {np.mean(losses[-100:]):.3f}  {rate:.0f} 張/秒  還要約 {left:.0f} 分")
        if step % eval_every == 0 or step == steps:
            acc = evaluate(model, items, tok, start, eos, device)
            say(f"第 {step} 步 valid 完全正確 {acc:.1%}（目前最好 {best:.1%}）")
            model.save_pretrained(RUN / "last")
            if acc > best:
                best = acc
                model.save_pretrained(RUN / "best")
                say("  → 存成 best")
        if step >= steps:
            break
    say(f"結束，最好 {best:.1%}")


if __name__ == "__main__":
    main()
