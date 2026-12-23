# 交接說明（接手的 Claude 先讀這份）

最後更新：2026-12-23，修正 matplotlib 圖裡的中文不見之後（D52）。

## 這是什麼
NoteX：Windows 原生的擬物化電子教科書閱讀器，給讀工程的學生用。
木書櫃放電子書 → 打開有捲頁翻書動畫 → 可縮放、劃記、打字、貼可收合 LaTeX 便利貼、一鍵截圖問 AI →
右側有 Python（SymPy）/ LaTeX 計算紙。最後（M6）要做手寫算式辨識成 LaTeX 並自動計算。

使用者：以繁體中文溝通；主要用滑鼠、鍵盤、觸控板；顯示卡 RTX 5070 Ti、180 Hz 螢幕。

## 先讀哪些檔
1. 本檔：現況與下一步
2. `docs/ROADMAP.md`：里程碑、39 項功能與版本、MVP 驗收情境
3. `docs/ARCHITECTURE.md`：行程架構、模組地圖、資料表、座標慣例
4. `docs/UI_SPEC.md`：視覺、便利貼行為、快捷鍵
5. `docs/DECISIONS.md`：為什麼這樣做，**以及踩過的坑**（PySide6 uniform、ziamath svg2、Windows 共享記憶體）
6. `docs/M0_REPORT.md`：M0 實測數字

工前報告（使用者看過並同意）：https://claude.ai/artifact/RXSyT3G8eNZDv747KjqWAQ

## 開發環境
```powershell
cd C:\Users\0710r\Desktop\NoteX
.venv\Scripts\python -m pytest -q                  # 全部測試（約 80 秒）
.venv\Scripts\python -m notex                      # 開程式
.venv\Scripts\python -m notex samples\engineering_math.pdf
.venv\Scripts\python -m notex --selftest           # 無視窗自我檢查
Start-Process dist\NoteX\NoteX.exe --selftest -Wait   # 打包後的自檢「一定要」這樣跑（像雙擊一樣沒有主控台），結果看 %LOCALAPPDATA%\NoteX\selftest.json
.venv\Scripts\python tools\make_sample_pdf.py      # 產生測試用假教科書 samples\engineering_math.pdf
.venv\Scripts\python spikes\curl_benchmark.py      # 捲頁幀率量測（會開視窗約 6 秒）
.venv\Scripts\python spikes\render_jitter.py       # 渲染對介面延遲的量測
.venv\Scripts\pyinstaller packaging\notex.spec --noconfirm   # 打包 → dist\NoteX\NoteX.exe
.venv\Scripts\ruff check .                       # 靜態檢查（每階段結束跑）
.venv\Scripts\python spikes\shelf_preview.py       # 書櫃各狀態截圖（暫時書庫在 spikes\out\devlib）
.venv\Scripts\python spikes\reader_preview.py      # 閱讀器各狀態截圖與 JSON 摘要
.venv\Scripts\python spikes\annotate_preview.py    # 劃記、便利貼、截圖的截圖
.venv\Scripts\python spikes\math_preview.py          # 計算紙截圖（真的核心）
.venv\Scripts\python spikes\mvp_acceptance.py        # MVP 驗收情境 8 步（450 頁、真視窗、真核心；要看到 ALL PASS）
.venv\Scripts\python spikes\links_preview.py         # 書內連結的截圖
.venv\Scripts\python spikes\ai_preview.py            # AI 面板（假回答）與手寫辨識→計算→貼回的截圖（真模型、真核心）
.venv\Scripts\python tools\fetch_models.py           # 下載公式辨識模型到 models\（不進 git；打包前一定要有）
.venv\Scripts\python tools\ocr_eval.py pix2text-mfr-1.5 notex-mfr --synth 8 --printed   # 公式辨識評分（比較模型）
.venv-train\Scripts\python training\train.py        # 微調公式辨識模型（另一個環境，步驟見 training\README.md）
.venv\Scripts\python tools\build_guide.py         # 使用說明書（中英 PDF）與安裝檔的圖；介面改了要重跑（--reuse 沿用截圖）
.venv\Scripts\python tools\build_site.py          # 介紹與下載網頁 site\notex.html＋連結預覽圖 site\notex-og.png（兩個都放上 chriszhang.net 根目錄；下載連結、統計代號在檔案開頭）
.venv\Scripts\python tools\demo_clips.py          # 推廣用示範動畫 promo\media\demo_*.gif／webp（真的辨識、真的連 Google 翻譯）；推廣清單與發文草稿在 promo\
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" packaging\notex.iss   # 安裝檔 → dist\NoteX-Setup-0.1.0.exe（先打包 EXE）
wsl -d Ubuntu-22.04 -u root -- bash /mnt/c/Users/0710r/Desktop/NoteX/packaging/linux/build.sh   # Linux 版 → dist\NoteX-<版本>-x86_64.AppImage、dist\notex_<版本>_amd64.deb（D50）
.venv\Scripts\python tools\build_msix.py [--layout]   # 商店版 → dist\NoteX-0.1.0.msix（先打包 EXE；工具在 tools\winsdk，見下面「MSIX」）
```
- venv 是 Python 3.12（`py -3.12 -m venv .venv`），不要用機器預設的 3.15。
- 套件版本鎖在 `requirements.lock.txt`；重建：`.venv\Scripts\pip install -r requirements.lock.txt`。
- 在 Git Bash 裡跑 Python 要加 `PYTHONIOENCODING=utf-8`，否則印中文會因 cp950 編碼報錯。

