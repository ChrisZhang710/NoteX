# 決策紀錄

每條：日期、決定、原因、被否決的選項。推翻舊決定時不要刪，新增一條並註明取代哪條。

## D1 2026-12-18 語言與框架：Python 3.12 + PySide6 + PyMuPDF
- 原因：計算紙要跑 Python，不論用什麼語言都得附 Python + SymPy 環境（約 150 MB），C++／Rust 的體積優勢只剩 50–100 MB，開發時間卻多 1.5–3 倍。PDF 渲染與捲頁動畫在 C 函式庫與 GPU 上執行，Python 不是瓶頸（M0 實測捲頁 177 fps）。
- 否決：C++/Qt（約 2.5 倍時間）、Rust egui（擬物化材質難做）、Tauri + PDF.js（不是原生介面、大型掃描書較慢）。
- Python 用 3.12 而不是機器上預設的 3.15：3.15 太新，PySide6 等套件不一定有對應版本。

## D2 2026-12-18 渲染放在獨立行程（multiprocessing），用共享記憶體回傳畫素
- 原因：PyMuPDF 不保證多執行緒安全且渲染時佔住 GIL。M0 實測：主執行緒渲染讓 10 ms 計時器最長延遲到 29.7 ms；改用渲染行程後最長 12.3 ms（測試書頁面簡單，真實教科書差距更大）。
- 細節：Windows 上共享記憶體在最後一個 handle 關閉時消失，所以 worker 握著直到主行程送 release。

## D3 2026-12-18 計算核心：ipykernel + jupyter_client，同一支 EXE 加 --kernel 啟動
- 原因：Jupyter 協定現成支援中斷（保留變數）、重啟、富文字輸出（text/latex、image/png）。PyInstaller 打包後沒有獨立 python.exe，所以讓 NoteX.exe 自己扮演核心。
- kernel spec 在執行時寫到 `%LOCALAPPDATA%\NoteX\kernels\notex-python\kernel.json`。
- 核心走 TCP 127.0.0.1（只聽本機），訊息有 HMAC 簽章；啟動時那行「without encryption」警告可忽略。

## D4 2026-12-18 LaTeX 排版：ziamath（關閉 svg2）→ QSvgRenderer
- 原因：純 Python、不需安裝 TeX、不需 QtWebEngine（省約 150 MB）。M0 實測工程數學常見語法（分數、積分、極限、bmatrix、pmatrix、vmatrix、cases、aligned、偏微分、向量）與 SymPy 輸出全部能排。
- 陷阱：ziamath 預設輸出 `<symbol>` + `<use>`，Qt 的 SVG Tiny 渲染器不認得，只畫出分數線。必須 `ziamath.config.svg2 = False`（已在 notex/mathx/latex.py 設定）。
- 中文字不交給 ziamath：便利貼的「文字夾公式」由 Qt 排文字、ziamath 只排公式（split_text_math）。
- 備案：若遇到排不出的語法太多，改 QtWebEngine + KaTeX。

## D5 2026-12-18 捲頁動畫：QOpenGLWidget + GLSL 3.3 圓柱捲頁
- 原因：GPU 做頂點位移，128×128 網格在 RTX 5070 Ti 上 177 fps（180 Hz 螢幕，被垂直同步上限卡住），中位數每幀 5.6 ms。
- 陷阱：PySide6 6.12 的 `QOpenGLShaderProgram.setUniformValue` 不接受字串名稱，而且 `(int, float)` 會選錯多載，float uniform 永遠是 0。一律先 `uniformLocation` 查位置，float 用 `glUniform1f`（已封裝成 `PageCurlWidget._set`）。
- 顯示卡不支援時 widget 會發 `glFailed`，閱讀器要退回 2D 動畫（M2 實作）。
- 陷阱：QOpenGLWidget 換父視窗（例如拖出、停靠面板重排）或關閉時，GL context 會被銷毀重建；若貼圖、VAO、shader 還留著，關閉時印「QOpenGLTexturePrivate::destroy() called without a current context」，換父視窗時甚至會當掉（實測 Segmentation fault）。已在 `initializeGL` 接 `context().aboutToBeDestroyed` → `_release_gl()` 主動釋放；之後新增任何 GPU 資源都要在那裡一起釋放。

## D6 2026-12-18 打包：PyInstaller onedir（取代工前報告寫的 Nuitka）
- 原因：PyInstaller 對 PySide6 + scipy + sympy 的支援成熟、建置幾分鐘就好；Nuitka 編譯這些套件要數十分鐘，啟動速度的好處不大。
- 設定：packaging/notex.spec，排除 WebEngine 等用不到的 Qt 模組。安裝檔（Inno Setup）在 M5 做。
- 陷阱：進入點必須是 packaging/launch.py（絕對 import）；計算核心用的 sympy/scipy 等要在 spec 明確 collect_submodules，否則打包後核心 ModuleNotFoundError。

## D7 2026-12-18 Git：NoteX 是獨立的 repo
- 使用者家目錄 C:\Users\0710r 本身是一個大 git repo；NoteX 在 Desktop\NoteX 另外 `git init`，自成一個 repo，方便交接與日後推到 GitHub。

## D9 2026-12-18 書櫃整面自己畫（不用一本書一個 QWidget）
- ShelfView 用 QPainter 畫背板、層板、書本，滑鼠命中自己算。抖動動畫、抬起、陰影都容易做，也不會有幾百個子元件。
- 封面一律存成 books/<id>/cover.png；cover_kind／cover_meta 只用來重新編輯。cover_rev 遞增讓書櫃的縮圖快取失效。
- 刪除書本＝搬到書庫的 trash/ 資料夾（附 title.txt），不永久刪除。

## D10 2026-12-18 PySide6／Qt 陷阱（M1 踩到的）
- `QPen(color, width, cap=...)` 不接受關鍵字參數，會在 paintEvent 裡丟例外（畫面整個不見）。用 `pen.setCapStyle()`。
- 測試時如果先建立了 QCoreApplication，之後建 QWidget 會讓 Python 直接結束、pytest 沒有摘要。tests/conftest.py 一開始就建 QApplication。
- `QT_QPA_PLATFORM=offscreen` 在 Windows 上沒有字型（文字畫成方塊）。看外觀要用真視窗（spikes/shelf_preview.py）。
- 背景執行緒等 Future 後發 signal 回主執行緒是安全的（queued connection）；但對話框關掉後 emit 會丟 RuntimeError，要接住。
- `QTimer.singleShot(ms, context, fn)` 帶 context：物件被刪除時計時器自動作廢。
- 閱讀器要先顯示（setCurrentWidget）再開書，否則依元件大小算的渲染解析度是錯的、字會糊。
- Python 這邊還拿著、但 C++ 物件已隨父元件刪掉的參考（例如類別變數記住的 Toast）一碰就 RuntimeError。
  用 `shiboken6.isValid(obj)` 先確認（chrome.Toast）。
- 單擊與雙擊做不同事時（便利貼標籤：單擊釘選、雙擊編輯），單擊要延到 `QApplication.doubleClickInterval()` 之後才生效，
  否則雙擊會先觸發一次單擊。

## D11 2026-12-18 靜態檢查：ruff
- `.venv\Scripts\ruff check .`（設定在 pyproject.toml：F、E9、B、PLE）。每個階段結束跑一次，抓未使用／未定義名稱等小錯。

## D12 2026-12-18 閱讀器用兩種檢視疊在一起
- 適合頁面時用 PageCurlWidget（GPU 捲頁）；放大時用 QScrollArea + PageCanvas（QPainter）。縮小到適合頁面以下自動回捲頁檢視。
- 原因：捲頁需要整頁貼圖；放大時要平移、要局部高解析度重繪，M3 還要在上面畫劃記，用 QPainter 比較單純。
- M3 起：捲頁時把「頁面＋劃記」合成一張圖交給 PageCurlWidget（setPages 的 key 要把劃記版本算進去，否則會用到舊貼圖）。
- 顯示卡不支援 OpenGL 3.3 時（glFailed）只用 PageCanvas，翻頁沒有動畫。

## D13 2026-12-18 量測的陷阱
- 捲頁幀率只量動畫中的幀；grabFramebuffer 會自己呼叫 paintGL 而且很慢，截圖前後兩幀要排除（spikes/curl_benchmark.py）。

## D14 2026-12-18 劃記的存法與畫法
- 每一筆、每次編輯都立刻寫進 SQLite（自動存檔），沒有「儲存」按鈕；復原堆疊只在記憶體（關書清空）。
- 便利貼「釘選」只是顯示狀態：存進資料庫但不進復原堆疊（不然 Ctrl+Z 會先把釘選切回來，很怪）。
- 捲頁檢視不能即時畫（OpenGL 貼圖），所以把「頁面＋劃記」合成一張 QImage 交給 PageCurlWidget；
  setPages 的 key 含 AnnotationStore.revision(page)，劃記一改就換貼圖。
