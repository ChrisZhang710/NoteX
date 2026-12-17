# 交接說明（接手的 Claude 先讀這份）

最後更新：2026-12-18，M1 完成時。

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
```
- venv 是 Python 3.12（`py -3.12 -m venv .venv`），不要用機器預設的 3.15。
- 套件版本鎖在 `requirements.lock.txt`；重建：`.venv\Scripts\pip install -r requirements.lock.txt`。
- 在 Git Bash 裡跑 Python 要加 `PYTHONIOENCODING=utf-8`，否則印中文會因 cp950 編碼報錯。

## 現況
- M0 技術驗證完成（數字見 M0_REPORT.md）。
- **M1 書櫃完成（2026-12-18）**：木書架畫面、拖放／按鈕匯入（背景執行緒，重複偵測）、自動封面、封面編輯器（第一頁／某頁／圖片裁切／布面燙金）、
  編輯模式（抖動＋刪除徽章，刪除是搬到 trash）、右鍵選單（改名、移書架、印刷頁碼偏移、在檔案總管顯示）、排序、「新」緞帶、進度金線。
  截圖：執行 `spikes\shelf_preview.py` 產生 spikes/out/shelf_*.png。
- 閱讀器（app.py 的 ReaderView）還是 M0 示範版：捲頁翻頁、記住頁碼。M2 要換掉。

## 下一步：M2 閱讀器
建議結構（新檔 `notex/ui/reader.py`，取代 app.py 裡的 ReaderView）：
1. **兩種檢視疊在一起**：適合頁面大小時用 PageCurlWidget（可拖書角捲頁）；放大或選了畫筆（M3）時切到自己畫的 PageView（QPainter，可平移）。
   M3 的劃記要畫在 PageView 上，捲頁時把「頁面＋劃記」合成一張圖交給 PageCurlWidget。
2. 渲染快取：每頁以「適合畫面」解析度快取（LRU）、前後預渲染；放大時另外以 zoom × devicePixelRatio 渲染目前頁（太大就用 clip 只渲染看得到的區域）。
3. PageCurlWidget 依頁碼快取 GPU 貼圖（解決 M0 報告的 60–70 ms 卡頓）；點頁面左右邊緣翻頁；顯示卡不支援時（glFailed）退回只用 PageView。
4. 印刷頁碼：`core/pagenum.py` 處理「PDF 內建頁碼標籤」與「books.page_offset」兩種，Ctrl+G 輸入課本頁碼（含羅馬數字）跳頁。寫 pytest。
5. 左側皮革抽屜：目錄（toc）、書籤（新資料表 bookmarks，schema v2 migration）。底部頁面滑桿。
6. 記住頁碼與縮放（Library.record_reading 已支援 zoom）。開書動畫（封面從書架位置放大）。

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
- 捲頁：每次 setPages 都重新上傳兩張貼圖（含 mipmap），造成翻頁瞬間偶發 60–70 ms 的一幀。M2 要改成依頁碼快取 GPU 貼圖，預先上傳。
- 捲頁：翻到後段紙張會疊到書脊左邊（像攤開的雙頁）並略超出頁面下緣；單頁模式時考慮淡出，或做雙頁模式。
- 渲染量測用的是簡單的假教科書；請使用者提供一本真實（最好是掃描版）教科書再量一次（放到 samples\，不進 git）。
- 核心啟動時 ipykernel 會印「Kernel is running over TCP without encryption」警告：只聽 127.0.0.1 且有 HMAC，可忽略。
