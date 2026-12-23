# NoteX 架構

## 一句話
介面只管畫面；PDF 渲染與 Python 計算各在獨立行程，卡住也不會拖垮閱讀與書寫。

## 行程與執行緒

```text
NoteX.exe（主行程，Qt 主執行緒）
 ├─ 介面：書櫃、閱讀器（捲頁 GL + 劃記圖層）、計算紙、封面編輯器
 ├─ 核心服務：書庫(SQLite)、劃記儲存、渲染排程、文件服務、計算連線
 ├─ 背景執行緒 notex-render-reader：收渲染結果 → 發 Qt signal
 │
 ├─ 子行程 notex-render（multiprocessing spawn）：PyMuPDF 開檔、渲染、搜尋
 │     ↕ multiprocessing.Queue（請求／回覆 dict） + SharedMemory（畫素）
 │
 └─ 子行程 計算核心（NoteX.exe --kernel -f <conn.json>，即 ipykernel）
       ↕ Jupyter 協定（ZeroMQ，127.0.0.1）
```

規則：
- **主行程絕不直接用 PyMuPDF 開大檔或渲染**。需要 PDF 資訊（目錄、搜尋、頁碼標籤）一律經渲染行程。
  例外：匯入時取第一頁當封面、匯出 PDF，可以在背景執行緒或渲染行程做，不能在主執行緒。
- 背景執行緒不能碰 QWidget；只能發 signal 或建立 QImage。
- 計算核心的執行（KernelSession.execute 是同步的）只在 KernelWorker 的背景執行緒；主執行緒只能呼叫 interrupt()／kill()。
- 計算紙以外借用計算核心（手寫算式小窗、手寫計算板）時 cell id 以 `math_panel.FOREIGN_PREFIX`（"hw:"）開頭，MathPanel 會略過這些結果。
  計算紙按「中斷／重啟」會清掉排隊中的 hw 題目而不發 finished；手寫計算板用計時器查 `is_queued`／`running_id` 偵測並標成已取消。
- AI 呼叫與公式辨識在 `ui/tasks.py` 的一次性背景執行緒；ONNX 推論在主行程裡（不碰 PyMuPDF，所以可以），模型第一次用才載入（約 0.3 秒）。
- AI 金鑰只存在 Windows 認證管理員（keyring，服務名 "NoteX"），書庫與設定檔都沒有金鑰。

## 模組地圖

狀態：✅ 已完成並有測試　🟡 雛形　⬜ 未開始

