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

## D8 2026-12-18 使用者已確認的預設值
- 使用者回覆「其他應該就沒太大問題」，工前報告最後的待確認事項採建議值：匯入時複製原檔到書庫、支援 PDF 與 EPUB（MuPDF 本來就支援）、附 SciPy、LaTeX 只做數學式預覽（不編譯完整文件）、程式名稱 NoteX。
- 以電腦（滑鼠、鍵盤、觸控板）為主，觸控筆支援放 v1。
- 問 AI：MVP 只做截圖複製到剪貼簿；內建 AI 面板放 v1（是否要做，到時再問使用者）。