## 現況
- M0 技術驗證完成（數字見 M0_REPORT.md）。
- M1 書櫃完成：書架（現在是封面格狀，D32）、匯入、封面編輯器、編輯模式、右鍵選單（`spikes\shelf_preview.py` 截圖）。
- **M2 閱讀器完成（2026-12-18）**：`notex/ui/reader.py`。捲頁檢視 ↔ 放大檢視自動切換、渲染快取與預渲染、
  放大時高解析度重繪（超大倍率只渲染可見範圍）、皮革抽屜（目錄／書籤）、Ctrl+G 印刷頁碼跳頁、頁面滑桿、
  書籤緞帶、開書動畫、記住頁碼與縮放、顯示卡不支援時退回 2D。截圖：`spikes\reader_preview.py`。
- 測試 567 項（566 過、1 項在捲頁模式不適用而略過），`ruff check .` 乾淨，`dist\NoteX\NoteX.exe --selftest` 通過（2026-12-23）；
  `spikes\mvp_acceptance.py` ALL PASS（2026-12-22，改 D51 之前）。

- **M3 劃記完成（2026-12-18）**：鉛筆盒（ui/pencil_case.py）、鋼筆／螢光筆／橡皮擦、文字方塊、可收合 LaTeX 便利貼
  （ui/notes.py、ui/annotate.py、ui/ink.py）、一鍵截圖（ui/snip.py）、自動存檔與復原重做（core/annotations.py，schema v3）、
  插入方格紙頁（Library.insert_page／delete_page；閱讀器 self.pages 是閱讀順序）。截圖：`spikes\annotate_preview.py`。

- **M4 計算紙完成（2026-12-18）**：右側便條本面板（Ctrl+M）。`ui/math_panel.py`（格子增刪、執行、存檔）、
  `ui/math_cells.py`（一格的畫面）、`ui/code_edit.py`（程式碼框、上色、縮排）、`mathx/worker.py`（背景執行緒、排隊、中斷、重啟）、
  `core/cells.py`（資料）。結果可貼到書頁（自動找空白處）；文字方塊可用文字工具（T）拖曳。截圖：`spikes\math_preview.py`。

- **UI 美化完成（2026-12-18）**：亞麻桌面與書頁厚度（skin.paint_desk）、木紋皮紋重做、固定淺色主題（ui/theme.py）。
- **M5（2026-12-18）**：驗收情境 8 步全過、EXE 自檢通過；安裝檔只有腳本。
- **選字一個字一個字選（2026-12-21，D47）**：選字翻譯的「自動」拖曳，中文可以只選其中幾個字（render/worker.py text_units）。
- **使用說明書與新安裝檔（2026-12-21，D48）**：中英各一本 10 頁的說明書（notex/resources/guide，tools/build_guide.py 產生），
  第一次啟動放上書櫃（書櫃空的就直接打開），設定最下面「使用說明」隨時打開（notex/guide.py）。安裝檔三步：
  歡迎（介紹、桌面捷徑）→ 安裝中輪播功能 → 完成；跟著 Windows 語言（繁中／英文）與深淺色（packaging/notex.iss、
  ChineseTraditional.isl、art/）。用測試版（/DTEST）實際跑過中文深色、英文淺色兩種。