- 選了鋼筆等工具時一律用 PageCanvas（即使是適合頁面大小），避免拖曳被捲頁元件當成翻頁。
- 便利貼編輯用對話框（NoteEditor）而不是在頁面上直接打字：LaTeX 預覽、顏色、刪除都放得下，實作也單純。
- 截圖疊上筆跡與文字方塊、不疊便利貼標籤（標籤是介面，不是內容）。

## D8 2026-12-18 使用者已確認的預設值
- 使用者回覆「其他應該就沒太大問題」，工前報告最後的待確認事項採建議值：匯入時複製原檔到書庫、支援 PDF 與 EPUB（MuPDF 本來就支援）、附 SciPy、LaTeX 只做數學式預覽（不編譯完整文件）、程式名稱 NoteX。
- 以電腦（滑鼠、鍵盤、觸控板）為主，觸控筆支援放 v1。
- 問 AI：MVP 只做截圖複製到剪貼簿；內建 AI 面板放 v1（是否要做，到時再問使用者）。

## D15 2026-12-18 計算紙
- 整個程式共用一個計算核心（KernelWorker），換書不重啟：變數還在，算到一半換書結果也會補寫回原本那格。
- 「重啟」是直接殺掉核心行程再開，不是送中斷：使用者的 `except:` 可能把 KeyboardInterrupt 吃掉。
- `input()` 停用（allow_stdin=False）：沒有介面可以回答，開著會讓核心永遠等下去。
- 陷阱：元件還沒有父元件時呼叫 `setVisible(True)`／`show()`，會變成獨立視窗閃一下並搶走主視窗焦點
  （tests/test_math_panel.py 的 test_adding_cells_opens_no_stray_window 會抓）。`hide()` 沒有這個問題。
- 陷阱：QPlainTextEdit 游標已經在最底時的方向鍵、Esc 會往上傳給父元件。面板要自己吃掉（MathPanel.keyPressEvent），
  否則在格子裡按 Esc 會關書。
- 測試快捷鍵時視窗必須是啟用中的（QTest.qWaitForWindowActive），否則 QShortcut 不會觸發，「不會誤觸」的測試會假通過。
- 測試中意外打開的對話框由 conftest 直接判失敗，不會卡住整個測試。

## D16 2026-12-18 紙張顏色在最後一步才染
- 渲染行程給的頁面圖永遠是原色；畫到畫面（PageCanvas）或合成捲頁圖（composite）時才染色。切換不必重新渲染，截圖與匯出也不受影響。
- 夜間是整張反相，所以筆跡要先用 tint.ink_color 換色，反相後才會是同色相的亮色。便利貼標籤、搜尋標記是介面，染色之後才畫。
- 捲頁貼圖的 key（_curl_key）與合成圖的 key 要包含所有看得到的東西：劃記版本、紙色、搜尋標記。漏了就會看到舊圖。

## D17 2026-12-18 搜尋一頁一頁問渲染行程
- 渲染行程會先做完所有非渲染請求，整本書一次送出去會讓翻頁的圖等到搜尋結束，所以 BookSearch 收到一頁的結果才問下一頁。
- 陷阱：PyMuPDF 的 TextPage 只握 page 的弱參考，page 要另外留著變數，否則 ReferenceError。

## D18 2026-12-18 刪除的書可以整本還原
- 刪除時把這本書在資料庫裡的所有列存成 trash/<資料夾>/notex-data.json；Library.restore 放回去。新增「跟著書走」的資料表時，
  要加進 Library._BOOK_TABLES，否則還原會漏。

## D19 2026-12-18 匯出 PDF 用專用子行程
- 不借用渲染行程：大書存檔要好幾秒，會擋住翻頁。先寫 .part 再換名，失敗不會毀掉既有檔案。
- 座標陷阱：我們存的是「看到的」座標；旋轉過的頁（page.rotation ≠ 0）寫註解前要乘 derotation_matrix，圖片還要 rotate=page.rotation，
  否則會上下顛倒（第一版就錯在這裡，測試有涵蓋）。
- 插入方格紙後，原 PDF 的頁碼規則會整個錯位，所以改成每頁各寫一條標籤。

## D20 2026-12-18 打包檔＝移除的書的格式
- .notex 就是 trash 裡那種資料夾壓成 zip，匯入走 Library.restore，所以新增資料表時不用另外改打包程式。
- 打包檔可能是別人給的：只解開白名單檔名、檢查會變成路徑的欄位（書 id、file_name、截圖 id）、原檔雜湊要相符、
  每一列的 book_id 強制改成這本書。計算紙的程式碼匯入後只顯示，要使用者自己按執行。
- 匯出時清掉 source_path（含使用者名稱）。

## D21 2026-12-18 貼到書頁的圖表是 kind="image" 的 Note
- body 是 base64 PNG。`Note.on_page` 表示直接畫在頁面上的東西（文字方塊、圖片）；列清單、搜尋要用 `notes(images=False)`，不然會把大圖全讀進來。
- 便利貼太多時的「+N」也是 Note（kind="more"），但只在 ink.sticky_tabs 裡臨時產生，不會存檔。

## D22 2026-12-18 頁邊延伸只往右、往下
- 原書內容永遠在左上角，所以劃記、連結、搜尋的座標都不用換算；page_size_pt() 回傳含延伸的大小，渲染好的圖由 ReaderWindow._extended 補方格紙底。
- 所有頁面渲染都走 ReaderWindow._render（會把 clip 限制在原書範圍內），不要再直接呼叫 client.render。
- 陷阱：PyMuPDF 的 insert_image、draw_* 在「旋轉過且裁切過」（或原點不是 0）的頁面會畫在錯的位置；註解不會。
  寫進頁面內容前要暫時 set_rotation(0)，見 render/export.py 的 _upright。
- 捲頁時目前頁與下一頁長寬比不同，下一頁會置中補底色（page_curl.fit_into），不再被拉變形。

## D23 2026-12-18 手寫辨識用專門的離線模型，大語言模型只當備援
- 使用者問「一定要大語言模型嗎」：數學運算交給 SymPy（確定、不會算錯）；辨識用 Pix2Text-MFR（MIT，TrOCR 架構，ONNX 共 118 MB）。
  考慮過 TexTeller（1.2 GB 太大）、MyScript iink（商業授權、C#/C++）、只用雲端 AI（要網路與金鑰）。使用者選擇「內建在安裝檔」。
- 推論自己寫（formula_ocr.py）：沒有 KV cache，每步重跑 decoder，對 256 token 內的算式夠快；tokenizers 1.0 沒有 decode，所以自寫 byte-level BPE 解碼。
- 手寫圖要補成正方形（模型輸入 384×384，直接拉伸會變形）並加一個「加粗」版本一起 beam search，合併後重排：
  罕見指令（\varsigma 之類）與 `_{+` 這類下標扣分。滑鼠寫的字第一個猜測常錯，所以 UI 一定給前 3 個候選和可改的 LaTeX。
- 陷阱：測試用圖如果用 QSvgRenderer 在 offscreen 平台畫，字會是空的；要用 app 自己的 render_latex。

## D24 2026-12-18 內建 AI：三家可選、金鑰存在認證管理員
- 使用者要「開放選擇 Claude、Gemini 或 Llama」。Llama 走本機 Ollama（免金鑰，`ollama pull llama3.2-vision`）。
- Claude 預設 claude-opus-5-5，開啟伺服器端備援（`server-side-fallback-2026-07-01` beta、`fallbacks="default"`），檢查 stop_reason（refusal、max_tokens）。
- 金鑰用 keyring 存 Windows 認證管理員；設定對話框的「測試連線」用 key_override，不會在按儲存前就存下金鑰。
- 對話不寫進書庫（換書、清除就沒了），避免書的內容被存到別處；送出的圖最長邊縮到 1600 px。
- 陷阱：BackgroundTask 一建立就開執行緒的話，很快的工作會在呼叫端接好 signal 前結束、結果漏接；所以 start() 延到下一輪事件迴圈。

## D25 2026-12-18 打包後的計算核心要自備標準輸出入
- 使用者回報：從開始功能表開的 NoteX，計算核心一啟動就 `OSError: [Errno 22] Invalid argument`（ipykernel init_io 的 sys.stderr.flush()）。
  視窗程式沒有主控台，--kernel 子行程繼承到無效的 handle。在終端機裡跑 `NoteX.exe --selftest` 會有正常的 handle，所以之前的自檢沒抓到。
- 修法兩邊都做：KernelSession.start 在打包後給子行程 DEVNULL；kernel_entry.ensure_std_streams 把不能用的串流換成 os.devnull。
- 驗證方式改成 `Start-Process NoteX.exe --selftest -Wait`（ShellExecute，不繼承 handle，和雙擊一樣）。

## D26 2026-12-18 手寫計算板：右側常駐方格紙，不跳確認小窗
- 使用者：「希望右邊有一塊可以手寫式子，寫完按解就解出，方便快速大量計算；圈選有點慢」。圈選功能保留。
- 做成第三個右側面板（和計算紙、問 AI 並排），不放進計算紙：計算紙是打字的，板子要大、要一直在。
- 快的關鍵：送出後板子馬上清空（Ctrl+Z 拿得回來），計算在核心排隊；
  （原本停筆 0.6 秒就自動辨識，2026-12-18 拿掉，見 D31）
  結果卡片上保留其他候選，認錯了點一下重算，不用重寫。
