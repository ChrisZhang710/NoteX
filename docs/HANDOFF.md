# 交接說明（接手的 Claude 先讀這份）

最後更新：2026-12-18，M2 完成時。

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
.venv\Scripts\python -m pytest -q                  # 全部測試（約 15 秒）
.venv\Scripts\python -m notex                      # 開程式（目前是 M0 示範閱讀器）
.venv\Scripts\python -m notex samples\engineering_math.pdf
.venv\Scripts\python -m notex --selftest           # 無視窗自我檢查
.venv\Scripts\python tools\make_sample_pdf.py      # 產生測試用假教科書 samples\engineering_math.pdf
.venv\Scripts\python spikes\curl_benchmark.py      # 捲頁幀率量測（會開視窗約 6 秒）
.venv\Scripts\python spikes\render_jitter.py       # 渲染對介面延遲的量測
.venv\Scripts\pyinstaller packaging\notex.spec --noconfirm   # 打包 → dist\NoteX\NoteX.exe
.venv\Scripts\ruff check .                       # 靜態檢查（每階段結束跑）
.venv\Scripts\python spikes\shelf_preview.py       # 書櫃各狀態截圖（暫時書庫在 spikes\out\devlib）
.venv\Scripts\python spikes\reader_preview.py      # 閱讀器各狀態截圖與 JSON 摘要
```
- venv 是 Python 3.12（`py -3.12 -m venv .venv`），不要用機器預設的 3.15。
- 套件版本鎖在 `requirements.lock.txt`；重建：`.venv\Scripts\pip install -r requirements.lock.txt`。
- 在 Git Bash 裡跑 Python 要加 `PYTHONIOENCODING=utf-8`，否則印中文會因 cp950 編碼報錯。

## 現況
- M0 技術驗證完成（數字見 M0_REPORT.md）。
- M1 書櫃完成：木書架、匯入、封面編輯器、編輯模式、右鍵選單（`spikes\shelf_preview.py` 截圖）。
- **M2 閱讀器完成（2026-12-18）**：`notex/ui/reader.py`。捲頁檢視 ↔ 放大檢視自動切換、渲染快取與預渲染、
  放大時高解析度重繪（超大倍率只渲染可見範圍）、皮革抽屜（目錄／書籤）、Ctrl+G 印刷頁碼跳頁、頁面滑桿、
  書籤緞帶、開書動畫、記住頁碼與縮放、顯示卡不支援時退回 2D。截圖：`spikes\reader_preview.py`。
- 測試 62 項（`pytest`），`ruff check .` 乾淨，`dist\NoteX\NoteX.exe --selftest` 通過。

## 下一步：M3 劃記
建議順序（每一步都寫測試、截圖看過）：
1. `core/annotations.py`：schema v3 加 strokes、notes 資料表（欄位見 ARCHITECTURE.md），提供 CRUD；
   復原／重做做成「指令物件」堆疊（每本書一個，關書清空）。
2. 工具列加鉛筆盒（手形 V、鋼筆 P、螢光筆 H、橡皮擦 E、文字 T、便利貼 N）。選了畫筆時，即使是適合頁面也用 PageCanvas
   （ReaderWindow.set_zoom 目前縮到適合頁面會自動切回捲頁，要加「目前工具不是手形就不切」）。
3. PageCanvas 畫筆跡：座標一律存 PDF point（page_rect().topLeft() + pt × zoom 換算）；螢光筆用 Multiply 混色不蓋字；
   滑鼠移動時用 QPainterPath 平滑；放開時存檔（自動存檔＝每一筆都寫資料庫）。
4. 捲頁檢視顯示劃記：把「頁面圖＋劃記」合成後交給 PageCurlWidget，key 加上劃記版本號。
5. 文字方塊與便利貼：內容含 `$…$` 時用 mathx/latex.py 的 split_text_math + render_latex 排版；便利貼收合／展開規格見 UI_SPEC.md。
6. 一鍵截圖 Ctrl+Shift+S：在目前檢視上拖框 → 換算成 PDF 座標 → RenderClient.render(clip=…, scale=2×螢幕) → 剪貼簿。
7. 插入方格紙頁：pages 資料表已預留 kind=grid；閱讀器目前用「PDF 頁序」當頁碼，要改成依 Library.page_keys() 的閱讀順序
   （這是 M3 最大的重構，建議最後做，並先寫測試）。

## 慣例
- 程式碼識別字用英文；註解、文件、介面文字用繁體中文。
- 新模組開頭的 docstring 要寫：這個模組做什麼、和誰互動、已知限制。
- 介面元件不直接碰資料庫：經 core/ 的服務。
- 每個里程碑結束：跑 pytest、ruff、相關 spike 截圖自己看過；更新 ROADMAP 勾選、本檔「現況／下一步」、必要時 ARCHITECTURE 與 DECISIONS，並 commit。
- 開發時不要動到使用者真正的書庫：設 `NOTEX_DATA_DIR` 指到 spikes\out\devlib 之類的資料夾。
- 新增依賴：裝進 .venv、加到 pyproject.toml、重新 `pip freeze > requirements.lock.txt`，打包有資料檔的套件要加進 packaging/notex.spec 的 collect_all 清單。

## 已知問題／待辦
- 對話框（封面編輯器、確認框）跟著 Windows 深色模式變深色，和擬物化風格不太搭；之後可考慮固定淺色調色盤。
- 書櫃還沒有書名搜尋與清單檢視（v1）。
- 開大檔時 ReaderWindow.open_book 會在主執行緒等渲染行程開檔（含讀每頁頁碼標籤），上千頁的書可能停頓約 1 秒；之後可改成非同步。
- 捲頁速度／關閉動畫還沒有設定畫面（turn_duration 已支援）。
- 捲頁：翻到後段紙張會疊到書脊左邊（像攤開的雙頁）並略超出頁面下緣；單頁模式時考慮淡出，或做雙頁模式。
- 渲染量測用的是簡單的假教科書；請使用者提供一本真實（最好是掃描版）教科書再量一次（放到 samples\，不進 git）。
- 核心啟動時 ipykernel 會印「Kernel is running over TCP without encryption」警告：只聽 127.0.0.1 且有 HMAC，可忽略。