- **搜尋手寫改成前瞻功能（2026-12-21，D46）**：設定 → 前瞻功能 → 搜尋手寫，預設關（prefs handwriting_text）；
  套索右鍵轉文字一直可用。程式圖示使用者決定不換。
- **手寫轉文字與搜尋、在此頁搜尋、套索複製貼上（2026-12-21，D45）**：手寫用 Windows 內建手寫辨識（inkocr.py、
  resources/ocr/winink.ps1）在背景認成文字存書庫（ui/ink_index.py，schema v11 ink_text），全書搜尋找得到（✍）；
  Ctrl+F 改成書頁右上角的「在此頁搜尋」（ui/find_bar.py），再按一次才找整本書；套索右鍵「手寫轉成文字方塊」「複製手寫的文字」；
  套索 Ctrl+C／X／V；設定視窗最下面有版本、製作人、問題回報信箱。
- **參考小窗即時更新、中英文介面檢查（2026-12-21，D44）**：參考小窗跟著同一頁的筆跡更新；中文介面的 Qt 按鈕不再是英文；窄面板按鈕不擠扁。檢查翻譯用 `spikes\i18n_sweep.py`。
- **聯立方程式、參考小窗換頁與停靠（2026-12-20，D43）**：手寫大括號聯立方程式可以解；參考小窗有頁碼、目錄，可停靠在書頁下方。
- **書櫃整理（2026-12-20，D42）**：書櫃下拉清單（全部書櫃、新增／改名／刪除，空書櫃也能先建）、顏色標籤（黃藍綠紅紫，右鍵）與上方顏色篩選圓點、最後開啟／書名（自然排序）／加入時間升降冪；schema v10（books.color、shelves 表）。
- **v1 第一批（2026-12-18）**：書櫃搜尋與還原移除的書、書內搜尋（Ctrl+F）、筆記清單、紙張顏色、翻頁速度、Shift 直線、匯出含劃記的 PDF、書內連結與返回。
- **v1 第二到四批（2026-12-18）**：圖形工具、套索、局部擦除；截圖標註書名頁碼、錯題本、圖表貼到書頁；
  清單檢視、.notex 打包檔、參考小窗、裁掉白邊、便利貼「+N」、頁邊延伸計算區。截圖：`spikes\batch4_preview.py`。

- **M5 完成（2026-12-18）**：Inno Setup 6 用 winget 裝在使用者層（`%LOCALAPPDATA%\Programs\Inno Setup 6`），
  安裝檔編譯、靜默安裝、安裝後的 EXE 自檢、解除安裝都實際跑過。
- **v1 內建 AI 與 M6 手寫算式完成（2026-12-18）**：
  - 問 AI 面板（Ctrl+J）：`ai/providers.py`（Claude／Gemini／Ollama 統一串流介面）、`ui/ai_settings.py`、`ui/ai_panel.py`。
    使用者還沒設定任何金鑰，**Claude／Gemini 沒有真的連線測過**（測試用假的 client；不要自己拿使用者金鑰付費測）。
  - 手寫算式（套索圈起後 Ctrl+Shift+R）與框選公式（Ctrl+Shift+F）：`mathx/formula_ocr.py`（離線模型）、
    `mathx/hw_compute.py`（核心裡的 SymPy）、`ui/formula_dialog.py`。實測數字與取捨見 ROADMAP「M6」與 DECISIONS D23、D24。
  - 截圖：`spikes\ai_preview.py`。
- **手寫計算板完成（2026-12-18）**：Ctrl+K 或工具列「手寫計算」，右側方格紙寫算式按「解／＝」（`ui/hw_panel.py`，DECISIONS D26）。
  套索圈選的流程保留。截圖：`spikes\hw_preview.py`。
- **命題真假（2026-12-18）**：手寫計算板的「T/F」與圈選小窗的「判斷真假」，∀ ∃ ∈ 連接詞 → T／F，附反例或例子；
  Enter（自動）遇到命題也會判斷真假，一個變數的不等式解出範圍（`mathx/logic.py`，DECISIONS D27，tests/test_logic.py）。