- 紀錄依書存在 settings（不另開資料表）；筆跡只在記憶體，「改」只對這次開書算的題目放得回筆跡。
- 陷阱：板子是自訂元件，閱讀器的單鍵快捷鍵（P、N…）與 Ctrl+Z 會搶走按鍵；用 ShortcutOverride 攔下。
  從版面拿掉的元件要先 setParent(None) 再 deleteLater，否則刪掉之前還會畫在原位（截圖時看到殘影）。

## D27 2026-12-18 命題真假判定：自己寫邏輯層，原子交給 SymPy
- 使用者：「有些真值問題希望也可以回傳 T F」（例：∀x(x∈R, x×0=0) 原本顯示「看不懂這個式子」）。
- parse_latex 不認識 ∀ ∃ ∈ 與連接詞，所以 `mathx/logic.py` 自己切最外層的連接詞、量詞、關係符號，
  兩邊的運算式才給 parse_latex。量詞範圍延伸到最後；括號裡「x∈R, P」的 x∈R 當作定義域。
- 判定順序：帶定義域假設 simplify（恆等式、n² 是整數）→ solveset 求滿足的集合再看補集是否為空 →
  在定義域裡代值。代值找到反例／例子是確定的；只靠「代了 N 個值都成立」標成「大概是 T」，不假裝證明了。
  巢狀量詞（∀x∃y）外層代值；結果一致時再把外層變數當符號判一次，得到同樣的確定結果就升級成確定。
- 沒被量詞綁住的變數當作任意實數（畫面會寫出來）。ℕ 從 1 開始（台灣課本多數的寫法）。
- auto 模式：有 ∀∃∈∧∨¬⇒⇔ 走真假；不含變數的等式、不等式也回 T／F；一個變數的不等式改成解出範圍。
- 已知限制：ℕ 從 0 開始的課本要自己改寫；∀a,b |a+b|≤|a|+|b| 這類需要分情況的不等式只能「大概是 T」。

## D28 2026-12-18 形狀校正：放開筆就校正、開關在鉛筆盒、可以一步還原
- 使用者要「直線、圓形、橢圓、方形長方形校正，各自可以開關，一鍵全開或全關」。
- 放開筆立刻校正（不用按住停一下）：開關由使用者自己開，比「停頓才校正」好懂；Ctrl+Z 拆成兩步，
  第一次只拿掉校正（AddStroke 之後再 EditItems 換成標準圖形），不想要校正的那一筆按一次就回到手繪。
- 寫字會被誤判（o 變圓、l 變直線）：螢幕上小於 SNAP_MIN_PX（36 px）的筆跡不校正，和縮放無關。
- 認圖：依弧長重新取樣 64 點；直線看起訖距離／總長與最大偏離；封閉圖形同時試橢圓（主軸方向＋範圍）
  與最小外接矩形，圓對外接正方形本來就有 0.04 左右的誤差，所以矩形誤差要小於橢圓誤差的一半才算方形。
  門檻用合成的歪圖形（每種 20 個亂數）校過：tests/test_shape_fit.py。
- 開關兩支筆共用（鋼筆、螢光筆），便利貼手寫板也跟著；手寫計算板不套用（會害辨識）。開關畫成 iOS 撥動開關，
  視窗矮時改成亮起來的單字小籤。設定存在書庫 settings 的 pen_snap。

## D52 2026-12-23 圖表裡的中文不見：MuPDF 讀錯 CID-keyed 的 OpenType 字型，渲染前在記憶體裡修
- 症狀：講義（XeLaTeX）裡 matplotlib 畫的圖，中文全部空白，英文數字正常；Chrome（PDFium）看是好的。
- 原因：matplotlib 把 Noto Sans CJK 這類 OpenType/CFF 字型嵌成 CIDFontType2，PDF 給的是字形順序（GID），
  MuPDF 1.28.6 卻拿去字型的 charset 當原始字碼（CID）查，查不到就不畫（FT_Load_Glyph … invalid argument）。
- 做法：render/fontfix.py。每頁第一次用到之前檢查字型，把 charset 改成「第 n 個字形的 CID 就是 n」，兩種查法答案一樣。
  原地覆寫、只改記憶體，不動使用者的檔案。要在 MuPDF 載入字型之前改（它會快取），所以 worker 取頁面一律經 get_page()。
- 陷阱：檢查時不要把整個字型解壓縮（完整中文 TrueType 每頁多 20 ms），只看開頭 4 個位元組。
- 匯出不用改：原書的字型原樣複製，別的閱讀器本來就看得到。
- 否決：整個換成 PDFium（目錄、連結、選字、匯出都要重寫）；只有這種頁改用 PDFium 畫（兩套引擎的字型粗細不同，還要多維護一套）。
- 升級 PyMuPDF 時可以試著拿掉：tests/test_fontfix.py 不修也會過，就代表上游修好了。

## D51 2026-12-22 手寫計算不能默默算錯：解方程式加數值對帳
- 實測約 80 題抓到會算錯又不提醒的：|x-1|=3 只給 4、x⁵-x-1=0 說「無解」、2½ 當成 2×½、dy/dx=y 給 y=0、sin 30° 算不出來。
- **解方程式**（mathx/solver.py）：只有一個未知數又不是多項式時，除了 SymPy 的公式解，另外在實數線上掃描一次（變號二分＋碰軸的極小值），
  漏掉的根補上，不能保證找齊就在確認畫面寫「可能還有其他解」（不貼到書頁）。
  - SymPy 的陷阱：`solve([eq],[x],dict=True)` 遇到五次式回傳空串列（單獨傳 eq 才有 CRootOf）；`solveset` 會漏根（2sin²x-sin x-1=0 三個只給一個）；
    絕對值要把變數設成 real 才解得出來；sin 2x=cos 3x 這種角度不同的公式解會跑幾十秒，所以三角方程式以數值掃描為準，再把根還原成 π 的倍數。
  - 三角方程式寫通解（+2πn）；「不會解」丟 CannotSolve，和「無解」分開；分母為 0 的洞（(x²-1)/(x-1)=2）不算根。
- **讀法**（mathx/reading.py，只改送進 parse_latex 的字串，畫面照使用者寫的）：帶分數、角度、百分比、組合排列、高階微分、拉氏轉換與反轉換。
  C^5_2 只有整個式子沒有別的字母才當組合（C_1^2 可能是常數 C₁ 的平方）；C^n_k 一定當組合。
  parse_latex 不認識的指令會變成叫 mathcal、circ 的變數，check_names 擋下來說看不懂。
- **\log 沒寫底數當常用對數**（台灣課本的習慣），自然對數寫 \ln；答案裡的自然對數也改印 ln，兩個才不會混在一起。
- **微分方程**（mathx/ode.py）：y''、y^{\prime}、dy/dx、\dot{x} 換成代號再交給 dsolve，可以加初始條件（逗號或換行）。
  自變數：dy/dx 寫的那個；只有撇號時，式子裡有 t 就是 t，不然是 x。其他字母當正數，y''+ω²y=0 才會是 sin、cos。一次一條，偏微分不會。
- 不定積分加 + C、ln 加絕對值；1/0、左右極限不同、發散寫成中文，不再出現 \tilde\infty、NaN。
- 答案變長之後，超出卡片寬度的公式右邊會被切掉（看起來又像漏解）：ink.layout_rich 遇到比一行還寬的公式，從答案之間的逗號斷行
  （latex.split_answer），斷不開就縮小。貼到書頁的文字方塊、便利貼走同一個函式，也一樣。
- 沒改：6÷2(1+2) 還是 1（parse_latex 把省略乘號的相乘先算；這種寫法本來就有兩種讀法）。

## D50 2026-12-22 Linux 版：WSL 的 Ubuntu 22.04 裡用 PyInstaller 編，出 AppImage＋.deb
- PyInstaller 不能跨平台編，這台用 WSL2（使用者同意安裝）的 Ubuntu 22.04：glibc 2.35，比它新的發行版都能跑；
  Python 3.12 用 deadsnakes PPA（PyInstaller 要 libpython 共享函式庫，uv 的獨立版 Python 不保證有）。
- packaging/linux/build.sh 把 repo rsync 到 Linux 檔案系統（/mnt/c 很慢），裝 requirements.lock.txt（跟 Windows 同版本）
  ＋secretstorage（keyring 在 Linux 存到 Secret Service），用同一份 notex.spec 編，跑 --selftest（offscreen），
  再包 AppImage（appimagetool，APPIMAGE_EXTRACT_AND_RUN 免 FUSE）與 .deb（/opt/notex、/usr/bin/notex、
  Depends 列 Qt 的 xcb 函式庫、Recommends fonts-noto-cjk）。輸出回 Windows 的 dist\。
