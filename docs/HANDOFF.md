# 交接說明（接手的 Claude 先讀這份）

最後更新：2026-12-18，M3 大部分完成時。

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
.venv\Scripts\python spikes\annotate_preview.py    # 劃記、便利貼、截圖的截圖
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
- 測試 74 項（`pytest`），`ruff check .` 乾淨，`dist\NoteX\NoteX.exe --selftest` 通過（M2 時打包）。

- **M3 劃記大部分完成**：鉛筆盒（ui/pencil_case.py）、鋼筆／螢光筆／橡皮擦、文字方塊、可收合 LaTeX 便利貼
  （ui/notes.py、ui/annotate.py、ui/ink.py）、一鍵截圖（ui/snip.py）、自動存檔與復原重做（core/annotations.py，schema v3）。
  截圖：`spikes\annotate_preview.py`。

## 下一步：M3 收尾 → M4 計算紙
1. **插入方格紙頁**（M3 最後一項，也是最大的重構）：
   - pages 資料表已有 kind（pdf / grid）與 ord；Library.page_keys() 回傳閱讀順序。
   - 閱讀器目前把「頁序」當 PDF 頁碼（self.page、fit_images 的 key、劃記的 page_key = f"p{頁序}"）。
     要改成：閱讀器的 self.page 是「閱讀順序的索引」，另有 self.keys[i] = page_key，PDF 頁才去 RenderClient 渲染，
     grid 頁在主行程用 QPainter 畫方格（不用 PyMuPDF，符合 D2）。劃記的 page_key 已經是字串，不用改資料。
   - 新增 grid 頁的 key 建議 `g<uuid8>`，ord 用前後兩頁的中間值（REAL）避免重排。
   - 先寫測試：插入、刪除、翻頁經過 grid 頁、印刷頁碼跳頁不受影響、書籤指到 grid 頁。
2. **M4 計算紙**：右側可拖寬度的面板，用 mathx/kernel（M0 已驗證的 KernelClient）跑 SymPy，結果用 latex.py 排版；
   每格記住「在哪一頁算的」（UI_SPEC「計算紙」）。
3. 已知小問題：便利貼同側太多時還沒有疊成「+3」；文字方塊不能拖曳移動（要移動只能刪掉重寫）。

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