- **手寫計算板調整、鉛筆盒重畫（2026-12-18）**：不再停筆自動辨識，按「辨識」／＝／解才辨識，方格紙不會跳動；
  「貼到書頁」貼整條算式連答案（結果的 full），另有「只貼答案」（D31）。剪刀、鋼筆、螢光筆重畫（圓柱反光、金屬刀片）。
- **素材美化（2026-12-18）**：木紋、層板、亞麻、皮革改用 ambientCG CC0 照片材質（notex/resources/textures，D30）；
  新的程式圖示（tools/build_icon.py → notex/resources/notex.ico，EXE、安裝檔、視窗共用）；抓手工具改畫成手；
  停用的按鈕改成半透明。換素材：下載原圖後跑 `tools\build_textures.py <資料夾>`。
- **便利貼手寫、形狀校正、翻頁按鈕（2026-12-18）**：便利貼編輯器多了手寫板（notes.ink，schema v8，D29）；
  鋼筆／螢光筆的鉛筆盒選項是形狀校正開關（直線、圓、橢圓、方形、全開／全關，`core/shape_fit.py`，D28）；
  底部列有「◀ 上一頁」「下一頁 ▶」。截圖：`spikes\pen_preview.py`。
- **介面現代化（2026-12-18，D32）**：2026 年扁平風，跟著 Windows 淺色／深色自動切換（`ui/style.py` 色票，UI_SPEC「色票」）。
  書櫃改成封面格狀、工具列半透明、側欄分段控制、面板扁平。舊擬物化外觀備份在 git tag／分支 `classic-skeuomorphic`
  與 `dist\NoteX-Setup-0.1.0-classic.exe`。鉛筆盒工具改成 Lucide 線條圖示（ui/icons.py，D33）。新寫的介面一律用 style token，不要寫死顏色；截圖兩種模式用 `NOTEX_THEME=light|dark`。

- **筆的粗細與更多顏色（2026-12-18）**：鋼筆八色、螢光筆六色，粗細三段（ink.PEN_WIDTHS／HIGHLIGHT_WIDTHS，設定 pen_widths）；
  便利貼、文字方塊編輯器改成圓形色塊（notes.color_swatch）。深色模式側邊的紙（計算紙、手寫計算板、紀錄卡片）是米黃色（style 的 paper／grid_paper token）。
  截圖：`spikes\pencil_preview.py`（NOTEX_THEME=dark 看深色）。
  陷阱：PencilCase 的筆寬叫 stroke_width()，不要取名 width()，會蓋掉 QWidget.width()。
- **調色盤與粗細拉桿（2026-12-19，D34）**：顏色圓點最後的「＋」開 ui/ink_picker.py（色域、色碼、最近用過、粗細拉桿）。
  螢光筆限制淺色（ink.highlighter_safe）。設定：stroke_widths（point，舊的 pen_widths 自動換算）、ink_colors、recent_colors。
- **筆跡多也不卡（2026-12-19，D34、D35）**：PageCanvas._layer_image 快取「紙＋頁面圖＋已存劃記」，劃記變了只重畫變了的那幾塊，
  捲出範圍只補新露出來的條。`spikes\ink_live_benchmark.py`（`--direct` 量以前的做法）1500 筆每格最慢：寫字 4、放下筆 12、
  整筆擦 8、局部擦 14、套索搬 16、放大捲動 6 ms（以前都在 200 ms 以上）。開頁、換縮放時整張重建一次約 90–100 ms。
  陷阱：劃記以外會改變這張圖的東西要加進 _layer_image 的 content；會改變筆跡外觀的欄位要加進 Annotator.ink_boxes 的簽章。
  測試失敗時設 `NOTEX_LAYER_DEBUG=1` 會把兩張圖存到 spikes\out\layer_debug_*.png。