- 設定放 ~/.local/share/NoteX（XDG_DATA_HOME），書櫃一樣在 ~/Documents。
- 框選辨識（D40）與手寫轉文字（D45）靠 Windows 內建辨識：Linux 版顯示「只有 Windows 版支援」，自我檢查跳過；
  之後要補可以試 RapidOCR／Tesseract（框選）與用 AI 看手寫。
- setDesktopFileName("notex")：GNOME／KDE 用它把視窗對到 notex.desktop 的圖示。
- 2026-12-22 實測：AppImage 363 MB、.deb 322 MB；.deb 用 apt 裝好、自我檢查全過（框選與手寫轉文字標成跳過），
  AppImage 在 WSLg 開得起來、第一次就翻開說明書、中文字型正常。
- 否決：GitHub Actions 編（模型不在 git、要把程式碼放上 GitHub）、Flatpak／Snap（審核與執行環境限制多，之後有需要再說）。

## D49 2026-12-21 Microsoft Store 版：MSIX，檔案寫入不虛擬化
- 使用者在台灣、以個人身份發佈：Azure Artifact Signing 個人只開放美加，OV 憑證每年約 US$130 起、而且要累積下載信譽才不跳
  SmartScreen。商店的 MSIX 由微軟簽章、個人開發者註冊免費，從商店裝不會有警告，所以走商店。EXE 直接送商店要自己先簽，不採用。
- tools/build_msix.py 用 dist\NoteX 原地打包（MakeAppx 對照表，不複製 600 多 MB），MakePri 產生 resources.pri 讓 Windows
  依縮放挑圖示（工作列用 altform-unplated）。MakeAppx／MakePri 來自 nuget 的 Microsoft.Windows.SDK.BuildTools，解在 tools\winsdk\。
- desktop6:FileSystemWriteVirtualization＝disabled（要 unvirtualizedResources 受限功能，商店審核時要填理由）：
  預設 MSIX 會把寫進 %LOCALAPPDATA% 的檔案轉到套件私有資料夾，結果「開啟資料夾」看到空的、用電腦上的 pip 裝的計算紙套件讀不到、
  移除時設定一起消失，也跟 EXE 版的設定分開。書庫在「文件」本來就不受影響。關掉後兩個版本共用同一份設定與書庫。
- 宣告 .pdf／.epub 的「開啟檔案」關聯（不搶預設）與執行別名 NoteX.exe（命令列 NoteX --selftest 可以在套件裡跑自我檢查）。
- MinVersion 10.0.19041（Windows 10 2004）：desktop6 要這個版本。
- 本機測試：開發人員模式＋Add-AppxPackage -Register build\msix\layout\AppxManifest.xml；2026-12-21 實測自我檢查全過、
  從開始功能表開得起來、讀到的是使用者原本的書櫃，移除後設定還在。
- 否決：買 OV 憑證簽 EXE（花錢、而且新版本照樣要等信譽）；不關虛擬化（上面那些問題）。

## D48 2026-12-21 使用說明書是一本書；安裝檔三步、跟著 Windows 語言與深淺色
- 說明書做成 PDF（中英各一本，10 頁）放進 resources/guide，第一次啟動匯入書櫃：剛安裝、書櫃空的就直接打開，
  已經有書（升級）只放上去並跳提示；書庫設定 guide_added 記下來，使用者移除後不會自己回來。
  設定視窗最下面「使用說明」隨時打開（書櫃上沒有就重新匯入；正在看別本就先關掉那本）。notex/guide.py。
  理由：在 NoteX 裡讀說明，同時就能在上面練習寫字、畫重點、選字翻譯；不必另外做說明視窗或網站。
  否決：HTML 說明（要另外做閱讀介面，不能練習）、第一次啟動的導覽遮罩（做起來大、使用者常直接關掉）。
- 說明書由 tools/build_guide.py 產生：guide_shots.py 用假課本（英文工程數學三頁＋圖）實際開 NoteX 截圖，
  guide_text.py 放文字，用 QPdfWriter 排版（字是真的文字，選得到、翻得到），pymupdf 補目錄書籤與連結。
  陷阱：Qt 的 PDF 輸出會把上一個半透明筆刷的透明度套到之後畫的圖片上（截圖變淡）。畫圖片前先換回不透明筆刷
  （opaque_image）；封面那種半透明漸層疊很多層的，先畫成點陣圖再貼。介面改了要重跑一次（截圖約 2 分鐘）。
- 安裝檔只剩三頁：歡迎（介紹＋「在桌面建立捷徑」勾選框）→ 安裝中（進度條下輪播 5 張功能介紹）→ 完成（開啟 NoteX）。
  不問資料夾、不問開始功能表、不要「準備安裝」頁；歡迎頁的按鈕直接叫「安裝」（Inno 不會自己改，CurPageChanged 改）。
  語言：LanguageDetectionMethod=uilanguage，Windows 是中文就用 packaging/ChineseTraditional.isl（自己翻的，
  Inno 沒附繁中；沒翻到的少見錯誤沿用英文），其他一律英文。外觀 modern dynamic windows11：跟著 Windows 深淺色。
- 圖（packaging/art，build_guide.py 畫）：左邊直幅、右上小圖給齊 Inno 7 種螢幕縮放的尺寸，深色模式要另外用
  WizardImageFileDynamicDark 指定，不然換回 Inno 內建的深色圖。輪播圖 8 種寬度，安裝時挑放得下的最大一張原尺寸顯示
  （Inno 縮放圖片會糊），用 dontcopy＋ExtractTemporaryFile 解到暫存，依 CurInstallProgressChanged 換張。
- 測試版：ISCC /DTEST /DTESTDIR=<資料夾>（另一個 AppId、裝到該資料夾、不建捷徑不寫解除安裝資訊）＋
  scratch 的 PrintWindow 截圖腳本，不動到真的安裝。/DLIGHT 強制淺色。

## D47 2026-12-21 選字：中文一個字一個字選
- 渲染行程的 words 原本用 PyMuPDF 的 words（以空白切），中文句子中間沒有空白，整句變成一個「字」，只能一段一段選。
- 改成 render/worker.py 的 text_units：用 rawdict 逐字元看，中日韓的字與全形標點一個一筆，其他連續字元（英文單字、H(s)）一筆；
  第 8 欄 word 是這一行第幾個空白隔開的詞，join_words 同一個詞裡直接接、不同詞才加空白。英文仍然一個單字一個單字選
  （翻譯時選半個單字沒有用）。雙擊：英文選那個單字，中文選前後連著的字、碰到標點或英文就停（text_select.word_span）。
- 一般頁約 3–5 ms（只在選字工具開著時問）。

## D46 2026-12-21 搜尋手寫改成前瞻功能（預設關）；圖示不換
- 手寫辨識有些字認不到或認錯，背景辨識又要多跑 PowerShell：改成「設定 → 前瞻功能 → 搜尋手寫」，預設關，
  存在 prefs.json（handwriting_text，這台電腦的偏好，不跟書庫走）。關著時 InkIndex 不認、全書搜尋與在此頁搜尋都不找手寫；
  打開時 ink_index.switch 通知開著的書，0.5 秒後在背景補認（之前寫的也認）；關掉時拿掉已列出的手寫結果。
  打開時在背景檢查這台有沒有手寫辨識器，沒有就說怎麼裝（Windows 語言選項加「手寫」）。
- 套索右鍵的「手寫轉成文字方塊」「複製手寫的文字」不受開關影響：按了才認，沒有背景負擔（使用者指出兩者是分開的）。
- 程式圖示：畫了四款扁平風的選項（藍底書＋筆、手寫 N、Fluent 書本、書頁＋∫）給使用者看，使用者決定維持現在的擬物化藍色布面書。

## D45 2026-12-21 手寫轉文字（Windows InkAnalyzer）、手寫也搜尋得到、在此頁搜尋、套索複製貼上
- 手寫辨識用 Windows 內建的 InkAnalyzer（Windows.UI.Input.Inking.Analysis），經 PowerShell 跑 resources/ocr/winink.ps1
  （跟 winocr.ps1 一樣要 UTF-8 含 BOM）。吃筆畫座標不是圖片，所以比拿截圖去認準；它會先分行、分詞，箭頭和框不當成字。
  沒有 InkAnalyzer 的舊 Windows 退回 InkRecognizerContainer（整頁當一行）。語言看 Windows 裝了哪個手寫辨識器
  （這台只有「中文(繁體)」，英文字母和數字也認得）。實測合成的「中」「口」都認對，一次 PowerShell 約 0.5–1 秒。
  否決：我們的公式模型（只學過數學式）、拿截圖給文字辨識（手寫認得很差）、另外裝模型（要下載）。
- 每個詞存好幾個候選字（第一個最可能），搜尋時每個候選都比對：潦草的字第一名常錯，正確的多半在候選裡。
  中文一個字是一個詞，所以同一行的第一名也接起來找（「拉氏」跨兩個詞）。
