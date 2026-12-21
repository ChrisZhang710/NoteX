"""使用說明書的文字（tools/build_guide.py 用）。改了功能記得一起改這裡，再重跑 build_guide.py。

每頁：section（頁首的小標）、title、subtitle、shot（tools/guide_shots.py 的截圖名）、crop（截圖要留的範圍，
左上右下的比例）、items：（標題, 快捷鍵, 說明）。快捷鍵用兩個空白隔開會畫成兩顆鍵。
"""

from __future__ import annotations

GUIDE = {
    "zh_TW": {
        "doc_title": "NoteX 使用說明",
        "footer": "NoteX 使用說明",
        "cover": {
            "kicker": "使用說明",
            "tagline": "讀課本、寫筆記、算數學，都在同一頁。",
            "intro": "這本說明書也是一本書：可以直接在上面寫字、畫重點、選字翻譯，隨便試。"
                     "用滑鼠滾輪或 PageDown 翻頁，Ctrl+T 打開目錄。",
            "contents": "目錄",
            "meta": "版本 {version}　·　製作人 Chris Zhang　·　問題或 BUG 請寫信到 chris@chriszhang.net",
        },
        "start": {
            "section": "開始",
            "title": "一分鐘上手",
            "subtitle": "三個步驟就能開始在課本上寫筆記。",
            "steps": [
                ("把課本放上書櫃", "把 PDF 拖進 NoteX 的視窗，或按右上的「＋ 匯入」。EPUB 也可以。"),
                ("點封面打開", "書會停在上次讀到的地方。左上的「‹ 書櫃」回到書櫃。"),
                ("拿起筆就寫", "按 P 是鋼筆、H 是螢光筆、E 是橡皮擦。寫的東西自動存好，寫錯按 Ctrl+Z。"),
            ],
            "try_title": "在這裡試試看",
            "try_hint": "按 P 拿鋼筆，在框裡寫幾個字；再按 H，用螢光筆畫一條。寫壞了按 Ctrl+Z。",
        },
        "pages": [
            {
                "section": "書櫃", "title": "書櫃：你所有的課本", "subtitle": "匯入、分類、找書都在這裡。",
                "shot": "shelf", "crop": (0, 0, 1, 0.86), "inset": "shelves", "inset_at": "top",
                "items": [
                    ("匯入", "", "把 PDF、EPUB 拖進來，整個資料夾也行；或按「＋ 匯入」。同一本書不會匯入兩次。"),
                    ("分書櫃", "", "點上方的書櫃名稱，可以新增「數學」「論文」這類書櫃。書上按右鍵「移到書櫃」。"),
                    ("顏色標籤", "", "書上按右鍵「顏色標籤」貼上黃、藍、綠、紅、紫。左上的圓點可以只看某個顏色。"),
                    ("找書", "Ctrl+F", "右上的搜尋框找全部書櫃的書名和作者。"),
                    ("排序與清單", "", "「檢視」選單照最後開啟、書名、加入時間排序，也能換成清單。"),
                    ("右鍵還有", "", "更換封面、重新命名、設定印刷頁碼、匯出含筆記的 PDF、打包成一個檔分享。"),
                ],
            },
            {
                "section": "閱讀", "title": "讀書：翻頁、跳頁、對照", "subtitle": "像翻真的書，但更好找。",
                "shot": "reading", "crop": (0, 0, 1, 1),
                "items": [
                    ("翻頁", "PageDown", "滑鼠滾輪、空白鍵、方向鍵都能翻；底下的拉桿可以拉到任何一頁。"),
                    ("縮放", "Ctrl+滾輪", "Ctrl+0 適合頁面、Ctrl+2 適合寬度、Ctrl+3 裁掉白邊。"),
                    ("跳頁", "Ctrl+G", "直接打書上印的頁碼（237、xii 都行），不用自己換算；Alt+← 跳回剛剛那頁。"),
                    ("目錄與書籤", "Ctrl+T", "左邊側欄有目錄、書籤、筆記、錯題、搜尋。Ctrl+D 把這頁加入書籤。"),
                    ("參考小窗", "Ctrl+Shift+P", "把例題那頁變成小窗，一邊看一邊寫習題。可以浮動，也能停靠在書頁下方（上圖）。"),
                    ("紙色與方格紙", "Ctrl+Shift+G", "「顯示」選單換紙色：白紙、米白、護眼綠、夜間。Ctrl+Shift+G 在這頁後面插一張方格紙。"),
                ],
                "note": "翻頁動畫太慢或太快？「顯示」選單可以調整，也能關掉。",
            },
            {
                "section": "筆記", "title": "筆記：直接寫在課本上", "subtitle": "左邊的鉛筆盒就是你的筆袋，每支筆都有快捷鍵。",
                "shot": "notes", "crop": (0, 0, 1, 1), "inset": "picker",
                "items": [
                    ("鋼筆、螢光筆", "P  H", "顏色最後的「＋」打開調色盤：任何顏色、拉桿調粗細。螢光筆只能選淺色，不會蓋住字。"),
                    ("形狀校正、圖形", "S", "打開「直線」「圓」開關，畫得差不多就自動拉直、變圓。S 畫箭頭、方框。"),
                    ("橡皮擦", "E", "整筆擦，也能只擦一部分。"),
                    ("套索", "L", "圈起筆跡（或換「方形」拉框）就能搬、縮放、Delete；Ctrl+C、Ctrl+V 可以貼到別頁。"),
                    ("文字方塊、便利貼", "T  N", "打字，也能寫 LaTeX，例如 $\\frac{1}{s}$。便利貼收在頁邊，滑過去就展開。"),
                    ("截圖與錯題本", "Ctrl+Shift+S", "框一塊截圖，自動收進錯題本，之後點一下就回到那一頁。"),
                ],
                "note": "寫的東西都會自動存檔；Ctrl+Z 復原、Ctrl+Y 重做。",
            },
            {
                "section": "手寫計算", "title": "手寫計算：寫下算式就幫你算", "subtitle": "不用學 Python，也不用打 LaTeX。",
                "shot": "hw", "crop": (0, 0, 1, 1),
                "items": [
                    ("打開", "Ctrl+K", "右邊出現一張方格紙，用滑鼠或觸控筆寫算式。右鍵拖過去擦掉一筆。"),
                    ("算", "Enter", "「＝ 求值」算答案、「解」解方程式、「T/F」判斷真假。不確定就先按「辨識」看認得對不對。"),
                    ("會算的", "", "方程式、聯立方程式（用大括號）、積分、微分、極限、矩陣與向量、歐拉公式。"),
                    ("結果卡片", "", "每題一張卡：「貼到書頁」連算式一起貼上去，也可以「只貼答案」「複製」「改」。"),
                    ("認錯了就改", "", "直接改 LaTeX 再算。同一種錯改兩次，之後會自動改正（標題列「學習」可以關）。"),
                    ("書上的手寫也能算", "Ctrl+Shift+R", "在書頁上寫算式，用套索圈起來，再按 Ctrl+Shift+R。"),
                ],
                "note": "辨識和計算都在你的電腦上跑，不用網路，也不會上傳。",
            },
            {
                "section": "計算紙與 AI", "title": "計算紙與問 AI", "subtitle": "要算更複雜的，或想問「這段在講什麼」。",
                "shot": "math", "crop": (0, 0, 1, 1),
                "items": [
                    ("計算紙", "Ctrl+M", "一格一格的 Python 計算，內建 SymPy、NumPy、畫圖；變數一直留著。"),
                    ("執行", "Shift+Enter", "執行並跳到下一格；Ctrl+Enter 執行但留在原格；Ctrl+. 中斷。"),
                    ("筆記格、貼到書頁", "", "「＋ 筆記」寫 LaTeX 說明；每一格的結果都能「貼到書頁」。"),
                    ("問 AI", "Ctrl+J", "問這一頁的問題；Ctrl+Shift+A 框一塊截圖再問。"),
                    ("公式轉 LaTeX", "Ctrl+Shift+F", "框選書上的公式，轉成 LaTeX 或直接算。"),
                    ("AI 要先設定", "", "「顯示」→「AI 設定」：放 Claude 或 Gemini 的金鑰，或用本機的 Ollama（免費、離線）。"),
                ],
                "note": "計算紙跟著這本書存：下次打開，格子和結果都還在。",
            },
            {
                "section": "翻譯", "title": "選字翻譯", "subtitle": "看原文書卡住時，選起來就翻。",
                "shot": "translate", "crop": (0, 0, 1, 1),
                "items": [
                    ("選字就翻", "R", "拖過書上的字，放開就翻；中文一個字一個字選。Ctrl+C 複製選到的字。"),
                    ("查單字", "雙擊", "雙擊英文單字，列出詞性、音標，還有「劍橋字典」按鈕。"),
                    ("圖片裡的字", "", "從圖片或空白處拖一個框，先認出字再翻；直排的字、掃描版的書也行。"),
                    ("語言組合", "", "設定 → 翻譯，加入「日文 → 繁體中文」之類的組合，翻譯小窗右上切換。"),
                    ("要有網路", "", "翻譯用 Google 翻譯；認圖片裡的字用 Windows 內建的辨識，不用網路。"),
                    ("留下來", "", "譯文可以「存成便利貼」，跟著那一頁。"),
                ],
                "note": "翻譯時，選到的文字會傳給 Google 翻譯。",
            },
            {
                "section": "搜尋", "title": "搜尋", "subtitle": "找這一頁、找整本書，連你的筆記都找得到。",
                "shot": "search", "crop": (0, 0, 1, 1),
                "items": [
                    ("在此頁搜尋", "Ctrl+F", "右上出現搜尋列；Enter 下一個、Shift+Enter 上一個，換頁會自動重找。"),
                    ("搜尋整本書", "Ctrl+F  Ctrl+F", "再按一次 Ctrl+F（或按「整本書」），側欄列出整本書的結果，點一下就過去。"),
                    ("找你的筆記", "", "便利貼和文字方塊裡的字也找得到（📝）。"),
                    ("找手寫（前瞻功能）", "", "設定 → 前瞻功能，打開「搜尋手寫」，鋼筆寫的字也找得到（✍）；潦草的字可能認不到。"),
                    ("找書", "", "在書櫃按 Ctrl+F 搜尋書名和作者。"),
                    ("跳回來", "Alt+←", "跳到搜尋結果之後，Alt+← 回到原本那頁。"),
                ],
                "note": "找到的字會用黃色標在頁面上，目前這一個顏色比較深。",
            },
        ],
        "last": {
            "section": "設定", "title": "設定、快捷鍵、你的資料", "subtitle": "書櫃右上的「⚙ 設定」，或在書頁上按右鍵最下面。",
            "shot": "settings",
            "items": [
                ("外觀", "", "淺色、深色或跟著 Windows。深色時，計算紙和便利貼是米黃色的紙。"),
                ("語言", "", "繁體中文或 English，重新啟動後生效。"),
                ("字型、Python 套件", "", "匯入給文字方塊用的字型；幫計算紙裝額外的套件。"),
                ("你的資料", "", "書和筆記都在「文件\\NoteX 書櫃」，解除安裝不會刪掉。"),
                ("備份與分享", "", "書上按右鍵「打包成一個檔」，原檔、筆記、計算紙、錯題本都在裡面，拖回書櫃就能匯入。"),
            ],
            "keys_title": "快捷鍵",
            "keys": [
                ("V", "手形"), ("P", "鋼筆"), ("H", "螢光筆"), ("S", "圖形"), ("E", "橡皮擦"), ("L", "套索"),
                ("R", "選字翻譯"), ("T", "文字方塊"), ("N", "便利貼"), ("Ctrl+Z", "復原"), ("Ctrl+Y", "重做"),
                ("Ctrl+F", "搜尋"), ("Ctrl+G", "跳頁"), ("Ctrl+T", "側欄"), ("Ctrl+D", "書籤"), ("Ctrl+K", "手寫計算"),
                ("Ctrl+M", "計算紙"), ("Ctrl+J", "問 AI"), ("Ctrl+Shift+P", "參考小窗"), ("Ctrl+Shift+S", "截圖"),
                ("Ctrl+Shift+G", "方格紙"),
            ],
            "contact": "有問題或發現 BUG？寫信到 chris@chriszhang.net，附上截圖最好。",
        },
    },
    "en": {
        "doc_title": "NoteX Guide",
        "footer": "NoteX Guide",
        "cover": {
            "kicker": "Guide",
            "tagline": "Read your textbook, take notes and do the math, all on the same page.",
            "intro": "This guide is a book too: write on it, highlight it, translate it. "
                     "Scroll or press PageDown to turn pages, Ctrl+T for contents.",
            "contents": "Contents",
            "meta": "Version {version}  ·  Made by Chris Zhang  ·  Questions or bugs: chris@chriszhang.net",
        },
        "start": {
            "section": "Start",
            "title": "Get started in a minute",
            "subtitle": "Three steps and you are writing on your textbook.",
            "steps": [
                ("Put your book on the shelf", "Drag a PDF into the NoteX window, or click “+ Import” at the top right. EPUB works too."),
                ("Click the cover", "The book opens where you left off. “‹ Shelf” at the top left takes you back."),
                ("Pick up a pen", "P is the pen, H the highlighter, E the eraser. Everything saves itself; Ctrl+Z undoes a mistake."),
            ],
            "try_title": "Try it here",
            "try_hint": "Press P and write a few words in this box, then press H and highlight something. Ctrl+Z undoes.",
        },
        "pages": [
            {
                "section": "Shelf", "title": "The shelf: all your textbooks", "subtitle": "Import, organize and find books.",
                "shot": "shelf", "crop": (0, 0, 1, 0.86), "inset": "shelves", "inset_at": "top",
                "items": [
                    ("Import", "", "Drag in PDFs or EPUBs, even a whole folder, or click “+ Import”. The same book is never added twice."),
                    ("Shelves", "", "Click the shelf name at the top to add shelves like “Math” or “Papers”. Right-click a book: Move to shelf."),
                    ("Color tags", "", "Right-click a book: Color tag (yellow, blue, green, red, purple). The dots at the top left filter by color."),
                    ("Find a book", "Ctrl+F", "The search box at the top right searches titles and authors on every shelf."),
                    ("Sort and list", "", "The View menu sorts by last opened, title or date added, and switches to a list."),
                    ("Right-click also has", "", "Change cover, rename, printed page numbers, export a PDF with notes, pack into one file."),
                ],
            },
            {
                "section": "Reading", "title": "Reading: turn, jump, compare", "subtitle": "Like a real book, but easier to find things in.",
                "shot": "reading", "crop": (0, 0, 1, 1),
                "items": [
                    ("Turn pages", "PageDown", "Mouse wheel, Space and arrow keys all turn pages; drag the slider at the bottom to go anywhere."),
                    ("Zoom", "Ctrl+wheel", "Ctrl+0 fits the page, Ctrl+2 fits the width, Ctrl+3 trims white margins."),
                    ("Go to page", "Ctrl+G", "Type the number printed in the book (237 or xii). Alt+← jumps back."),
                    ("Contents and bookmarks", "Ctrl+T", "The side panel has contents, bookmarks, notes, mistakes and search. Ctrl+D bookmarks the page."),
                    ("Reference window", "Ctrl+Shift+P", "Keep the example page in a small window while you do the exercise. Float it or dock it under the page (above)."),
                    ("Paper and grid pages", "Ctrl+Shift+G", "The View menu changes the paper: white, cream, green or night. Ctrl+Shift+G inserts a grid page."),
                ],
                "note": "Page turns too slow or too fast? Adjust or turn off the animation in the View menu.",
            },
            {
                "section": "Notes", "title": "Notes: write right on the page", "subtitle": "The pencil case on the left holds your pens. Each has a key.",
                "shot": "notes", "crop": (0, 0, 1, 1), "inset": "picker",
                "items": [
                    ("Pen and highlighter", "P  H", "The “+” after the colors opens a palette with any color and a width slider. Highlighters stay light so text shows through."),
                    ("Shape fixing and shapes", "S", "Turn on Line or Circle and rough strokes snap straight or round. S draws arrows and boxes."),
                    ("Eraser", "E", "Erase whole strokes or just part of one."),
                    ("Lasso", "L", "Circle strokes (or drag a box) to move, resize or Delete them; Ctrl+C and Ctrl+V paste on other pages."),
                    ("Text boxes and sticky notes", "T  N", "Type text or LaTeX like $\\frac{1}{s}$. Sticky notes fold to the page edge and open on hover."),
                    ("Snips and mistakes", "Ctrl+Shift+S", "Snip a problem; it goes into your mistakes list, one click takes you back to the page."),
                ],
                "note": "Everything saves automatically. Ctrl+Z undoes, Ctrl+Y redoes.",
            },
            {
                "section": "Handwriting math", "title": "Handwriting math: write it, get the answer",
                "subtitle": "No Python, no LaTeX typing.",
                "shot": "hw", "crop": (0, 0, 1, 1),
                "items": [
                    ("Open", "Ctrl+K", "A grid pad opens on the right. Write with a mouse or pen; right-drag erases a stroke."),
                    ("Compute", "Enter", "“= Eval” gives the answer, “Solve” solves equations, “T/F” checks a statement. Not sure? “Recognize” first."),
                    ("What it can do", "", "Equations, systems of equations (with a brace), integrals, derivatives, limits, matrices and vectors, Euler’s formula."),
                    ("Result cards", "", "One card per problem: paste it on the page with the working, paste just the answer, copy or edit."),
                    ("Fix misreads", "", "Edit the LaTeX and compute again. Fix the same misread twice and it is fixed for you from then on (Learning menu)."),
                    ("Math written on the page", "Ctrl+Shift+R", "Write on the page, circle it with the lasso, press Ctrl+Shift+R."),
                ],
                "note": "Recognition and math run on your PC: no internet needed, nothing is uploaded.",
            },
            {
                "section": "Calc paper and AI", "title": "Calc paper and Ask AI", "subtitle": "For harder math, or “what is this paragraph saying?”",
                "shot": "math", "crop": (0, 0, 1, 1),
                "items": [
                    ("Calc paper", "Ctrl+M", "Python cells with SymPy, NumPy and plotting built in; variables stay around."),
                    ("Run", "Shift+Enter", "Runs and moves to the next cell; Ctrl+Enter runs in place; Ctrl+. stops."),
                    ("Note cells, paste to page", "", "“+ Note” adds a LaTeX note; any cell’s result can be pasted on the page."),
                    ("Ask AI", "Ctrl+J", "Ask about this page; Ctrl+Shift+A snips a region and asks about it."),
                    ("Formula to LaTeX", "Ctrl+Shift+F", "Snip a formula in the book and turn it into LaTeX, or compute it."),
                    ("Set up AI first", "", "View → AI settings: a Claude or Gemini key, or Ollama on your own PC (free, offline)."),
                ],
                "note": "The calc paper is saved with the book: its cells and results are there next time.",
            },
            {
                "section": "Translate", "title": "Select to translate", "subtitle": "Stuck on a sentence? Select it.",
                "shot": "translate", "crop": (0, 0, 1, 1),
                "items": [
                    ("Select and translate", "R", "Drag over text and let go to translate; Chinese selects one character at a time. Ctrl+C copies."),
                    ("Look up a word", "Double-click", "Double-click an English word for part of speech, pronunciation and a Cambridge Dictionary button."),
                    ("Text in pictures", "", "Drag a box from a picture or blank space: the text is read first, then translated. Vertical text and scans work too."),
                    ("Language pairs", "", "Settings → Translate: add pairs like Japanese → English, then switch at the top right of the translation."),
                    ("Needs internet", "", "Translation uses Google Translate; reading text in pictures uses Windows and works offline."),
                    ("Keep it", "", "“Save as sticky note” keeps the translation on that page."),
                ],
                "note": "When you translate, the selected text is sent to Google Translate.",
            },
            {
                "section": "Search", "title": "Search", "subtitle": "This page, the whole book, even your own notes.",
                "shot": "search", "crop": (0, 0, 1, 1),
                "items": [
                    ("Find on this page", "Ctrl+F", "A search bar opens at the top right; Enter for next, Shift+Enter for previous. It searches again when you turn the page."),
                    ("Search the whole book", "Ctrl+F  Ctrl+F", "Press Ctrl+F again (or “Whole book”) to list hits in the side panel; click one to go there."),
                    ("Your notes", "", "Text in sticky notes and text boxes is found too (📝)."),
                    ("Handwriting (experimental)", "", "Settings → Experimental → Search handwriting finds your pen writing too (✍). Messy writing may be missed."),
                    ("Find a book", "", "On the shelf, Ctrl+F searches titles and authors."),
                    ("Jump back", "Alt+←", "After jumping to a hit, Alt+← returns to where you were."),
                ],
                "note": "Hits are marked in yellow on the page; the current one is darker.",
            },
        ],
        "last": {
            "section": "Settings", "title": "Settings, keys, your data", "subtitle": "“⚙ Settings” at the top right of the shelf, or right-click a page.",
            "shot": "settings",
            "items": [
                ("Appearance", "", "Light, dark or follow Windows. In dark mode the calc paper and sticky notes use cream paper."),
                ("Language", "", "English or 繁體中文, after a restart."),
                ("Fonts, Python packages", "", "Import fonts for text boxes; install extra packages for the calc paper."),
                ("Your data", "", "Books and notes live in “Documents\\NoteX 書櫃”. Uninstalling keeps them."),
                ("Back up and share", "", "Right-click a book → Pack into one file: the book, notes, calc paper and mistakes. Drag it onto a shelf to import."),
            ],
            "keys_title": "Keyboard shortcuts",
            "keys": [
                ("V", "Hand"), ("P", "Pen"), ("H", "Highlighter"), ("S", "Shapes"), ("E", "Eraser"), ("L", "Lasso"),
                ("R", "Select & translate"), ("T", "Text box"), ("N", "Sticky note"), ("Ctrl+Z", "Undo"), ("Ctrl+Y", "Redo"),
                ("Ctrl+F", "Search"), ("Ctrl+G", "Go to page"), ("Ctrl+T", "Side panel"), ("Ctrl+D", "Bookmark"),
                ("Ctrl+K", "Handwriting math"), ("Ctrl+M", "Calc paper"), ("Ctrl+J", "Ask AI"),
                ("Ctrl+Shift+P", "Reference window"), ("Ctrl+Shift+S", "Snip"), ("Ctrl+Shift+G", "Grid page"),
            ],
            "contact": "Questions or found a bug? Write to chris@chriszhang.net, a screenshot helps.",
        },
    },
}

