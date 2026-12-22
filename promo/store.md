# 上架 Microsoft Store

商店版是 `dist\NoteX-<版本>.msix`，用 `tools\build_msix.py` 產生，不用自己簽章：商店會幫忙簽。
從商店安裝不會跳「Windows 已保護您的電腦」。

商店版和 EXE 版共用同一份書櫃與設定（D49），從 EXE 版換成商店版，書和筆記都還在。

---

## 步驟

### 1. 註冊開發人員帳號（免費）
- 到 https://storedeveloper.microsoft.com ，選「個人（Individual）」，用你的 Microsoft 帳號登入。
- 個人帳號現在免費，要做身分驗證，可能需要證件。

### 2. 保留名稱
- Partner Center → 應用程式和遊戲 → 新產品 → **MSIX 或 PWA 應用程式** → 名稱填 `NoteX`。
- 如果 `NoteX` 已經被別人用了，就換一個，例如「NoteX 課本筆記」。商店顯示的名稱和程式本身的名稱可以不一樣，但要跟我說，我會一起改 manifest 裡的 DisplayName。

### 3. 把身分填回打包程式（2026-12-22 已完成）
- 產品頁 → 產品管理 → **產品身分識別**，會看到這三個值：
  - `Package/Identity/Name`，例如 `12345ChrisZhang.NoteX`
  - `Package/Identity/Publisher`，例如 `CN=1A2B3C4D-....`
  - `Package/Properties/PublisherDisplayName`
- 把三個值貼給我，或自己填進 `tools\build_msix.py` 開頭的 `IDENTITY_NAME`、`PUBLISHER`、`PUBLISHER_DISPLAY`。
- 重新打包：`.venv\Scripts\python tools\build_msix.py`
- 這三個值跟 Partner Center 對不上的話，上傳時會被擋。

### 4. 建立提交
| 頁面 | 填什麼 |
|---|---|
| 定價與可用性 | 免費；市場選全部或你想要的國家 |
| 屬性 | 類別：**教育**（子類別：參考工具或學習工具）；勾「需要網路才能使用部分功能」（翻譯、問 AI） |
| 年齡分級 | 填問卷：沒有暴力、沒有使用者互相交流，結果通常是 3+ |
| 套件 | 上傳 `dist\NoteX-0.1.0.msix` |
| 商店清單 | 繁體中文與英文各一份（文案在下面）；隱私權政策網址（見第 5 點） |
| 提交選項 → 受限功能的理由 | 照下面那段貼上 |

### 5. 隱私權政策（必要）
NoteX 會把選取的文字送到 Google 翻譯。如果使用者自己設定了 AI，也會把問題送給 Claude、Gemini 等服務。所以商店會要一個隱私權政策網址。
已經寫好：`site/notex-privacy.html`（中英對照，內容照程式實際的行為寫）。跟 notex.html 一起上傳到網站根目錄後，商店裡的網址填 `https://chriszhang.net/notex-privacy`。網頁頁尾也加了連結。

### 6. 送出
- 審核通常 1 到 3 個工作天。被退件的話，Partner Center 會寫明原因，貼給我看。
- 上架後會拿到商店網址，格式是 `https://apps.microsoft.com/detail/<產品ID>`。網頁的下載按鈕可以改成「從 Microsoft Store 取得」，EXE 留著當備用。

---

## 受限功能的理由（貼到「提交選項」）

> **runFullTrust**: NoteX is a classic Win32 desktop application (Python/Qt) packaged with MSIX. It starts helper processes of its own executable (a PDF rendering worker and a math kernel) and reads and writes PDF files and the user's library in the Documents folder.
>
> **unvirtualizedResources**: NoteX keeps its settings, the user's handwriting-recognition corrections and optional Python packages for its calculator in %LOCALAPPDATA%\NoteX. Users install these Python packages with their own Python's pip and open the folder in File Explorer from the app's settings. With file-system write virtualization, the folder would look empty in Explorer and packages installed there would not be visible to the app. The folder is also shared with the standalone installer version, so users who switch to the Store version keep their settings. NoteX writes only to its own %LOCALAPPDATA%\NoteX folder.

---

## 商店文案

> 2026-12-22 第一次送審被退：10.1.4.3（描述裡有搜尋關鍵字）。10.6.3（受限功能）只是還沒審，等前一項改好才會處理。
> 對策：關鍵字只放「搜尋字詞」欄；描述不列其他產品的名稱（原本有 Claude、Gemini）。只改文案，MSIX 不用重傳。

### 繁體中文
**簡短描述**（最多 100 字）
給理工科學生的電子課本閱讀器：直接在 PDF 上寫筆記、手寫算式馬上算、選字就翻譯。

**描述**
NoteX 是給理工科學生的 Windows 電子課本閱讀器，把課本、筆記本、計算機和翻譯放在同一頁。

✍️ 直接寫在課本上
鋼筆、螢光筆、橡皮擦、圖形、套索、便利貼。顏色和粗細都能自由調整，寫的東西自動存檔。

🧮 手寫算式，馬上算
在旁邊的方格紙寫算式，按「解」或「＝」。方程式、聯立方程式、積分、微分、極限、矩陣都可以算，算好一鍵貼回書頁。手寫辨識在你的電腦上跑，不用上傳。

🌐 選字就翻譯
拖過不懂的句子就翻好，中文可以一個字一個字選。圖片裡的字也能框起來翻，支援中、英、日互翻。

📌 讀書時用得到的小地方
參考小窗（前面的公式釘著對照）、計算紙與問 AI（接你自己的 AI 帳號或本機模型）、錯題本、書櫃分類與顏色標籤、搜尋內文與筆記、夜間紙色、匯出含筆記的 PDF。

書和筆記都存在你自己的電腦，不用註冊帳號。

**搜尋字詞**（不要貼進描述！填到商店清單頁下面的「搜尋字詞／Search terms」欄，一格一個，最多 7 個）
課本、筆記、手寫、數學、微積分、翻譯、PDF

### English
**Short description**
A textbook reader for STEM students: write on PDFs, handwrite math and get the answer, select text to translate.

**Description**
NoteX is a Windows e-textbook reader for STEM students. Your textbook, notebook, calculator and translator share one page.

✍️ Write right on the page
Pen, highlighter, eraser, shapes, lasso and sticky notes, in any color and width. Everything saves automatically.

🧮 Handwrite math, get the answer
Write on the grid pad and press Solve or =. It handles equations, systems of equations, integrals, derivatives, limits and matrices, and pastes the result back onto the page. Handwriting recognition runs on your PC.

🌐 Select to translate
Drag over a sentence to translate it, including text inside images. Chinese, English and Japanese are supported.

📌 Little things that help you study
A pinned reference window for earlier formulas, scratch paper and Ask AI (with your own AI account or a local model), a mistake notebook, shelves with color labels, search across text and notes, a dark paper mode, and PDF export with your notes.

Your books and notes stay on your computer. No account needed.

**Search terms** (NOT part of the description: one per box in the "Search terms" field, 7 at most)
textbook, notes, handwriting, math, calculus, translate, PDF

### 截圖
- 用 `spikes\out\guide\zh_TW\` 和 `spikes\out\guide\en\` 裡的截圖，例如 notes、hw、translate、reading、shelf、math。
- 這些截圖是 1280×800。商店建議桌面版截圖用 1366×768 以上，如果上傳時被擋，跟我說，我改大一點重拍。
- 商店圖示（300×300）：`build\msix\stage\Assets\StoreLogo.scale-400.png` 是 200×200。如果 Partner Center 要更大的，我再產生一張。