- 手寫索引（ui/ink_index.py）：書庫 ink_text 表（schema v11）存每頁的詞與鋼筆筆跡指紋（id、點數、頭尾座標的 sha1）。
  開書 4 秒後找出指紋不一樣的頁，寫字後停手 2.5 秒才認，一次最多 12 頁，都在背景。搜尋時 flush() 立刻認，認好由 updated 補進結果。
  只認鋼筆（螢光筆、圖形不是字）。測試預設關掉（conftest 的 _no_ink_index），要測的測試換掉 ink_index._recognize。
- 全書搜尋：結果分三類，📝 筆記、✍ 手寫、內文；手寫的框存在 reader.found_ink（跟 found 分開，認好重算時只換那頁）。
- 在此頁搜尋（ui/find_bar.py）：Ctrl+F 開書頁右上角的搜尋列，找這頁的內文（渲染行程 search）、手寫、文字方塊，
  由上而下排，目前這個標得比較深（paint_highlights 的 current）。放大時自動捲到目前這個。在搜尋列裡再按一次 Ctrl+F 或「整本書」
  才改成側欄的全書搜尋（以前 Ctrl+F 直接開側欄）。Ctrl+Shift+F 已經是框選公式，所以不拿來當全書搜尋。
- 套索右鍵「手寫轉成文字方塊…」：認完讓使用者先改（多行文字框），確定後用 AddItems(remove=筆跡) 換成文字方塊，
  一個復原步驟；字級取詞高的中位數 × 0.75、顏色取筆跡最多的顏色。「複製手寫的文字」直接放剪貼簿。
- 套索複製貼上：剪貼簿放自己的格式（application/x-notex-ink，JSON，座標相對選取框）＋一張圖（貼到別的程式）。
  別頁貼在原位置，同頁再貼每次錯開 12 pt，右鍵貼上貼在按右鍵的地方；貼完是選取狀態可以直接拖。
- 設定視窗最下面的軟體資訊：版本（notex.__version__，改成跟安裝檔一樣的 0.1.0，tests/test_settings.py 檢查兩邊一致）、
  製作人 Chris Zhang、問題回報信箱 chris@chriszhang.net（mailto 連結）。

## D44 2026-12-21 參考小窗即時跟著筆跡；Qt 內建按鈕中文化；窄面板不擠扁按鈕
- 參考小窗留著沒有劃記的底圖（RefWindow.base）。主視窗的劃記變了（annotations_changed）而小窗正好看著那頁，
  或紙色換了，就把劃記重疊到底圖上換圖（refresh：位置、縮放不動）。等 80 ms 才做，連續寫字不會每筆重畫；
  別頁的劃記不碰。疊劃記用 annot.paint_snip（與截圖相同），一張 3 倍的頁約幾十 ms。
- 「釘成參考小窗」改名「顯示參考小窗」，頁面右鍵與「顯示 ▾」都有，快捷鍵 Ctrl+Shift+P。
- 中文介面裡 QMessageBox.question、QInputDialog 的按鈕原本是英文（Yes／Cancel）：Qt 預設沒有中文翻譯。
  啟動時裝 PySide6 內附的 qtbase_zh_TW.qm（i18n.install_qt_translations；英文介面不裝）。selftest 多一項
  qt_translations 確認打包後那個檔案在、翻得出「取消」。
- 右側三個面板原本固定最窄 300：英文的標頭按鈕比較長，被擠到字切掉。改成最窄＝max(300, 標頭與按鈕列的最小寬度)
  （math_panel.fit_to_header；說明文字是 Ignored，不算）。手寫板下面的按鈕放不下一列時分兩列（hw_panel._ButtonBar），
  兩列時綠色按鈕內距縮小。按鈕文字有 & 時要寫成 &&（不然 Qt 當成快捷鍵記號，「Snip & ask」會變「Snip _ask」）。
- 檢查翻譯：tests/test_i18n.py 看 tr("字面字串")；spikes/i18n_sweep.py 打開每個視窗、選單、對話框看實際顯示的字
  （英文介面列出還有中文的、中文介面列出整段英文的）；自己畫的元件要截圖看。

## D43 2026-12-20 手寫聯立方程式；參考小窗可以換頁、看目錄、停靠在書頁下方
- 聯立方程式：手寫的大括號，模型實際輸出是 \{\begin{matrix}5 x+2=6 \\ 4 x-3=2 \end{matrix}（有時後面多一個 \}），
  含 \begin{matrix} 就走矩陣計算，矩陣格子裡有等號所以「看不懂」。hw_compute._system 先檢查：整條是
  （大括號＋）matrix／array／cases／aligned、至少兩列、每列都有等號或不等號 → 改寫成 a\\b 走原本的多條方程式求解。
  真的矩陣格子裡不會有等號，不會誤判。每列又包一層 { } 也拆掉；array 的欄位格式只認 {lcr|}（不然會把第一列當格式吃掉）。
  確認小窗用 cases 畫大括號；無解時若每條只有一個未知數，各自解給使用者看哪裡對不上
  （使用者截圖那題 5x+2=6、4x−3=2 本來就無解：x = 4/5 與 5/4）。實測：Segoe Print 寫的四組聯立，模型前三名候選都算得出來。
- 參考小窗原本是一頁的快照。改成小型閱讀器：‹ 頁碼 › 目錄（頁碼框照 Ctrl+G 的規則，印的頁碼、xii、#37），
  換頁時發 pageRequested，閱讀器渲染（含當下的劃記與紙色）再 set_page；翻太快時舊的圖晚到就丟掉。
  頁碼、目錄透過 RefNav（reader._RefNav）問閱讀器，小窗不碰書。
- 停靠：閱讀器的檢視區外面多一層上下分割（self.vsplit），停靠就是把小窗 addWidget 進去（setParent 會清掉 Tool 旗標，
  變成子元件），浮動是 setParent(reader, Tool)。只停一個，另一個要停靠時原本的變回浮動。記住上次用哪種（ref_docked）
  與停靠高度（ref_dock_height）。停靠／浮動前 hold_size() 記住頁寬：不然「符合寬度」在整條寬的停靠區會把字放得超大。
- 關掉小窗：closeEvent 發 closed，閱讀器馬上從清單拿掉並重排書頁（不等 deleteLater；測試的 processEvents 也不會刪）。
- 工具列放不下一列時，縮放那組自動移到第二列（浮動小窗預設寬度就是兩列）。

## D42 2026-12-20 書櫃清單、顏色標籤、排序方向
- 使用者要：書櫃可以下拉切換、自己取名新增（生物、數學、論文）；書右鍵貼黃藍綠紅紫；依最後開啟（預設，最新的在前）或書名
  升降冪排列；選顏色篩選。
- 書櫃原本只是 books.shelf 欄位的 DISTINCT，沒有書的書櫃不存在，沒辦法「先建好再放書」。schema v10 加 shelves 表
  （name、created_at），升級時把用到的書櫃搬進去；預設書櫃「我的書櫃」不在表裡，永遠排第一、不能改名或刪除。
  Library.shelves() = 預設＋表（照建立先後，同一時間戳用 rowid）＋書裡有、表裡沒有的（舊打包檔帶來的）。
  刪書櫃不刪書，書搬回預設書櫃；改名書跟著走；名稱去掉多餘空白、最多 40 字、不能重複。
- 顏色存鍵（books.color：yellow／blue／green／red／purple，空字串 = 沒有），顏色值與名稱只在 ui/shelf_tags.py，
  之後換色不用動資料。一本書一個顏色（貼標籤的用法），篩選可以選好幾個顏色（任一符合）。
- 排序搬到 Python：書名用自然排序（第 2 冊在第 10 冊前、英文不分大小寫），SQLite 的 NOCASE 做不到。
  Library.books(order, descending=None)：None 用習慣方向（日期新的在前、書名 A→Z）；換排序方式時方向回到習慣的。
  書櫃、排序方式、方向記在書庫設定（shelf_current／shelf_order／shelf_desc）；顏色篩選不記，免得重開以為書不見。
- 介面：中間書櫃名稱變成下拉按鈕（全部書櫃、各書櫃附本數、新增／改名／刪除）；左邊「編輯」旁一排五個圓點是顏色篩選；
  右邊「書架 ▾」改名「檢視 ▾」（排序、升降冪、顏色篩選、清單、還原）。封面書背一條色帶＋書名前圓點；清單書名前圓點、
  多一欄加入時間，欄位排序跟著選單。視窗窄於 900 時搜尋框縮短、設定只留齒輪。
- 用詞統一成「書櫃」（原本混用書架）。
- 測試注意：PySide6 的 QMenu.exec 用 monkeypatch 蓋不掉（測試會卡在真的選單），所以選單一律拆成 build_*_menu() 回傳 QMenu，
  測試直接觸發裡面的動作。

