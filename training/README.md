# 手寫公式辨識模型的微調（D36）

NoteX 內建的公式辨識模型是 Pix2Text-MFR 1.5（TrOCR：DeiT 編碼器＋小型解碼器，約 3000 萬參數）。
這裡的腳本用 Google MathWriting 的真人手寫把它微調得更適合 NoteX 的手寫（滑鼠、觸控筆寫在方格紙上），
特別是容易認錯的 5、⊂、x、大括號。

**這些腳本不會被打包**，只在開發機上用；產出的模型放到 `models\notex-mfr\`（格式和原本一樣，NoteX 直接讀）。

## 環境（只要做一次）

訓練需要 PyTorch 顯示卡版（約 3 GB），裝在另一個環境，不放進 NoteX 的 .venv：

```powershell
py -3.12 -m venv .venv-train
.venv-train\Scripts\python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
.venv-train\Scripts\python -m pip install "transformers>=4.45,<5" onnx onnxruntime pillow numpy tokenizers PySide6
```

RTX 50 系列一定要 cu128（以上）的版本。

## 資料

- MathWriting 2024（Google，CC BY-NC-SA 4.0：**只能非商業使用**；用它訓練出的模型也一樣）：
  `https://storage.googleapis.com/mathwriting_data/mathwriting-2024.tgz`（2.9 GB）解壓到 `devdata\mathwriting\`。
  train 23 萬筆真人手寫、synthetic 40 萬筆合成、valid／test 各約 1.6 萬／7600 筆。檔案是 InkML（筆跡座標＋LaTeX）。
- 印刷公式：用同一批 LaTeX 以 NoteX 自己的排版畫出來，避免模型練手寫時忘了印刷體（「框選公式」也用同一個模型）。
- 使用者自己的字：書庫的 `ocr_memory` 資料表（`mathx/ocr_memory.py` 存的圖與筆跡），`prepare.py --user <書庫>` 會加進去。

## 步驟

```powershell
.venv-train\Scripts\python training\onnx_to_torch.py      # 1. 把官方的 ONNX 權重換回 PyTorch（官方只發布 ONNX）
.venv-train\Scripts\python training\prepare.py            # 2. 筆跡整理成一個檔、印刷公式畫好
.venv-train\Scripts\python training\train.py --steps 20000 --lr 3e-5 --workers 7   # 3. 微調（RTX 5070 Ti 約 60 分鐘）
.venv-train\Scripts\python training\compose.py          # 3b. 單一符號拼成短式子（{3}、A⊂B、x=5…）
.venv-train\Scripts\python training\train.py --init devdata\train\run\best --run run2 --short 0.25 --steps 5000 --lr 2e-5 --warmup 300 --workers 7
.venv-train\Scripts\python training\export_onnx.py devdata\train\run2\last   # 4. 轉回 ONNX → models\notex-mfr\（第二階段用 last，見下）
.venv\Scripts\python tools\ocr_eval.py pix2text-mfr-1.5 notex-mfr --synth 10 --mw 500   # 5. 和原本的比
```

訓練用的圖一律用 NoteX 自己的 `ink.strokes_image` 畫（筆寬、留白、補正方形都和實際使用一樣），
另外加隨機的筆寬、抖動、傾斜、點變稀（模擬滑鼠），這是比直接拿別人畫好的圖準的主要原因。

## 踩過的坑

- **不要用 `model(labels=...)` 的 loss。** transformers 4.57 的 VisionEncoderDecoderModel 會再錯開一格（ForCausalLMLoss），
  等於叫模型猜「下下個」token：同一批資料內建 loss 17、正確的 2.0，第一次試跑 300 步準確度從 11.7% 掉到 0.5%。
  train.py 的 `seq_loss` 自己錯開一次再算。
- **`torch.onnx.export` 之後模型會留在訓練模式**（dropout 開著），export_onnx.py 驗證前要 `model.eval()`，否則會以為匯出壞了。
- **訓練目標的格式要跟原模型一樣**：token 之間空一格（`\frac { 1 } { 2 }`），但 `\begin{matrix}` 的環境名稱不能拆開。
- **點一下的筆跡**（i 的點、\cdot）在 MathWriting 裡常是好幾個同座標的點，Qt 不畫長度 0 的線，`ink.stroke_path` 要特別處理。
- 速度（RTX 5070 Ti、batch 32、7 個畫圖行程）：約 130 張／秒，GPU 使用率 45–75%（瓶頸在 CPU 畫圖），2 萬步約 90 分鐘。
  記憶體：每個畫圖行程約 1 GB，總共約 17 GB。
- **第二階段要匯出 `run2\last`，不是 best**：best 只看 MathWriting valid（長式子為主），短式子練好之後它反而降約 1%
  （63.8% → 63.0%），所以 run2 不會存 best。實際比較要看 `tools\ocr_eval.py --synth 8 --printed --mw 150`：

  | 模型 | 模擬易錯符號 80 題 | 印刷 20 題 | MathWriting test 150 題 |
  |---|---|---|---|
  | pix2text-mfr（1.0） | 61 | 18 | 22 |
  | pix2text-mfr-1.5 | 71 | 18 | 29 |
  | 第一階段 | 63（{3} 只剩 3/8） | 19 | 85 |
  | 第二階段（現在的 notex-mfr） | 69 | 19 | 86 |

  （第一名就對的題數；含 formula_ocr.REWRITES 的改寫。剩下的錯幾乎都是直線畫的 x 被認成大寫 X，正確答案都在前三名。）