- **手寫辨識加強（2026-12-19，D36）**：用 MathWriting 微調的模型 models\notex-mfr（training\，另一個環境 .venv-train）、
  常見認錯改寫（formula_ocr.REWRITES）、記住使用者的修正（mathx/ocr_memory.py，schema v9，手寫計算板「學習」選單）。
  評分：`tools\ocr_eval.py pix2text-mfr-1.5 notex-mfr --synth 8 --printed --mw 150`。MathWriting 真人手寫第一名就對 86/150
  （原本的 1.0 是 22、1.5 是 29），模擬的 5、⊂、{3} 都對，印刷 19/20 沒變差；剩下 x 常被認成大寫 X（數字見 D36）。
  之後通宵又練了幾輪，現在的 notex-mfr 是第三、四輪的權重平均（3000 題貪婪 58.8%，比第二階段多 2.4 點）。
  比很多版本用 `.venv-train\Scripts\python training\eval_test.py <PyTorch 模型資料夾…> --n 3000`（GPU，加 `--app` 照實際流程）。
  再練（第五輪、從頭重練 2 小時、各種平均）都在 58–59% 打轉，這份資料到頂了；下一步要靠使用者自己的字（見 training\README.md 最後）。
  models\notex-mfr 只在這台開發機（不進 git、不在網路上）；別台要照 training\README.md 重新訓練，沒有的話會用 fetch_models 下載的 1.5。

- **手寫計算修正（2026-12-22，D51）**：絕對值、超越方程式不再漏解，三角方程式寫通解，會解常微分方程、拉氏轉換，
  看得懂帶分數、角度、組合。`mathx/solver.py`、`reading.py`、`ode.py`；tests/test_solver.py。
  dist 的 EXE 已重新打包；**安裝檔 NoteX-Setup-0.1.0.exe、AppImage、.deb 還是舊的**（winget 的檢查碼對的是舊安裝檔，重做時要一起更新）。

## 下一步
1. 請使用者拿真實的（最好是掃描版）教科書用一陣子，依回饋修。目前所有測試都用產生的假教科書。
2. 請使用者設定一家 AI 的金鑰（或裝 Ollama）實際問一次，確認錯誤訊息與串流在真服務上正常。
3. 手寫計算板的紀錄不能互相引用（例如先寫 a=3 再算 a²）；使用者需要的話可以讓「解」出來的值變成之後題目的已知數。
4. 手寫辨識：使用者用一陣子之後，用 `training\prepare.py --user <書庫資料夾>` 把書庫裡記下的修正（ocr_memory 表）加進訓練資料再微調一次；
   也可以試把模型量化（int8）縮小安裝檔。
5. 打包體積 624 MB（模型 113、onnxruntime 49、PyMuPDF 94）：PyMuPDF 附的版面分析模型、onnxruntime 的 training／tools 可以再排除。
6. 觸控筆壓感與防誤觸（v1 最後一項）要有筆的裝置。
7. 英文介面（D38）是第一版翻譯，請使用者或英文母語者看過；之後新加的介面文字一律用 tr() 包起來並補 locale/en 的 JSON
   （tests/test_i18n.py 會擋）。
8. 選字翻譯（D39）用的是 Google 沒公開的端點，哪天壞了：先看 translate.parse 的格式；長期可加「正式 Google Cloud
   Translation（要金鑰）」或「用已設定的 AI 翻譯」當備援。使用者說之後要探討更多語言（translate.TARGETS）。
9. 框選辨識（D40、D41）用 Windows 內建的辨識：小的中文字偶爾漏、斜的字認不到。日文、韓文的辨識沒有實機測過
   （這台沒裝），使用者裝了之後請他試。要更準可以試 RapidOCR（要下載模型，先問使用者），或讓有設定 AI 的人改用 AI 看圖。
10. 手寫轉文字（D45、D46，搜尋手寫預設關）只用這台的「中文(繁體)」手寫辨識器測過，而且是程式畫的筆跡；使用者說有些字認不到或認錯。
    很潦草或很小的字可能認不到；要更準可以讓使用者在 Windows 加裝英文手寫辨識，或之後加「用已設定的 AI 看手寫」。
11. 使用說明書的截圖是當下的介面：之後介面有明顯改動（工具列、鉛筆盒、面板），跑一次 `tools\build_guide.py` 更新說明書與安裝檔的圖，
    文字在 tools\guide_text.py。新的安裝檔請使用者實際裝一次（覆蓋安裝原本的 NoteX），看歡迎頁、輪播、完成頁。