## D41 2026-12-20 框選辨識：中英混雜逐字合併、直的框轉 90 度、翻譯語言組合與語言包檢查
- 使用者回報：框裡中英混雜時中文不見；直排的 y 軸標題認不出來；想要日翻中、中翻日等組合，沒裝語言包要警告。
- 中英混雜：中文辨識器其實整行都認得（英文偶爾拼錯 English → EngIish），英文辨識器整個跳過中文。
  原本「一行中文字過半才算中文行」，混雜的行被判成英文行就丟了中文。改成一個字一個字合併（ocr.pick_lines）：
  有中日韓文字的行用中日韓辨識器的，裡面的拉丁字母換成英文辨識器同位置的字；全形標點保留（不然「。」會被換成 0）；
  兩邊都是漢字的「-」改回「一」；一個英文字蓋住好幾個中文辨識器的片段（2 · 3）只放一次。
  winocr.ps1 因此輸出每個字的外框，也改成一次收好幾張圖（-Path a|b）、指定辨識語言（-Languages）、-List 只列語言。
- 直的框（高 > 寬 1.5 倍）：原圖、轉 90、轉 270 一次送（多兩次辨識約 0.1 秒）。用 ocr.quality 算「像不像正常文字」
  （像單字的英文、非部首的中日韓字；亂碼行先濾掉），轉過的要比原圖高 1.5 倍＋3 才用，橫的字不會被轉壞。實測 y 軸標題
  「Output voltage v(t)」「輸出電壓（伏特）」都認對。
- 語言組合：translate.pairs（prefs 的 translate_pairs，預設英→繁中、繁中→英），設定 → 翻譯 可加、刪、排順序；
  11 種語言（translate.LANGUAGES）＋來源「自動偵測」。翻譯小窗選單列組合、最後一項開設定；自動挑組合看文字系統
  （假名＝日、諺文＝韓、漢字＝中、西里爾＝俄、其他字母＝拉丁），自動挑時讓 Google 偵測來源，手動選了才傳來源語言
  （漢字為主的日文才不會被當中文）。
- 語言包：辨識器用「組合裡的語言＋英文」中這台有裝的；設定頁背景跑 winocr.ps1 -List 列出 ✓／✗，缺的提示從 Windows
  語言設定加（按鈕開 ms-settings:regionlanguage），並給系統管理員 PowerShell 指令 Add-WindowsCapability
  Language.OCR~~~xx-XX~0.0.1.0（NoteX 不自己跑，要管理員權限、會改系統）。加入缺語言包的組合時當場警告；
  框選認不出字時錯誤訊息也會說缺哪些語言。
- 驗證：這台只有英文、繁中，日文、韓文的辨識沒有實機測過（用假資料測合併規則）。

## D40 2026-12-19 圖片裡的字也能翻：框選＋Windows 內建文字辨識
- 使用者：圖表裡的字選不到，想框選圖片辨識再翻譯；提議用現有的手寫辨識模型。
- 實測比較（spikes 沒留，數字記在這裡）：
  - 手寫辨識模型（pix2text 微調版，formula_ocr）：英文變成一個字母一個字母（F i g u r e），中文全錯（認成 LaTeX 符號）。
    它只學過數學式，不適合。
  - Windows 內建 Windows.Media.Ocr：這台有英文、繁中兩個辨識語言（Windows 裝了哪個語言就有哪個）。圖表標題、圖例、
    軸標題都認對；一次辨識約 50 毫秒，加上 PowerShell 啟動共約 0.6 秒。不用下載、不用網路、不加安裝檔大小。→ 採用。
  - 沒採用：RapidOCR／PaddleOCR（要多帶 15～30 MB 模型與 onnxruntime 套件，中文與轉向文字較強，之後 Windows 版不夠用時再考慮）、
    AI 看圖（最準但要金鑰、要錢）。
- 做法：notex/ocr.py 用 PowerShell 跑 resources/ocr/winocr.ps1（Python 叫 WinRT 要另裝 winrt 套件，PowerShell 5.1 Windows 一定有）。
  - winocr.ps1 一定要存成 UTF-8 含 BOM：PowerShell 5.1 把沒 BOM 的檔當 cp950 讀，中文註解會連帶弄壞程式（test_ocr 檢查）。
  - 繁中、英文辨識器都跑：中文辨識器認英文會吃掉空白（ofa second-ordersystem），英文辨識器認中文是亂碼；每行看中文字
    佔一半以上就用中文那份，其他用英文那份，重疊的只留一份（pick_lines）。丟掉座標軸數字、轉 90 度的字認出來的亂碼（又高又窄）。
  - 一段文字裡的斷行接起來翻；各自獨立的標籤（圖例、軸標題）之間空一行，translate.clean 保留成換行，Google 一行一行翻。
  - 渲染那塊：最多 6 倍、長邊最多 4000 像素，只有書的內容（不含劃記）。框往外多 2 point、四周補 32 像素白邊：
    框太緊切到 g、y 的下半時，「Figure 6.4 Response of…」會認成「Fiaure / onse of / a seco」，這樣處理後就認對。
- 操作：選字工具「自動」時，從字上開始拖＝選字，從圖片、空白處開始拖＝拉框（游標分別是 I 形與十字）；選項「框選」一律拉框；
  沒有文字層的頁（掃描版）也一律拉框。翻譯小窗先顯示「正在認圖片裡的字…」，多一顆「複製原文」；Ctrl+C 複製認出來的字。
- 已知限制：轉 90 度的字（直的 y 軸標題）認不到；小的中文標籤偶爾漏字（長條圖底下的「電容」）；數學式會認成一般文字。

## D39 2026-12-19 選字翻譯：Google 翻譯免金鑰端點＋劍橋字典按鈕
- 使用者要選取 PDF 文字就翻譯（先做中↔英），偏好不裝模型、多國語言容易擴充，指定試 Google 翻譯。
- 用 translate.googleapis.com/translate_a/single?client=gtx（POST 表單）：不用金鑰、上百種語言；
  單一個英文字加 dt=bd、rm，回傳詞性、其他譯法、音標，所以不另外裝字典。只用 urllib（notex/translate.py）。
  代價：不是正式 API，格式可能改、會被擋或限流（429），所以 parse 全部容錯、錯誤訊息講人話；
  英文單字另有「劍橋字典」按鈕用瀏覽器開劍橋英漢（繁體）字典。選取的文字會送到 Google（已告知使用者）。
  端點回報的原文語言對中文不可靠（常回 en），自己用有沒有中文字判斷；目標語言：有中文翻英文，否則翻繁中，小窗可改。
  要加語言：translate.TARGETS 加一行。
- 選字：鉛筆盒新工具「選字翻譯」（R，圖示 icons/tools/translate.svg 自己畫的）。字的位置由渲染行程
  page.get_text("words", sort=True) 給（乘 rotation_matrix，旋轉過的頁也對），一頁一頁要、照 links.py 的做法。
  拖曳＝從按下處最近的字選到放開處最近的字（閱讀順序）；只點一下不算（不然點空白處會翻最近的字）；雙擊選一個字。
  放開就開翻譯小窗（ui/translate_popup.py，背景執行緒翻譯）；右鍵有「翻譯選取的文字」「複製文字」；Ctrl+C 複製
  （焦點在輸入框時讓輸入框自己處理，焦點在譯文標籤而且有選字時複製那段）。掃描版沒有文字層：提示選不到。
- 鉛筆盒多一格工具，最小視窗放不下下面的選項：MIN_SLOT_H 32 → 28（test_pencil_case_fits_small_window）。

## D38 2026-12-19 設定視窗、英文介面、打字字型、使用者的 Python 套件
- 設定存在 `%LOCALAPPDATA%\NoteX\prefs.json`（notex/prefs.py），不放書庫的 settings 表：主題與語言要在開書庫之前決定，
  計算核心、渲染子行程也要讀得到語言。測試用環境變數 NOTEX_PREFS 指到暫存資料夾（conftest），不會動到使用者的設定。