| 路徑 | 狀態 | 內容 |
| --- | --- | --- |
| `notex/__main__.py` | ✅ | 進入點；`--kernel` 啟動計算核心、`--selftest` 自我檢查、否則開程式 |
| `notex/paths.py` | ✅ | 所有路徑（書庫、%LOCALAPPDATA%、是否打包、啟動自己的命令） |
| `notex/app.py` | ✅ | MainWindow：書櫃 ↔ 閱讀器切換、開書動畫；建立 Library、RenderClient、BookImporter |
| `notex/selftest.py` | ✅ | 不開視窗檢查渲染、LaTeX、計算核心、說明書、辨識等；打包後驗證用 |
| `notex/render/worker.py` | ✅ | 渲染行程：open / close / render / search / cancel / release，priority 排程 |
| `notex/render/fontfix.py` | ✅ | 渲染前修正 MuPDF 畫不出來的內嵌中文字型（matplotlib 圖，D52），只改記憶體 |
| `notex/render/client.py` | ✅ | RenderClient：Future + Qt signal 兩種介面 |
| `notex/ui/page_curl.py` | ✅ | PageCurlWidget：GPU 圓柱捲頁、拖曳書角、自動翻頁、書脊限制 |
| `notex/mathx/latex.py` | ✅ | LaTeX → SVG → QImage；`split_text_math` 切文字與公式 |
| `notex/mathx/kernel.py` | ✅ | KernelSession：啟動、執行、中斷、重啟；bootstrap 預載 SymPy 等 |
| `notex/mathx/kernel_entry.py` | ✅ | `--kernel` 子行程進入點 |
| `notex/core/library.py` | ✅ | 書庫：SQLite（WAL、user_version 做 schema 版本）、複製檔案、重複偵測（sha1）、改名、書櫃（新增／改名／刪除）、顏色標籤、排序（自然排序、升降冪）、進度、刪除到 trash |
| `notex/core/importer.py` | ✅ | BookImporter：背景執行緒依序匯入（複製 → 渲染行程讀頁數 → 渲染第一頁當封面）；render_page_image、save_cover |
| `notex/ui/shelf.py` | ✅ | ShelfWindow（工具列、拖放、右鍵選單、刪除確認）＋ ShelfView（QPainter 畫整面書櫃） |
| `notex/ui/chrome.py` | ✅ | MetalBar 金屬工具列、MetalButton（一般／返回箭頭／完成）、Toast 提示 |
| `notex/ui/cover_editor.py` | ✅ | 封面編輯器：第一頁／書中某頁／圖片裁切 3:4／布面燙金書皮 |
| `notex/ui/skin.py` | ✅ | 書頁後的桌面與陰影（paint_desk）、布面書皮；擬物化時代的材質：優先讀 `resources/textures/*.jpg`（CC0 照片），沒有才用 numpy 雜訊產生並快取 PNG；布面書皮、金屬列、浮雕字 |
| `notex/resources/` | ✅ | 唯讀素材：`textures/`（木紋、層板、亞麻、皮革）、`notex.ico`、`icons/notex.png`；來源與授權見 `ASSETS.md`。打包時收進 `_internal\`（`paths.resource_dir()`） |
| `tools/build_textures.py`、`tools/build_icon.py` | ✅ | 從 ambientCG 原圖產生材質；畫程式圖示（多尺寸 .ico） |
| `notex/ui/reader.py` | ✅ | ReaderWindow：捲頁檢視（PageCurlWidget）↔ 放大檢視（PageCanvas）、渲染快取與預渲染、高解析度重繪、目錄／書籤抽屜、頁面滑桿、跳頁 |
| `notex/core/pagenum.py` | ✅ | PageNumbers：頁序 ↔ 印刷頁碼（PDF 標籤或 page_offset、羅馬數字、#N） |
| `notex/core/annotations.py` | ✅ | AnnotationStore（strokes、notes 的 CRUD、每頁 revision）、UndoStack 與指令物件 |
| `notex/ui/drawer.py` | ✅ | Drawer：左側皮革抽屜（目錄、書籤、筆記、錯題本、搜尋），只顯示與發訊號 |
| `notex/ui/book_search.py` | ✅ | BookSearch：整本書搜尋，一次問渲染行程一頁，不擋翻頁 |
| `notex/ui/export.py`、`notex/render/export.py` | ✅ | 匯出含劃記的 PDF：主行程收集劃記並排版文字方塊，專用子行程寫檔 |
| `notex/core/snips.py` | ✅ | 錯題本：截圖 PNG 在書的資料夾 snips/，清單在 snips 表（schema v6） |
| `notex/core/geometry.py` | ✅ | 筆跡幾何（純函式）：圖形、局部擦除、套索命中、縮放平移 |
| `notex/core/shape_fit.py` | ✅ | 手繪圖形校正（純函式）：依弧長重新取樣，認直線、圓、橢圓、方形／長方形，誤差都除以圖形大小 |
| `notex/core/bundle.py` | ✅ | .notex 打包檔匯出／匯入（zip；匯入走 Library.restore，只收認得的檔名） |
| `notex/ui/shelf_list.py` | ✅ | ShelfList：書櫃的清單檢視 |
| `notex/ui/shelf_tags.py` | ✅ | 書本顏色標籤（D42）：五個顏色與名稱、上方的顏色篩選圓點、選單用的圓點圖示 |
| `notex/ui/ref_window.py` | ✅ | RefWindow：參考小窗（D43）；浮動或停靠在書頁下方（reader.vsplit），自己換頁（頁碼、目錄）、縮放、整頁、回到這頁，拖動平移、Ctrl＋滾輪縮放 |
| `notex/translate.py` | ✅ | 選字翻譯（D39）：Google 翻譯免金鑰端點、解析回覆（譯文、單字的詞性與音標）、劍橋字典網址 |
| `notex/ui/text_select.py`、`notex/ui/translate_popup.py` | ✅ | 選字工具（字的位置來自渲染行程 `words`；字以外的地方拉框）與翻譯小窗 |
| `notex/inkocr.py`、`notex/resources/ocr/winink.ps1` | ✅ | 手寫轉文字（D45）：PowerShell 跑 Windows InkAnalyzer，筆畫座標 → 一行一行的詞（多個候選）；find（每個候選都比對、同一行跨詞）、as_text、筆跡指紋 |
| `notex/ui/ink_index.py` | ✅ | InkIndex：手寫索引，背景認有變動的頁、存書庫 ink_text（schema v11），搜尋用 |
| `notex/ui/find_bar.py` | ✅ | FindBar／PageFinder：在此頁搜尋（Ctrl+F），內文＋手寫＋文字方塊，上一個／下一個，改找整本書 |
| `notex/ocr.py`、`notex/resources/ocr/winocr.ps1` | ✅ | 框選圖片的文字辨識（D40、D41）：PowerShell 跑 Windows 內建 Windows.Media.Ocr，逐字合併中日韓與英文結果、直的框轉 90 度、語言包檢查 |
| `notex/ui/settings.py` | ✅ | 設定視窗（D38）：外觀、語言、打字字型（匯入字型檔）、Python 套件資料夾與 pip 安裝、核心啟動程式碼 |
| `notex/prefs.py` | ✅ | 這台電腦的偏好設定（%LOCALAPPDATA%\NoteX\prefs.json）：主題、語言、字型、啟動程式碼；子行程也讀它 |
| `notex/i18n.py`、`notex/resources/locale/en/*.json` | ✅ | 介面語言：`tr("中文原文")` 查英文翻譯，原文就是鍵；tests/test_i18n.py 檢查每個 tr 都有翻譯；install_qt_translations 裝 Qt 自己的中文（是／否、取消）；spikes/i18n_sweep.py 掃實際畫面 |
| `notex/ui/lasso.py` | ✅ | Lasso：選取狀態、移動、縮放、刪除（由 Annotator 轉交事件） |
| `notex/ui/links.py` | ✅ | LinkLayer：書頁連結的命中、停留預覽、點擊；外部網址只收 http／https／mailto 且先詢問 |
| `notex/ui/tint.py` | ✅ | 紙張顏色（米白、護眼綠、夜間）與夜間筆跡換色 |
| `notex/ui/style.py` | ✅ | 現代介面色票：淺色／深色 token、跟著 Windows 切換、`style.sheet`（@token 樣式表）、`style.c`（畫圖取色） |
| `notex/ui/icons.py` | ✅ | Lucide SVG 線條圖示（resources/icons/tools），換色、快取成 QPixmap |
| `notex/ui/theme.py` | ✅ | 依 style.py 設調色盤、字型與全域樣式表（對話框、按鈕、選單、捲軸） |
| `notex/ui/annotate.py` | ✅ | Annotator：工具的滑鼠互動、便利貼標籤停留展開與釘選、捲頁合成圖、截圖加劃記 |
| `notex/ui/ink.py` | ✅ | 劃記畫法（筆跡平滑、螢光筆 Multiply、便利貼標籤排列）與「文字＋LaTeX」排版 layout_rich |
| `notex/ui/notes.py` | ✅ | NoteCard（展開的便利貼，含手寫）、NoteEditor（原始碼＋手寫板 InkPad＋即時預覽） |
| `notex/ui/pencil_case.py` | ✅ | 鉛筆盒：工具畫成實物、顏色圓點 |
| `notex/ui/snip.py` | ✅ | 截圖拖框遮罩 |
| `notex/core/cells.py` | ✅ | CellStore：計算紙儲存格的 CRUD、插入順序；save_result（換書後補存結果） |
| `notex/mathx/worker.py` | ✅ | KernelWorker：背景執行緒＋排隊（世代編號）、中斷、強制重啟、關閉 |
| `notex/ui/math_panel.py` | ✅ | MathPanel：便條本面板，格子增刪、執行、存檔、核心狀態 |
| `notex/ui/math_cells.py` | ✅ | CellWidget（一格）、OutputView（文字／數學式／圖表／錯誤） |
| `notex/ui/code_edit.py` | ✅ | CodeEdit：自動長高、Python 上色、縮排 |
| `notex/ui/tasks.py` | ✅ | BackgroundTask／run_in_background：一次性背景工作（AI 串流、公式辨識），結果用 signal 回主執行緒，可取消 |
| `notex/ai/providers.py` | ✅ | 內建 AI 服務層：AiConfig（存在書庫設定 "ai"，不含金鑰）、keyring 金鑰、stream_chat（Claude／Gemini／Ollama 統一介面）、錯誤翻成中文 AiError |
| `notex/ui/ai_settings.py` | ✅ | AI 設定對話框：選服務、貼金鑰、列出模型、測試連線（測試時金鑰不存檔） |
| `notex/ui/ai_panel.py` | ✅ | AiPanel：右側問答面板（泡泡、串流、附圖、回答貼到書頁／存成便利貼）；對話只在記憶體 |
| `notex/mathx/formula_ocr.py` | ✅ | 離線公式辨識：Pix2Text-MFR ONNX（encoder＋decoder）、beam search、自寫 byte-level BPE 解碼、候選重排與常見認錯改寫（REWRITES） |
| `notex/mathx/ocr_memory.py` | ✅ | 辨識記住使用者的修正（D36）：同一種錯改兩次以上就自動改、同一份筆跡再認一次用上次的答案；存書庫 `ocr_memory` 表 |
| `notex/mathx/hw_compute.py` | ✅ | 在計算核心裡執行：LaTeX 正規化 → parse_latex → 求值或解方程，輸出 JSON（MARKER 開頭）給主程式 |
| `notex/mathx/solver.py` | ✅ | 解方程式：公式解＋實數線數值掃描對帳、三角通解、聯立的數值解（D51） |
| `notex/mathx/reading.py` | ✅ | parse_latex 讀錯的寫法先改寫：帶分數、角度、組合、\log、高階微分、拉氏轉換；擋掉不認識的指令 |
| `notex/mathx/ode.py` | ✅ | 常微分方程（可加初始條件）→ dsolve |
| `notex/mathx/logic.py` | ✅ | 命題真假：自己切 ∀∃、連接詞、關係符號，運算式交給 parse_latex；化簡 → solveset → 代值抽樣，回傳 T／F（確定或「大概」）與反例 |
| `notex/ui/hw_panel.py` | ✅ | HandwritingPanel：右側手寫計算板（方格紙 WritingPad、按「辨識」或＝／解才辨識、結果卡片、取消偵測）；紀錄依書存在設定 `hw_history:<book_id>` |
| `notex/ui/formula_dialog.py` | ✅ | 辨識確認小窗：候選、可改 LaTeX、即時預覽、＝／解（借用 KernelWorker，cell id 以 "hw:" 開頭）、用 AI 再認一次 |
| `models/<名稱>/` | 不進 git | 公式辨識模型（約 120 MB），用 formula_ocr.MODEL_NAMES 第一個有的：`notex-mfr`（自己微調，`training\`）→ `pix2text-mfr-1.5`（`tools/fetch_models.py` 依固定版本下載並驗 SHA-256）→ `pix2text-mfr`；打包只收第一個有的 |
| `training/` | 只在開發機 | 微調公式辨識模型（另一個環境 .venv-train，PyTorch 顯示卡版）：ONNX→PyTorch、MathWriting 整理、訓練、匯出 ONNX；見 training/README.md |
| `tools/ocr_eval.py` | 開發工具 | 公式辨識評分：模擬手寫的易錯符號、MathWriting test、印刷公式，比較模型 |
| `notex/guide.py` | ✅ | 使用說明書：guide_path（跟著介面語言）、GuideOpener（匯入書櫃、匯入好就打開）、first_run（第一次啟動放上書櫃，書庫設定 guide_added） |
| `notex/resources/guide/` | ✅ 產生的 | guide_zh_TW.pdf、guide_en.pdf（tools/build_guide.py 產生，進 git，打包收進 `_internal\guide\`） |
| `tools/build_guide.py`、`guide_shots.py`、`guide_text.py` | 開發工具 | 產生說明書與安裝檔的圖：guide_shots 用假課本實際開 NoteX 截圖（子行程，NOTEX_LANG／NOTEX_THEME 指定），guide_text 是文字，build_guide 用 QPdfWriter 排版並畫 packaging/art |
| `packaging/notex.iss`、`ChineseTraditional.isl`、`art/` | 安裝檔 | Inno Setup 6 腳本（三頁流程、輪播的 Pascal 程式、/DTEST 測試版）、繁中訊息、安裝畫面的圖（產生的，進 git） |

## 資料

### 資料夾
```text
文件\NoteX 書櫃\            （預設；NOTEX_DATA_DIR 可覆寫）
  library.db                SQLite（WAL 模式）
  books\<uuid>\
    original.pdf            匯入時複製的原檔（EPUB 是 original.epub），之後不再改寫
    cover.png               目前封面（不論種類都畫成這張）
    thumbs\                 縮圖快取，可刪除重建（M2）
  trash\<時間>_<uuid>\       刪除的書搬到這裡（含 title.txt），不永久刪除
%LOCALAPPDATA%\NoteX\
  kernels\notex-python\kernel.json
  selftest.json
  skin\                     程式產生的材質 PNG 快取（可刪除，會重建）
```

### 資料表（M1、M3、M4 實作時照這個建，改了要同步更新本檔）

| 資料表 | 主要欄位 | 說明 |
| --- | --- | --- |
| books | id、title、author、shelf、file_name、sha1、page_count、status（importing/ready/error）、error、added_at、last_opened_at、last_page_key、zoom、progress、page_offset、cover_kind、cover_meta、cover_rev、color | **已實作（schema v1，見 notex/core/library.py；color 是 v10 的顏色標籤）**。page_offset：PDF 沒有頁碼標籤時，印刷頁碼 = 實體頁序 + 1 − page_offset |
| pages | book_id、page_key、ord（REAL，方便插入）、kind（pdf / grid / blank）、source_page、ext_right、ext_bottom（頁邊延伸，schema v7） | **已實作**。閱讀順序；插入的方格紙頁也是一頁。page_key 是固定字串（原書頁用 `p<index>`，插入頁用 uuid），插頁後舊劃記不會錯位 |
| strokes | id、page_key、tool、color、width、points（blob）、bbox、created_at | points = 每點 (x, y, pressure) 的 float32 little-endian；座標是 PDF 頁面單位（point） |
| notes | id、page_key、kind（sticky / textbox）、x、y、w、body、color、edge、pinned、ink | body 是含 LaTeX 的原始文字，標題取第一行；edge = 標籤貼在哪一側頁緣；ink（schema v8）＝便利貼手寫 JSON，卡片像素座標（見 ui/notes.py） |
| bookmarks | book_id、page_key、title、created_at | **已實作（schema v2）**。title 預設「第 237 頁」 |
| snips | id、book_id、page_key、rect、image（blob）、created_at | 錯題本（v1） |
| cells | id、book_id、page_key、ord、kind（python / latex）、source、output（json）、status | **已實作（schema v4）**。計算紙 |
| snips | id、book_id、page_key、title、done、created_at | **已實作（schema v6）**。錯題本；圖檔在書的資料夾 snips/<id>.png |
| settings | key、value（JSON） | **已實作（schema v5）**。介面設定：math_open、math_width、math_paper |
| shelves | name、created_at | **已實作（schema v10，D42）**。使用者建的書櫃（可以是空的）；預設書櫃「我的書櫃」不在表裡 |
| ink_text | book_id、page_key、sig、words（JSON）、updated_at | **已實作（schema v11，D45）**。每頁鋼筆手寫認出來的詞（候選字＋外框＋行），sig 是筆跡指紋；搜尋手寫用。刪書、刪插入頁、打包還原都跟著 |
| ocr_memory | created_at、vector（float16 特徵）、top（模型原本第一名）、tex（使用者最後用的）、png、ink（筆跡 JSON） | **已實作（schema v9，D36）**。辨識修正的記憶，最多 1000 筆；設定 ocr_learn=false 時不記 |

## 座標慣例
- 劃記、便利貼、截圖範圍一律存 **PDF 頁面座標**（單位 point = 1/72 英吋，原點左上，y 向下；PyMuPDF 的慣例），跟縮放無關。
- 畫面座標 = 頁面座標 × 縮放 × devicePixelRatio，轉換集中在閱讀器（M2），不要散落各處。
- PageCurlWidget 內部用「頁面在視窗中的像素」，它只是動畫元件，不知道 PDF 座標。
- 閱讀器的 zoom = 每個 PDF point 幾個邏輯像素；PageCanvas.page_rect() 是頁面在畫布上的位置，
  所以 頁面座標 → 畫布座標 = page_rect().topLeft() + 頁面座標 × zoom（M3 劃記用這條）。
- 書庫存的縮放（books.zoom）是「相對適合寬度」的倍數；0 表示適合頁面（捲頁檢視）。
- 介面顯示的百分比：100% = 實際大小（96 DPI），即 zoom × 72 / 96。
- 劃記一律存 PDF point（頁面左上為原點）。ink.py 的函式收 origin（頁面左上角像素位置）與 zoom（每 point 幾像素），
  同一套畫在 PageCanvas（螢幕）、捲頁合成圖（zoom = 貼圖的 scale）、截圖（zoom = 截圖 scale、origin 為負的 clip 左上）。
- 閱讀器的 self.page 是「閱讀順序」的索引（self.pages = Library.pages()），不是 PDF 頁序。
  原書頁 page_key = 'p<PDF 頁序>'、插入的方格紙頁 = 'g<uuid>'；劃記、書籤、last_page_key 都存 page_key，
  所以插入或刪除頁面不必改任何資料。依索引的快取（fit_images、合成圖）在 _pages_changed() 一律作廢。
- ReaderWindow.view_geometry() 給出頁面在 self.views 上的 origin 與 zoom（捲頁或放大檢視都適用），便利貼卡片與截圖都靠它換算。

## 測試
- `tests/`：pytest，無視窗（conftest 設 QT_QPA_PLATFORM=offscreen）。
- `spikes/`：需要真視窗或量測的腳本，輸出放 spikes/out/（不進 git）。
- 打包驗證：`dist\NoteX\NoteX.exe --selftest`。
