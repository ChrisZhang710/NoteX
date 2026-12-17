# 交接說明（接手的 Claude 先讀這份）

最後更新：2026-12-18，M0 完成時。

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
```
- venv 是 Python 3.12（`py -3.12 -m venv .venv`），不要用機器預設的 3.15。
- 套件版本鎖在 `requirements.lock.txt`；重建：`.venv\Scripts\pip install -r requirements.lock.txt`。
- 在 Git Bash 裡跑 Python 要加 `PYTHONIOENCODING=utf-8`，否則印中文會因 cp950 編碼報錯。

## 現況
- M0 技術驗證完成，四項風險都排除（數字見 M0_REPORT.md）。
- 已完成且有測試的模組：渲染行程（render/）、捲頁元件（ui/page_curl.py）、LaTeX 排版（mathx/latex.py）、計算核心（mathx/kernel.py）。
- `notex/app.py` 目前只是示範閱讀器，M1 會整個換掉。

## 下一步：M1 書櫃
依序：
1. `notex/core/library.py`：照 ARCHITECTURE.md 的 books / pages 資料表建 SQLite（WAL）；`import_book(path)` 複製檔案到 `books\<uuid>\original.pdf`、建立 pages、產生封面（第一頁，經渲染行程或背景執行緒，不要在主執行緒）。寫 pytest。
2. `notex/ui/skin.py`：用 QPainter + 雜訊程式產生木紋、亞麻、皮革材質，快取成 PNG 到 %LOCALAPPDATA%\NoteX\skin\。
3. `notex/ui/shelf.py`：木書架畫面、書本（封面 + 投影 + 書脊進度）、拖放匯入、編輯模式（抖動 + 刪除徽章）、右鍵選單。
4. `notex/ui/cover_editor.py`：選圖片裁切 3:4、指定書中某頁、產生布面燙金書皮。
5. 改 `notex/app.py`：開書櫃 → 點書開 M0 示範閱讀器（M2 再換成正式閱讀器）。
6. **做完先給使用者看書櫃畫面確認擬物化質感**，再進 M2。

## 慣例
- 程式碼識別字用英文；註解、文件、介面文字用繁體中文。
- 新模組開頭的 docstring 要寫：這個模組做什麼、和誰互動、已知限制。
- 介面元件不直接碰資料庫：經 core/ 的服務。
- 每個里程碑結束：更新 ROADMAP 勾選、本檔「現況／下一步」、必要時 ARCHITECTURE 與 DECISIONS，並 commit。
- 新增依賴：裝進 .venv、加到 pyproject.toml、重新 `pip freeze > requirements.lock.txt`，打包有資料檔的套件要加進 packaging/notex.spec 的 collect_all 清單。

## 已知問題／待辦
- 捲頁：每次 setPages 都重新上傳兩張貼圖（含 mipmap），造成翻頁瞬間偶發 60–70 ms 的一幀。M2 要改成依頁碼快取 GPU 貼圖，預先上傳。
- 捲頁：翻到後段紙張會疊到書脊左邊（像攤開的雙頁）並略超出頁面下緣；單頁模式時考慮淡出，或做雙頁模式。
- 渲染量測用的是簡單的假教科書；請使用者提供一本真實（最好是掃描版）教科書再量一次（放到 samples\，不進 git）。
- 核心啟動時 ipykernel 會印「Kernel is running over TCP without encryption」警告：只聽 127.0.0.1 且有 HMAC，可忽略。
