# 發文草稿

每篇都是草稿，發之前照自己的語氣改一改，像你自己講的話效果最好。
網址記得換成各平台的 `?ref=` 版本（見 README）。
`[GIF：…]` 是要放動畫的位置，檔案在 `media/`。

---

## Dcard（電機板、機械板、資工板、物理板、考試板、3C 板）

**標題**：我做了一個給理工科的電子課本 App：在課本上手寫算式就能直接算答案（免費）

**內文**：
大家好，我是做這個 App 的人，先說是自己做的，不是業配 😂

讀工數、微積分的時候常常要在課本、計算紙、計算機、Google 翻譯之間切來切去，乾脆自己寫了一個把這些全部放在同一頁的電子課本閱讀器，叫 NoteX。

[GIF：demo_hw_zh_TW.gif]

**手寫計算**：在旁邊的方格紙寫算式，按「解」或「＝」就會算。方程式、聯立方程式、積分、微分、極限、矩陣都可以，算好一鍵貼回書頁。

[GIF：demo_translate_zh_TW.gif]

**選字翻譯**：原文書看到不懂的句子，拖過去就翻好。中文可以一個字一個字選，圖片裡的字也能框起來翻。

其他還有：
- 直接在 PDF 上寫字、畫重點、貼便利貼，套索可以搬動或複製筆跡
- 參考小窗：讀到後面要回頭看前面的公式，不用一直翻頁
- 計算紙、問 AI（可以接 Claude、Gemini 或本機模型）
- 錯題本、書櫃分類、深色模式（紙會變成米黃色，晚上看比較不刺眼）
- 筆記都存在自己電腦，不用註冊

Windows 10／11 免費下載：https://chriszhang.net/notex?ref=dcard

還是第一版，一定有很多 bug 跟不順手的地方，有任何問題或想要的功能都可以留言或寄信給我，我會一個一個看 🙏

---

## PTT（各校板、科系板；先看板規，很多板要標 [分享] 或禁止廣告）

**標題**：[分享] 自己寫的理工科電子課本閱讀器 NoteX（免費）

**內文**：
（作者自介：○○大學○○系，這是我自己寫的軟體，非業配）

讀原文書的時候常常要在 PDF、計算紙、計算機、翻譯之間切來切去，
所以寫了一個全部放在同一頁的 Windows 電子課本閱讀器。

示範動畫：
  手寫算式→解答  （imgur 連結）
  拖過英文→翻譯  （imgur 連結）

主要功能：
  ◆ 直接在 PDF 上手寫筆記、螢光筆、便利貼
  ◆ 手寫算式按「解」就算：方程式、聯立、積分、微分、極限、矩陣
  ◆ 選字翻譯：中英日互翻，圖片裡的字也能框起來翻
  ◆ 參考小窗：釘住前面的公式頁，邊看邊對照
  ◆ 計算紙、問 AI、錯題本、書櫃分類、深色模式
  ◆ 資料都存在自己電腦，不用註冊、不用管理員權限

下載（Windows 10／11，免費）：
  https://chriszhang.net/notex?ref=ptt

還是第一版，有 bug 或建議歡迎推文或寄信給我，感謝！

---

## FB 社團（各校學生社團、讀書會社團）

做了一個給理工科同學用的免費電子課本 App 📘

✍️ 在課本上手寫算式，按一下就算出答案（方程式、積分、矩陣都可以）
🌐 原文書拖過去就翻譯
📌 前面的公式可以開一個小窗釘著，不用一直翻頁

期末考快到了，K 原文書的同學可以試試看，有問題直接留言給我 🙏
👉 https://chriszhang.net/notex?ref=fb

（附 GIF：demo_hw_zh_TW.gif）

---

## Threads／IG Reels（直式短片，放 demo_hw 那個）

在課本上寫 x² − 5x + 6 = 0
按一下「解」
→ x = 2, 3

