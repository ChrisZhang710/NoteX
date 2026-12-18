"""用顯示卡比較多個訓練結果：MathWriting test 的真人手寫，貪婪解碼「整條完全一樣」的比例（D36）。

    .venv-train\\Scripts\\python training\\eval_test.py <模型資料夾> [<模型資料夾> …] [--n 3000] [--app]

--app：照 NoteX 實際的流程（formula_ocr.candidates）：原圖與加粗各做 beam search（5 條，平均 log 機率），
合併後用 formula_ocr.rank 重排（含 REWRITES），算第一名與前三名。比貪婪解碼慢約 10 倍，但和使用者看到的一樣。

模型資料夾是 PyTorch 格式（devdata\\train\\run\\best 之類，不是 models\\ 底下的 ONNX）。
tools\\ocr_eval.py 在 CPU 上跑 NoteX 實際的流程（beam search、兩種前處理、REWRITES），一題 2–3 秒，
只適合幾百題；這裡一千題約一分鐘，用來在很多版本之間挑，挑出來的再用 ocr_eval 確認。
同一批題目、同一種畫法（筆寬 1.2、補正方形），所以數字可以互相比。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare import MW, normalize, parse  # noqa: E402
from train import DATA, evaluate, render_ink, to_pixels  # noqa: E402


def test_items(n: int):
    files = sorted(str(p) for p in (MW / "test").glob("*.inkml"))[:n]
    out = []
    for f in files:
        r = parse(f)
        if r:
            tex, strokes = r
            out.append((to_pixels(render_ink(normalize(strokes), 1.2), square=True), tex))
    return out


@torch.no_grad()
def beam_batch(model, pixels: torch.Tensor, start: int, eos: int, k: int = 5, max_len: int = 160):
    """和 formula_ocr._beam 一樣的 beam search（每條取前 k 個、依平均 log 機率留 k 條），一次做很多張圖。"""
    enc = model.encoder(pixel_values=pixels).last_hidden_state
    beams = [[([start], 0.0, False)] for _ in range(len(pixels))]
    for _ in range(max_len):
        live = [(i, b) for i, bs in enumerate(beams) for b in bs if not b[2]]
        if not live:
            break
        ids = torch.tensor([b[0] for _, b in live], device=pixels.device)
        hid = enc[torch.tensor([i for i, _ in live], device=pixels.device)]
        with torch.autocast("cuda", dtype=torch.bfloat16):
            logits = model.decoder(input_ids=ids, encoder_hidden_states=hid).logits[:, -1].float()
        logp = torch.log_softmax(logits, -1)
        top_lp, top_id = logp.topk(k, -1)
        top_lp, top_id = top_lp.tolist(), top_id.tolist()
        cand = [[b for b in bs if b[2]] for bs in beams]
        for (i, (seq, score, _)), lps, tids in zip(live, top_lp, top_id, strict=True):
            for lp, t in zip(lps, tids, strict=True):
                cand[i].append((seq + [t], score + lp, t == eos))
        beams = [sorted(c, key=lambda b: b[1] / len(b[0]), reverse=True)[:k] for c in cand]
    return [[(seq, score / len(seq)) for seq, score, _ in bs] for bs in beams]


def app_eval(model, grays, texs, tok, start, eos) -> tuple[int, int]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from notex.mathx.formula_ocr import clean_latex, rank
    from ocr_eval import normalize

    top1 = top3 = 0
    for b in range(0, len(grays), 24):
        chunk = grays[b:b + 24]
        scored = [dict() for _ in chunk]
        for thick in (False, True):
            pix = torch.from_numpy(np.stack([to_pixels(g, True, thick) for g in chunk])).to("cuda")
            for d, res in zip(scored, beam_batch(model, pix, start, eos), strict=True):
                for seq, s in res:
                    tex = clean_latex(tok.decode([t for t in seq[1:] if t != eos]))
                    if tex and s > d.get(tex, -1e9):
                        d[tex] = s
        for d, tex in zip(scored, texs[b:b + 24], strict=True):
            got = [normalize(g) for g in rank(d)[:3]] if d else []
            want = normalize(tex)
            top1 += bool(got) and got[0] == want
            top3 += want in got
    return top1, top3


def main() -> None:
    from tokenizers import Tokenizer
    from transformers import VisionEncoderDecoderModel

    a = sys.argv[1:]
    n = int(a[a.index("--n") + 1]) if "--n" in a else 3000
    names = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--n")]
    app = "--app" in a
    if app:
        files = sorted(str(p) for p in (MW / "test").glob("*.inkml"))[:n]
        parsed = [r for r in map(parse, files) if r]
        grays = [render_ink(normalize(s), 1.2) for _, s in parsed]
        texs = [t for t, _ in parsed]
        items = list(zip(grays, texs, strict=True))
    else:
        items = test_items(n)
    tok = Tokenizer.from_file(str(DATA / "base" / "tokenizer.json"))
    print(f"MathWriting test {len(items)} 題", flush=True)
    for name in names:
        model = VisionEncoderDecoderModel.from_pretrained(name).to("cuda").eval()
        if app:
            t1, t3 = app_eval(model, grays, texs, tok, model.config.decoder_start_token_id, model.config.eos_token_id)
            print(f"  {name}: 第一名 {t1 / len(items):.1%}（{t1}/{len(items)}），前三名 {t3 / len(items):.1%}", flush=True)
            del model
            torch.cuda.empty_cache()
            continue
        acc = evaluate(model, items, tok, model.config.decoder_start_token_id, model.config.eos_token_id, "cuda")
        k = round(acc * len(items))
        # 二項分布的標準差，兩個版本差不到兩倍這個數就當作一樣
        sd = np.sqrt(acc * (1 - acc) / len(items))
        print(f"  {name}: {acc:.1%}（{k}/{len(items)}，±{sd:.1%}）", flush=True)
        del model
        torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