# 安裝檔輪播（安裝時顯示）：標題、一句話、截圖、截圖要留的範圍
SLIDES = {
    "zh_TW": [
        ("直接寫在課本上", "鋼筆、螢光筆、便利貼、LaTeX 文字方塊，全部自動存檔。", "notes", (0.03, 0.08, 0.75, 0.62)),
        ("手寫算式，馬上算", "方程式、聯立、積分、矩陣都會算，結果一鍵貼回書頁。", "hw", (0.69, 0.06, 1.0, 0.94)),
        ("選字就翻譯", "拖過去就翻，連圖片裡的字都認得。", "translate", (0.32, 0.08, 0.72, 0.66)),
        ("例題、習題對照看", "參考小窗把另一頁放在旁邊，可以停靠在書頁下方。", "reading", (0.28, 0.06, 1.0, 0.9)),
        ("書櫃幫你整理", "分書櫃、貼顏色、找書，一下就找到。", "shelf", (0.0, 0.0, 1.0, 0.45)),
    ],
    "en": [
        ("Write right on the page", "Pens, highlighters, sticky notes and LaTeX boxes, all saved for you.", "notes", (0.03, 0.08, 0.75, 0.62)),
        ("Handwrite math, get answers", "Equations, systems, integrals and matrices, pasted back on the page.", "hw", (0.69, 0.06, 1.0, 0.94)),
        ("Select to translate", "Drag over a sentence, even text inside pictures.", "translate", (0.32, 0.08, 0.72, 0.66)),
        ("Examples side by side", "Keep another page in a reference window, floating or docked.", "reading", (0.28, 0.06, 1.0, 0.9)),
        ("A tidy shelf", "Shelves, color tags and search find any book fast.", "shelf", (0.0, 0.0, 1.0, 0.45)),
    ],
}