我做了一個給理工科的電子課本 App，手寫算式直接算、原文書拖過去就翻譯，免費 👇
chriszhang.net/notex

#工程數學 #微積分 #大學生 #期末考 #讀書

---

## Reddit（r/EngineeringStudents、r/GetStudying、r/college；先看各版規定，自我推廣有限制）

**Title**: I built a free PDF textbook reader where you can handwrite math and get the answer right on the page

**Body**:
I'm an engineering student and got tired of switching between my textbook PDF, scratch paper, a calculator and a translator, so I built NoteX, a Windows e-textbook reader that puts all of it on one page.

[GIF: demo_hw_en.gif]

- **Handwrite math and solve it**: write on the grid pad next to the page and press Solve. It handles equations, systems of equations, integrals, derivatives, limits and matrices. The handwriting recognition runs locally on your PC.
- **Annotate the PDF directly**: pen, highlighter, sticky notes, lasso to move or copy strokes.
- **Select text to translate**: drag over a sentence to translate it, and it works on text inside images too.
- **Reference window**: pin an earlier page with the formula you need while you work on a later one.
- Scratch paper, ask AI (bring your own Claude/Gemini key or a local Ollama model), mistake notebook, dark mode.

Free, no account, everything stays on your computer. Windows 10/11 only for now.

https://chriszhang.net/notex?ref=reddit

It's the first release, so I'd really appreciate bug reports and feature ideas.

---

## Show HN（Hacker News）

**Title**: Show HN: NoteX – A PDF textbook reader with handwritten math recognition and a CAS

**Text**:
NoteX is a Windows e-textbook reader for STEM students. You can write on the PDF, and handwritten math on the side pad gets recognized and evaluated (SymPy under the hood): equations, systems, integrals, limits, matrices.

Some technical notes:
- PySide6/Qt app. PDF rendering runs in a separate worker process (PyMuPDF), so the UI thread never blocks on rendering. Page turns use an OpenGL page-curl effect.
- Handwritten math recognition is an image-to-LaTeX transformer running locally with ONNX Runtime. I fine-tuned it on real plus synthetic handwriting and averaged checkpoints; it gets about 59% exact-match on 3,000 held-out MathWriting test expressions (greedy decoding). Corrections you make are remembered, and repeated ones are auto-applied.
- Ink rendering caches the page plus the committed strokes as a layer and only draws the live stroke on top. Frame time stays around 4 ms with 1,500 strokes on a page, compared with about 200 ms when everything was redrawn.
- Everything stays local: annotations live in SQLite next to the books.

https://chriszhang.net/notex?ref=hn

Feedback on the recognition and the UX is very welcome.

（註：發 Show HN 前，先確認上面的數字還是最新的，例如辨識率、毫秒數。HN 讀者會追問細節。）

---

## Product Hunt

- **Name**: NoteX
- **Tagline**（60 字元內）: Read, annotate and do the math on your textbook PDFs
- **Description**（260 字元內）: A free Windows e-textbook reader for STEM students. Write on PDFs, handwrite equations and get answers on the page, select text (even in images) to translate, and pin reference pages while you study. No account; your notes stay on your PC.
- **Topics**: Education, Productivity, Windows
- **Gallery**：`site/notex-og.png`、`media/demo_hw_en.gif`、`media/demo_translate_en.gif`，再加 2–3 張說明書裡的英文截圖（`spikes/out/guide/en/`）
- **First comment（作者留言）**: 說明為什麼做、現在能做什麼、接下來想做什麼，最後請大家給建議。

---

## AlternativeTo（https://alternativeto.net）

登記成以下軟體的替代品：**Xodo PDF**、**Drawboard PDF**、**GoodNotes**、**Notability**、**OneNote**。

- **分類**：Education、PDF Reader
- **標籤**：pdf-annotation、handwriting-recognition、math、textbook、free
- **一句話**：Free Windows textbook reader that solves handwritten math and translates selected text, right on the page.
