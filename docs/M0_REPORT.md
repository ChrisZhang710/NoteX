# M0 技術驗證報告（2026-12-18）

結論：**四項風險全部排除，架構不需要改**，可以進入 M1。

測試機：Windows 11、NVIDIA GeForce RTX 5070 Ti、180 Hz 螢幕、Python 3.12.10、PySide6 6.12.1、PyMuPDF 2.2。
測試書：`tools/make_sample_pdf.py` 產生的 60 頁假工程數學課本（純文字頁，比真實教科書輕）。

## 1. 捲頁動畫（spikes/curl_benchmark.py）

| 項目 | 結果 | 目標 |
| --- | --- | --- |
| 平均幀率（垂直同步開） | 177 fps（螢幕 180 Hz） | 60 fps |
| 每幀時間中位數 | 5.6 ms | — |
| 每幀時間 p99 | 6.8–8.7 ms | — |
| 最慢一幀 | 60–71 ms | 待改善 |
| OpenGL | 3.3 Core，無錯誤 | — |

- 最慢那一幀發生在每次翻完頁、`setPages` 重新上傳兩張貼圖（含 mipmap）時。M2 要改成依頁碼快取 GPU 貼圖並預先上傳。
- **M2 更正**：60–70 ms 大多是量測腳本自己在動畫中途截圖（grabFramebuffer）造成的。M2 加上貼圖快取、只量動畫中的幀、
  排除截圖那兩幀之後：平均 180 fps、p99 6.4 ms、最慢 15 ms、沒有任何超過 20 ms 的幀。
- 效果截圖：spikes/out/curl_static.png、curl_mid.png（執行量測腳本會重新產生）。
- 踩到的坑（已解決，詳見 DECISIONS.md D5）：PySide6 6.12 的 float uniform 設不進去，造成圓柱半徑為 0、變成平摺且邊緣鋸齒。

## 2. 渲染不擋介面（spikes/render_jitter.py）

主執行緒跑 10 ms 計時器（模擬動畫），同時渲染 40 頁（scale 2.0）：

| 方式 | 計時器最長間隔 | p95 間隔 | 每頁渲染時間中位數 |
| --- | --- | --- | --- |
| 主執行緒直接渲染 | 29.7 ms | 25.2 ms | 19.0 ms |
| 獨立渲染行程 | 12.3 ms | 11.4 ms | 21.3 ms |

- 開檔（含讀取每頁尺寸、印刷頁碼、目錄）5.9 ms。
- 測試書的頁面很簡單；真實掃描版教科書每頁可能 100–300 ms，主執行緒渲染會整個凍住，獨立行程的差距只會更大。**待辦：拿使用者真實的教科書再量一次。**

## 3. LaTeX 排版（tests/test_latex.py、spikes/out/latex_samples.png）

- 全部可排：分數、根號、積分、極限、總和、bmatrix、pmatrix、vmatrix、cases、aligned、偏微分、向量箭頭、希臘字母，以及 SymPy 輸出的反矩陣、Piecewise、拉氏轉換結果。
- 單一公式排版約 0.1–0.2 秒（第一次），之後有快取。
- 踩到的坑（已解決，D4）：ziamath 預設 SVG 用 `<symbol>`，Qt 畫不出字形，需設 `ziamath.config.svg2 = False`。
- 小缺點：矩陣欄距稍窄、行內模式的 lim 下標放在旁邊（顯示模式 `inline=False` 會放在下方）。

## 4. 計算核心（tests/test_kernel.py）

| 項目 | 開發模式 | 打包後 EXE |
| --- | --- | --- |
| 核心啟動（含預載 SymPy、NumPy、Matplotlib、Pint） | 1.8 秒 | 2.8 秒 |
| SymPy 結果回傳 LaTeX | ✅ | ✅ |
| Matplotlib 圖片回傳 | ✅ | ✅ |
| Pint 單位（5 kΩ × 2 mA = 10 V） | ✅ | ✅ |
| 中斷無窮迴圈、變數保留 | ✅ | ✅ |
| 重啟清空變數、預載重跑 | ✅ | — |

## 5. 打包（packaging/notex.spec，PyInstaller 6.22 onedir）

- `dist\NoteX\NoteX.exe --selftest` 全部通過（渲染行程、LaTeX、計算核心、scipy 子模組、畫圖、單位）。
- 視窗版能開啟示範閱讀器（主行程 + 渲染行程）。
- 建置約 2–3 分鐘。
- **體積 433 MB**（工前報告估 250–350 MB）。最大：PySide6 103 MB、PyMuPDF 94 MB（其中 `pymupdf/layout` 49 MB 是用不到的版面分析模型）、SciPy 84 MB、jedi 23 MB。M5 瘦身：排除 pymupdf.layout／pymupdf4llm、更多 Qt 外掛；安裝檔壓縮後預估 130–160 MB。
- 踩到的坑（已解決）：
  - 不能用 `notex/__main__.py` 當 PyInstaller 進入點（相對 import 失敗）→ 改用 packaging/launch.py。
  - 計算核心用到的套件程式本身沒 import → spec 裡要 collect_submodules，並列出常用標準函式庫。
  - 視窗版沒有主控台，`sys.stdout` 是 None → `__main__._ensure_stdio()`。

## 自動測試
`pytest`：28 項全部通過（約 11 秒）。