- 語言：`tr("中文原文")`，原文就是查表的鍵，翻譯放 notex/resources/locale/en/*.json（依區塊分檔）。這樣程式照樣讀得懂、
  沒翻到的字串照樣顯示中文。換語言要重新啟動（已經建好的元件不會換字），設定視窗有「立即重新啟動」
  （MainWindow.restart：照常關閉存檔，再開一個新的 NoteX）。test_i18n 掃描所有 tr("…") 字面字串，
  缺翻譯、{參數} 對不上、英文裡留中文都會失敗。存進資料庫的值（預設書架名稱等）維持中文，只在顯示時翻。
- 主題：prefs 的 theme 是 system／light／dark；選固定的就不再跟 Windows 切換（style._system_mode）。
- 打字字型：匯入的 .ttf／.otf／.ttc 複製到 fonts 資料夾，每次啟動 QFontDatabase.addApplicationFont；
  只套用在使用者打的字（文字方塊、便利貼：ink.layout_rich(typing=True)），介面字型不變。
  換字型時 style.typing_generation 加一，快取圖層的 content 含它，所以頁面上的文字方塊會重畫。
- Python 套件：核心啟動後把 python-packages 資料夾 append 到 sys.path（放最後，內建的 numpy／sympy 優先，
  不會被使用者的版本換掉而弄壞計算紙），再跑 prefs 的 startup_code；出錯只記在 KernelSession.startup_error，核心照樣能用。
  打包後沒有 pip，所以用電腦上的 Python 3.12（`py -3.12` 或 PATH 上的 python，排除微軟商店的假 python.exe）
  執行 `pip install --target`；版本要一樣，編譯過的套件才載得進來。找不到就請使用者自己把 .py 或套件資料夾放進去。
  移除照 dist-info 的 RECORD 刪檔（pip uninstall 不支援 --target）。
- 參考小窗：以「符合寬度」為 100%，25%～600%；拖動平移、Ctrl＋滾輪以游標為中心縮放（錨點底下那一點留在原處）。
- 翻譯分四組同時做（reader／shelf／math／tools.json），共約 650 條。注意：
  - 存進資料庫的字串在存的時候是哪種語言就是哪種（書籤標籤、錯題標題用 page_title、匯入失敗訊息、手寫計算板的紀錄卡片）。
  - 預設書架名稱「我的書櫃」存的是中文，顯示時經 library.display_shelf 翻。
  - 鉛筆盒很窄：英文用短字（Oval、Rect），太寬時 pencil_case._label 縮字。
  - 英文介面時 AI 的系統提示改成「Always answer in English.」（ai_panel）。

## D37 2026-12-19 手寫計算：i 是虛數、矩陣自己算、補回函數名的反斜線
- 使用者回報三個算不出來的例子：e^{iπ}+1 停在 e^{πi}+1、手寫 [ ] 的矩陣相乘與向量內積顯示「看不懂」、
  lim 算出「il」。模型其實都認對了，問題在計算這一步。
- i：_parse 把沒被綁住的 i 換成 sympy.I（\sum_{i=1} 的 i 是綁住的，不受影響）。
  命題裡 \forall i 這類量詞綁住的 i 是變數：logic.evaluate 偵測到時暫時關掉（hw_compute._imaginary_i）。
- 矩陣：模型把手寫的 [ ] 輸出成 [\begin{matrix}…\end{matrix}]，parse_latex 不認識。每個矩陣先換成 @0@ 這種代號並各自算好，
  外面那層運算用自己的小剖析器（hw_compute._Reader）算。不用 parse_latex 的原因：它會把相乘的順序重排
  （M_{b}M_{a} 變成 M_{a}M_{b}），矩陣相乘不能交換。支援相乘、加減、純量倍、^{T}、^{-1}、整數次方、
  \det、| |／vmatrix 行列式、兩個等長向量的 ·（內積）與三維向量的 ×（外積）；矩陣之間的句點當成 ·（手寫的點常被認成句點）。
  答案用 sympy.latex 的 \left[\begin{matrix}…\right]，ziamath 排得出來。
- 函數名：模型有時輸出 l i m_{x\to\infty}、s i n x（沒有反斜線），會被當成 l·i·m 相乘。normalize 先把
  sin cos tan cot sec csc（含 h）、log、ln、lim（後面接下標時）補回反斜線。min、max、exp 沒補：e x p 可能真的是相乘。
- 候選按鈕的文字把 & 換成 &&：Qt 會把 & 當快捷鍵記號，「2 & 4」原本顯示成「2 _4」。

## D36 2026-12-19 手寫辨識：用 MathWriting 微調模型＋常見認錯改寫＋記住使用者的修正
- 使用者回報 5、⊂、大括號常認錯。用筆畫模擬的手寫（tools/ocr_eval.py，加隨機歪斜、抖動、大小）重現得出來：
  5 上面那一橫被當成上橫線（\bar{5}）、⊂ 被當成字母 C、x 被當成乘號 ×。原因是原模型多半看印刷體和照片，沒看過滑鼠／觸控筆的線條。
- 三層，由治本到補救：
  1. **模型**：Pix2Text-MFR 1.5（MIT，格式和 1.0 一樣）用 Google MathWriting 微調（training\，另一個環境 .venv-train）。
     資料：真人手寫 23 萬＋合成 15 萬＋單一符號 6423（5、⊂、x、大括號等加權兩倍）＋NoteX 自己排版的印刷公式 5.3 萬（占 15%，避免把「框選印刷公式」練壞）。
     圖一律用 ink.strokes_image 畫，另加隨機筆寬、抖動、傾斜、點變稀，和實際送進模型的圖一樣。RTX 5070 Ti 2 萬步約 60 分鐘。
     第一階段後 {3} 反而變差（MathWriting 很少「大括號裡只有一個字」的短式子），所以第二階段（5000 步、約 13 分鐘）
     加 25% 用 training\compose.py 把 MathWriting 的單一符號真人筆跡拼成的短式子（集合、⊂／∈、短算式；小寫字母只有大寫六成高）。
     產出 models\notex-mfr（不進 git、不在網路上），formula_ocr.MODEL_NAMES 依序找 notex-mfr → pix2text-mfr-1.5 → pix2text-mfr。
  2. **常見認錯改寫**（formula_ocr.REWRITES，不用訓練）：\bar{數字} → 數字、開頭或括號後的 \times → x、大寫中間的 C 補一個 ⊂ 候選（不搶第一，可能真的是 C）、
     反斜線接數字扣分。
  3. **記住使用者的修正**（mathx/ocr_memory.py，schema v9 的 ocr_memory 表）：辨識後使用者改了 LaTeX 再算，就記下
     「模型原本的第一名 → 使用者用的」與圖、筆跡。同一段改法出現兩次以上、而且比「沒改」的次數多，之後的候選就自動套用（排在原本的前面）；
     同一份筆跡再辨識（特徵相似度 ≥ 0.995）直接用上次的答案。手寫計算板標題列的「學習」選單可以關掉、看學會了什麼、清除。
- 實測（`tools\ocr_eval.py --synth 8 --printed --mw 150`，第一名就對的題數，都含第 2 層的改寫）：

  | 模型 | 模擬易錯符號 80 | 印刷 20 | MathWriting test 150 |
  |---|---|---|---|
  | pix2text-mfr（1.0，原本的） | 61 | 18 | 22 |
  | pix2text-mfr-1.5 | 71 | 18 | 29 |
  | notex-mfr 第一階段 | 63 | 19 | 85 |
  | notex-mfr 第二階段（787c54b） | 69 | 19 | 86 |

  通宵再練兩輪（第三輪：從第二階段接著練 3 萬步、合成資料用全部 39 萬；第四輪：加 label smoothing 0.1 再 1.5 萬步），
  兩輪本身都沒有明顯變好，但把第三、四輪的權重平均（model soup）有：MathWriting test 3000 題貪婪解碼 56.4% → 58.8%，
  照實際流程（beam＋rank，training\eval_test.py --app）1000 題第一名 51.6% → 53.2%、前三名 70.0% → 71.2%，
  模擬易錯符號 69 → 71／80，印刷 19／20 不變。2026-12-19 早上換成這個（舊的留在 models\notex-mfr-r2）。
  模擬的 5（含先豎後橫）、25、A⊂B、{1,2}、{3} 全對；剩下的錯幾乎都是兩條直線畫的 x 被認成大寫 X（{x}、x⊂A），正確答案都在前三名。
  模擬題只有 80 題、用我畫的字形，1.5 版在那上面略高（71 對 69）是因為 {x} 它認成 ×、再被改寫成 x；真人手寫 86 對 29 才是主要依據。
- 否決：
  - 在程式裡直接微調模型（使用者問「能不能隨時自適應」）：要 PyTorch（約 3 GB）、最好有顯示卡、一次要幾分鐘，少量樣本還容易把其他字練壞。
    改成記住修正（立刻生效）＋存下筆跡與答案，之後在開發機用 `training\prepare.py --user <書庫>` 加進訓練資料。
  - 用特徵向量找「寫法很像」的舊答案：tools/ocr_memory_calibrate.py 量過，同一個式子重寫一次的相似度（中位數 0.92、最低 0.74）
    和不同式子（最高 0.98）重疊太多；試過 CLS、平均、4×4 格、減平均、縮小畫素都分不開。所以只認「同一份筆跡」。
  - 換別的資料集（CROHME、HME100K、Im2LaTeX）：CROHME 只有約 1 萬筆，HME100K 是照片，Im2LaTeX 是印刷體；MathWriting 最大且存筆跡座標，可以用 NoteX 自己的畫法畫。
- **授權**：MathWriting 是 CC BY-NC-SA 4.0（只能非商業使用），用它訓練出的 notex-mfr 也一樣。NoteX 要賣錢時：刪掉 models\notex-mfr，
  打包就會改用 pix2text-mfr-1.5（MIT），或換成可商用的資料重新訓練。
- 陷阱：transformers 4.57 的 `model(labels=...)` loss 會再錯開一格，訓練要用 train.seq_loss；`torch.onnx.export` 之後模型留在訓練模式，驗證前要 eval()。

## D35 2026-12-19 快取圖層只重畫變了的那幾塊
- D34 的快取圖層在劃記一變（放下筆、擦除、套索搬動、還原）就整張重建，1500 筆時每次約 200 ms；擦除與套索搬動時乾脆不用快取。
- 改成：Annotator.layer_ink() 給出「圖層裡該有的劃記」（書庫的減掉正在擦／拖／搬的，加上局部擦除剩下的段落）和 token；
  token 變了就用 ink_boxes()（每筆的外觀簽章＋範圍）比對前後，只把變了的那幾筆前後的範圍重畫，
  而且只畫碰得到那塊的筆跡（重畫順序和整頁一樣：圖片、螢光筆、鋼筆、文字方塊，所以螢光筆仍在鋼筆底下）。
  塊數超過 LAYER_MAX_PATCHES 就合成一塊。捲出範圍時舊圖原樣挪過去（兩張圖都對齊實體像素），只補新露出來的條。
- 1500 筆（1500×950、125%）每格最慢：寫字 4、放下筆 12、整筆擦 8、局部擦 14、套索搬 16、放大捲動 6 ms
  （以前 204／216／223／225／232／229 ms）。開頁或換縮放仍要整張重建一次（約 90–100 ms，和以前直接畫一格一樣）。
- 陷阱：ink.paint_page_ink 自己會設頁面裁切，必須和既有的裁切取交集（IntersectClip），
  否則局部重畫時碰到那塊的筆會在整頁再疊畫一次、看起來變粗（test_layer_partial_repaint 抓到的）。
- 外觀簽章用 (工具, 顏色, 粗細, 點數, 頭中尾三點)；以後筆跡多了會影響外觀的欄位，要加進 Annotator.ink_boxes。

## D34 2026-12-19 自由選色與連續粗細；寫字用快取圖層
- 使用者要整個調色盤和粗細拉桿。筆跡本來就存任意 #rrggbb 和任意 point 粗細，資料庫、匯出、夜間反色都不用改；
  實測 500 筆「全部同色同粗細」和「每筆不同」重畫時間一樣（60 ms 上下），只有 8 pt 以上特粗筆慢約 18%。
- 鉛筆盒只有 74 px 寬，所以保留八個常用色，最後一顆「＋」開小視窗（ui/ink_picker.py）：色域＋色相條、色碼、最近用過、
  粗細拉桿（對數刻度：pen 0.3–8 pt、螢光筆 3–30 pt）、實際粗細預覽。否決 QColorDialog：不跟深色主題、太大、沒有粗細。
- 螢光筆限制 HSL 亮度 ≥ 0.55（ink.highlighter_safe）：它用 Multiply 疊在字上，深色會把字蓋掉。色域只畫得出淺色，打色碼會被調淺並提示。
- 設定改名 stroke_widths（存 point），舊的 pen_widths（細中粗索引）自動換算；顏色存 ink_colors，最近用過存 recent_colors。
- 寫字變慢的根本原因是每次滑鼠移動都重畫整頁筆跡（和筆數成正比）。PageCanvas._layer 把「紙＋頁面圖＋已存劃記」畫成一張圖，
  比看得到的範圍多畫一段（左右 15%、上下 60%，最多 800 萬像素），寫字與捲動多半只要貼圖。key 含劃記 revision、縮放、
  dpr、夜間、頁面圖 cacheKey 等，漏一項就會看到舊畫面（test_layer_matches_direct_paint 會抓到）。
  擦除、拖曳、套索搬動時被動到的筆要先藏起來，這時不用快取（Annotator.committed_cacheable）。
  否決：把筆跡另外存一張透明圖層──螢光筆是 Multiply 疊在頁面上，必須和頁面圖一起畫。

## D33 2026-12-18 鉛筆盒改用線條圖示（Lucide）
- 使用者：筆、剪刀、橡皮擦那些實物插畫「就是讓介面看起來很老的主因」，要 GoodNotes 那種簡化圖示。
- 用 Lucide（ISC，可商用、隨程式散布，只要附授權文字）而不是自己畫路徑：九個圖示風格一致，之後加工具也有現成的。
  SVG 的 currentColor 在畫的時候換成 token 顏色，所以淺色／深色、選中強調色都不用另外存圖；Qt 的 SVG 解析器不認 rgba()，
  透明度改用 stroke-opacity。快取鍵是（名稱、顏色、大小、DPR）。
- 鋼筆、螢光筆的目前顏色畫成圖示右下角的小圓點（GoodNotes 的做法），圓點外有一圈底色和細外框，黑色在深色模式也看得到。
- 打包：resources 整個資料夾都收（.md 除外），QtSvg 由 import 帶進來；`--selftest` 多一項 icons 確認每個圖示畫得出東西。
- 實物插畫的程式（_draw_pen 等）刪掉了；要找回來看 git tag `classic-skeuomorphic`。

## D32 2026-12-18 介面改成 2026 年的現代風，跟著 Windows 淺色／深色
- 使用者：「讓他介面看起來像 2026 年的而不是 2006 年的」；選了「跟著 Windows」，並要求「備份後做新風格，確保不喜歡隨時可還原」。
- **備份**：改之前的最後版本（2c78ca3）打了 git tag 與分支 `classic-skeuomorphic`，安裝檔另存
  `dist\NoteX-Setup-0.1.0-classic.exe`（dist 不進 git，只在這台電腦）。還原方法：
  - 只想用舊版：執行那個安裝檔重裝（書庫資料在 %LOCALAPPDATA%\NoteX，兩版共用，不受影響）。
  - 程式碼整個回到舊外觀：`git checkout classic-skeuomorphic`（看看）或 `git revert` 這次的提交。
  - 舊外觀當作可切換選項：材質與 skin.py 的繪圖函式都還在，但所有畫面都要同時支援兩種，工作量約加倍，使用者沒選。
- **做法**：新增 `ui/style.py`（色票 token、淺色／深色兩套、@token 樣式表模板、切換時重套），theme.py 用它設調色盤與全域 QSS。
  跟著 Windows：讀 `styleHints().colorScheme()`，接 `colorSchemeChanged` 即時切換。
  **不要呼叫 `styleHints().setColorScheme()`**：設過一次之後 Qt 就不再回報 Windows 的切換。
- WeakKeyDictionary 記住每個元件的模板：PySide6 有父物件的元件 Python 包裝會一直活著，所以只掛在版面上的 QLabel 也會重套
  （tests/test_style.py 驗證）；C++ 物件刪掉後套用會丟 RuntimeError，接住並移除。
- 紙張類（書頁、計算紙、方格紙、便利貼）深色模式也維持淺色，避免公式排版、手寫墨水顏色全部要跟著換；外框跟模式。
- 鉛筆盒的工具保留實物插畫（使用者之前特地要求美化過），只把背景、選取底換成扁平。

## D31 2026-12-18 手寫計算板：按鈕才辨識、貼到書頁貼整條算式
- 使用者回報：停筆自動辨識完，結果列出現讓方格紙往下跳，還在寫的筆畫整個歪掉。改成按「辨識」（只看結果）
  或「＝」「解」「T/F」（辨識完直接算）才辨識；方格紙上方的狀態列、預覽、候選列都固定高度，有沒有結果都不會移動。
  筆跡改了就清掉舊的辨識結果（使用者自己打的 LaTeX 留著）。
- 「貼到書頁」貼整條：結果多一個 full（5×4 = 20、x²−5x+6=0 ⇒ x = 2, 3、命題 ⇒ T），卡片另有「只貼答案」；
  「複製」也是整條。書頁上的套索辨識仍只貼答案（paste）：手寫已經在書頁上了。舊紀錄沒有 full 就退回 paste。

## D30 2026-12-18 材質改用 CC0 照片、程式圖示自己畫
- 程式產生的木紋近看像雜訊，換成 ambientCG 的照片材質（CC0，可重新散布、不必標示，仍記在 resources/ASSETS.md）。
  原圖都能無縫拼貼，所以只轉向、縮放、調成色票的平均色（tools/build_textures.py），不裁切；木紋稍微模糊（先環繞補邊再模糊，接縫才不會出現）。
  亞麻試過 Fabric061（像棋盤格）、Fabric030，選 Fabric036（有粗細不均的紗，最像 iOS 的亞麻）。
- 材質 jpg 進 git（共約 530 KB）；skin.texture() 找不到檔案時退回原本的產生程式，所以不會因為少檔就開不了。
- 程式圖示用 QPainter 畫（tools/build_icon.py），每個尺寸各畫一次，48 px 以下省略框線與布紋；不能用 offscreen 平台跑，
  那裡沒有字型，N 會變成方塊。EXE（spec 的 icon=）、安裝檔（SetupIconFile）與視窗（setWindowIcon）共用同一個 .ico；
  另外設 AppUserModelID，開發模式在工作列才不會顯示成 python.exe 的圖示。
- 抓手工具原本是 ✋ emoji，改成自己畫的手。

## D29 2026-12-18 便利貼手寫存在 notes.ink（schema v8）
- 不把手寫塞進 body（標題、搜尋、匯出都讀 body），另加一欄 JSON；座標用卡片像素，卡片上原樣畫。
- 編輯器的手寫板放大 1.5 倍給滑鼠寫；寫到底下自動加長。只有手寫沒有字也算有內容（Note.is_blank）。
- 匯出 PDF 時只有手寫的便利貼註解文字是「（手寫便利貼）」。