12. Microsoft Store（D49）：名稱已在 Partner Center 保留（2026-12-22），身分已填進 tools\build_msix.py；使用者接著建立提交、
    上傳 dist\NoteX-<版本>.msix，步驟與商店文案在 promo\store.md。每出新版要改 notex.__version__ 再打包（商店不收同版號）。MakeAppx 工具：從 nuget.org 下載 Microsoft.Windows.SDK.BuildTools
    （.nupkg 改成 .zip 解開）到 tools\winsdk\pkg。本機測試要開發人員模式（使用者 2026-12-21 同意開了）。
13. Linux 版（D50）：dist\NoteX-<版本>-x86_64.AppImage 與 notex_<版本>_amd64.deb，只在 WSL 的 Ubuntu 22.04 測過
    （WSLg 開得起來、自我檢查全過）；請使用者或有實體 Linux 的人在 GNOME／KDE 上試一次（工作列圖示、深色模式、Secret Service
    存 AI 金鑰、平板筆）。框選辨識與手寫轉文字 Linux 沒有。介面語言預設繁中（所有平台都是），英文使用者要自己到設定改。

## 慣例
- 程式碼識別字用英文；註解、文件、介面文字用繁體中文。
- 新模組開頭的 docstring 要寫：這個模組做什麼、和誰互動、已知限制。
- 介面元件不直接碰資料庫：經 core/ 的服務。
- 每個里程碑結束：跑 pytest、ruff、相關 spike 截圖自己看過；更新 ROADMAP 勾選、本檔「現況／下一步」、必要時 ARCHITECTURE 與 DECISIONS，並 commit。
- 開發時不要動到使用者真正的書庫：設 `NOTEX_DATA_DIR` 指到 spikes\out\devlib 之類的資料夾。
- 新增依賴：裝進 .venv、加到 pyproject.toml、重新 `pip freeze > requirements.lock.txt`，打包有資料檔的套件要加進 packaging/notex.spec 的 collect_all 清單。

## 已知問題／待辦
- 筆跡很多的頁面，放大後高解析度頁面圖送到時快取圖會整張重建一次（1500 筆約 100 ms）：換縮放後一次；超大倍率只渲染看得到的範圍，每次捲動停下都會再來一次。
  儲存沒有問題：7.5 萬筆約 35 MB，存一筆 0.4 ms，翻頁讀一頁 1 ms（`spikes\ink_storage_benchmark.py`）；刪掉的空間要 VACUUM 才會還。
- 頁邊延伸的開關不在復原（Ctrl+Z）裡；收掉之後再復原延伸區的筆跡，要重新打開延伸區才看得到。
- 改了匯出工作（render/export.py 的 job）的欄位時，notex/selftest.py 裡手寫的那份也要改。
- 2026-12-18 以前刪掉的書（trash 裡沒有 notex-data.json）不會出現在還原選單，只能手動重新匯入 original 檔。
- 開大檔時 ReaderWindow.open_book 會在主執行緒等渲染行程開檔（含讀每頁頁碼標籤），上千頁的書可能停頓約 1 秒；之後可改成非同步。
- 捲頁：翻到後段紙張會疊到書脊左邊（像攤開的雙頁）並略超出頁面下緣；單頁模式時考慮淡出，或做雙頁模式。
- 渲染量測用的是簡單的假教科書；請使用者提供一本真實（最好是掃描版）教科書再量一次（放到 samples\，不進 git）。
- 核心啟動時 ipykernel 會印「Kernel is running over TCP without encryption」警告：只聽 127.0.0.1 且有 HMAC，可忽略。
- 手寫辨識（D36 之後）：直線畫的 x 常被認成大寫 X、大寫中間的 ⊂ 有時還是 C（⊂ 會在前三名候選裡）。
  models\notex-mfr 用了 MathWriting（CC BY-NC-SA，非商業），要商用時刪掉它改用 pix2text-mfr-1.5。
- AI 面板的回答不支援 Markdown 表格與程式碼上色（原樣顯示）；一次只能問一題，要等回答完或按「停止」。
- hw_compute 用 sympy 的 parse_latex，它不認識矩陣：有矩陣的式子走 _matrix_compute（D37），只會求值，
  矩陣方程（AX=B）還不會解。聯立微分方程、偏微分方程也不會（D51）。i 當虛數單位（被量詞綁住時例外）；沒有反斜線的 lim、sin、log 會先補回反斜線。
  等號只認大括號外的（\sum_{k=1} 裡的不算），見 hw_compute._top_level_eq。
