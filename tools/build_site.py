"""產生 NoteX 的介紹與下載網頁：site/index.html，單一檔案（圖片都內嵌），中英兩版可切換。

用法：.venv\\Scripts\\python tools\\build_site.py
截圖沿用使用說明書的（spikes/out/guide/<語言>/，tools/build_guide.py 產生）；沒有的話先跑 build_guide.py。
語言：第一次依瀏覽器語言（zh 開頭用中文），右上角可切換並記住（localStorage）。
"""

from __future__ import annotations

import base64
import html
import json
import sys
from urllib.parse import quote
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from notex import __version__  # noqa: E402

SHOTS = ROOT / "spikes" / "out" / "guide"
OUT = ROOT / "site" / "notex.html"          # 放在 chriszhang.net 根目錄（GitHub Pages），網址 /notex
OG = ROOT / "site" / "notex-og.png"          # 連結預覽圖：要跟 notex.html 一起上傳到同一個資料夾
SITE_URL = "https://chriszhang.net/notex"
OG_URL = "https://chriszhang.net/notex-og.png"
# 網站統計（GoatCounter，免費、不用 cookie 同意視窗）：到 goatcounter.com 註冊後把代號填這裡（例如 "chriszhang"），
# 下載按鈕的點擊也會記成事件「download」。空字串＝不放統計。
GOATCOUNTER = ""
# 公開分享的 Google 雲端硬碟檔案，confirm=t 跳過「無法掃描病毒」那一頁（檔案太大時 Google 會擋一下）
DOWNLOAD = "https://github.com/ChrisZhang710/chriszhang/releases/download/release-0.1.0/NoteX-Setup-0.1.0.exe"   # GitHub Releases（2026-12-22 換掉 Google 雲端硬碟）
SIZE_MB = 291
# Linux 版（packaging/linux/build.sh）：跟 Windows 安裝檔放在同一個 GitHub Release
RELEASE = DOWNLOAD.rsplit("/", 1)[0]
LINUX = [("AppImage", f"{RELEASE}/NoteX-{__version__}-x86_64.AppImage", 363),
         (".deb", f"{RELEASE}/notex_{__version__}_amd64.deb", 322)]
CONTACT = "chris@chriszhang.net"


def encode(img: QImage, fmt: str = "webp", quality: int = 82) -> str:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, fmt, quality)
    mime = {"webp": "image/webp", "png": "image/png", "jpg": "image/jpeg"}[fmt]
    return f"data:{mime};base64,{base64.b64encode(bytes(data)).decode()}"


def shot(lang: str, name: str, width: int = 1200, box=None) -> str:
    path = SHOTS / lang / f"{name}.png"
    if not path.exists():
        raise SystemExit(f"找不到 {path}：先跑 tools\\build_guide.py")
    img = QImage(str(path))
    if box:
        x0, y0, x1, y1 = box
        img = img.copy(int(x0 * img.width()), int(y0 * img.height()),
                       int((x1 - x0) * img.width()), int((y1 - y0) * img.height()))
    if img.width() > width:
        img = img.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
    return encode(img)


def t(zh: str, en: str) -> str:
    """一段兩種語言：CSS 依 <html data-lang> 只顯示一種。"""
    return f'<span data-l="zh">{zh}</span><span data-l="en">{en}</span>'


def pic(name: str, alt_zh: str, alt_en: str, cls: str = "", box=None, width: int = 1200) -> str:
    out = []
    for lang, code, alt in (("zh", "zh_TW", alt_zh), ("en", "en", alt_en)):
        out.append(f'<img data-l="{lang}" class="{cls}" src="{shot(code, name, width, box)}" '
                   f'alt="{html.escape(alt)}" loading="lazy">')
    return "".join(out)


FEATURES = [
    # (截圖, 裁切, 中標題, 英標題, 中說明, 英說明, [(中, 英) 重點])
    ("notes", None, "直接寫在課本上", "Write right on the page",
     "鋼筆、螢光筆、橡皮擦、圖形、套索都在左邊的鉛筆盒，每支筆都有快捷鍵。寫的東西自動存檔，Ctrl+Z 隨時復原。",
     "Pens, highlighters, eraser, shapes and lasso live in the pencil case on the left, each with a key. "
     "Everything saves itself; Ctrl+Z undoes.",
     [("任何顏色、拉桿調粗細；螢光筆只能選淺色，不會蓋住字", "Any color and a width slider; highlighters stay light so text shows through"),
      ("畫歪的直線、圓、方框自動拉正", "Rough lines, circles and boxes snap into shape"),
      ("文字方塊與便利貼支援 LaTeX", "Text boxes and sticky notes support LaTeX"),
      ("一頁寫上千筆也一樣順", "Stays smooth even with thousands of strokes on a page")]),
    ("hw", None, "手寫算式，馬上算", "Handwrite math, get the answer",
     "在方格紙上寫算式，按「＝」求值、「解」解方程式、「T/F」判斷真假。辨識和計算都在你的電腦上跑，不用網路。",
     "Write on the grid pad, then press = to evaluate, Solve for equations, or T/F to check a statement. "
     "Recognition and math run on your PC, offline.",
     [("方程式、聯立方程式、積分、微分、極限", "Equations, systems, integrals, derivatives and limits"),
      ("矩陣、向量、歐拉公式", "Matrices, vectors and Euler's formula"),
      ("結果一鍵貼回書頁，連算式一起", "Paste the result back onto the page with one click"),
      ("認錯了就改，同一種錯改兩次之後自動改正", "Fix a misread once or twice and it learns")]),
    ("translate", None, "選字就翻譯", "Select to translate",
     "拖過一段文字放開就翻，中文可以一個字一個字選。圖表、掃描版的字也能框起來翻。",
     "Drag across text and let go to translate; Chinese can be selected one character at a time. "
     "Text inside figures and scans works too: just draw a box.",
     [("中翻英、英翻中，也能設定日文等其他語言", "Chinese ↔ English, plus Japanese and more"),
      ("英文單字附詞性、音標，一鍵查劍橋字典", "Words show part of speech, pronunciation and a Cambridge Dictionary link"),
      ("譯文可以存成便利貼留在那一頁", "Keep a translation as a sticky note on the page")]),
    ("math", None, "計算紙與問 AI", "Calc paper and Ask AI",
     "右邊的計算紙是一格一格的 Python，內建 SymPy、NumPy 和畫圖。卡住了就問 AI：可以附上整頁或截一塊圖。",
     "The calc paper is Python in cells, with SymPy, NumPy and plotting built in. "
     "Stuck? Ask AI, with the whole page or a snip attached.",
     [("拉氏轉換、矩陣、畫圖，結果可以貼到書頁", "Laplace transforms, matrices and plots, pasted onto the page"),
      ("AI 可用 Claude、Gemini，或免費離線的 Ollama", "Use Claude, Gemini, or Ollama for free and offline"),
      ("計算紙跟著書存，下次打開都還在", "The calc paper is saved with the book")]),
    ("reading", None, "像讀真的書，但更好找", "Reads like a book, finds like a computer",
     "翻頁有紙張捲起的動畫，目錄、書籤都在左邊。看習題時，把例題放在參考小窗對照。",
     "Pages curl when you turn them; contents and bookmarks sit on the left. "
     "Keep the worked example open in a reference window while you do the exercise.",
     [("打課本上印的頁碼就能跳頁", "Jump by the page number printed in the book"),
      ("搜尋整本書，連自己的筆記都找得到", "Search the whole book, including your own notes"),
      ("白紙、米白、護眼綠、夜間四種紙色", "White, cream, green or night paper")]),
    ("shelf", (0, 0, 1, 0.86), "你所有的課本，一個書櫃", "All your textbooks on one shelf",
     "把 PDF、EPUB 拖進來就放上書櫃。分成「數學」「論文」等書櫃，貼顏色標籤，打書名馬上找到。",
     "Drag in PDFs and EPUBs. Sort them into shelves like Math or Papers, tag them with colors, "
     "and find any book by typing its title.",
     [("記住每本書讀到哪裡", "Remembers where you stopped in every book"),
      ("匯出含筆記的 PDF", "Export a PDF with your notes"),
      ("整本書連筆記打包成一個檔，拖回書櫃就能匯入", "Pack a book and all its notes into one file to share")]),
]

# 給搜尋引擎的結構化資料（Google 可能顯示成「軟體」摘要）
LD = {
    "@context": "https://schema.org", "@type": "SoftwareApplication", "name": "NoteX",
    "operatingSystem": "Windows 10, Windows 11, Linux", "applicationCategory": "EducationalApplication",
    "softwareVersion": __version__, "fileSize": f"{SIZE_MB}MB", "url": SITE_URL, "downloadUrl": DOWNLOAD,
    "image": OG_URL, "inLanguage": ["zh-TW", "en"],
    "description": "給理工科學生的 Windows 電子課本閱讀器：在 PDF 上寫筆記、手寫算式馬上算、選字就翻譯。",
    "offers": {"@type": "Offer", "price": "0", "priceCurrency": "TWD"},
    "author": {"@type": "Person", "name": "Chris Zhang", "email": CONTACT},
}

FAQ = [
    ("要錢嗎？", "Is it free?", "免費。", "Yes."),
    ("我的書和筆記存在哪？", "Where are my books and notes stored?",
     "都在你自己的電腦：「文件\\NoteX 書櫃」。解除安裝不會刪掉它們。",
     "On your own PC, in Documents\\NoteX 書櫃. Uninstalling does not delete them."),
    ("需要網路嗎？", "Does it need the internet?",
     "讀書、寫筆記、手寫計算、計算紙都不用。翻譯會用到 Google 翻譯，問 AI 看你選哪一家（Ollama 可以完全離線）。",
     "Reading, notes, handwriting math and the calc paper all work offline. Translation uses Google Translate; "
     "Ask AI depends on the service you pick (Ollama runs fully offline)."),
    ("Windows 說「已保護您的電腦」怎麼辦？", "Windows says it protected my PC. Now what?",
     "因為安裝檔沒有付費的程式碼簽章。按「其他資訊」再按「仍要執行」就可以安裝。",
     "The installer is not code-signed yet. Click More info, then Run anyway."),
    ("怎麼開始？", "How do I get started?",
     "裝好後第一次打開，書櫃上有一本「使用說明」，它也是一本書，可以直接在上面練習。",
     "The first time you open NoteX, a Guide is waiting on your shelf. It is a book too, so you can practice on it."),
    ("遇到問題或 BUG？", "Found a problem or a bug?",
     f'寫信到 <a href="mailto:{CONTACT}">{CONTACT}</a>，附上截圖和版本號最好。',
     f'Email <a href="mailto:{CONTACT}">{CONTACT}</a>; a screenshot and the version number help.'),
]

CSS = r"""
:root{--navy:#0B1B3A;--blue:#1450C8;--accent:#0A6CF5;--gold:#F5C542;--ink:#1D1D1F;--ink2:#5A5F66;
--bg:#F6F7F9;--card:#fff;--line:#E3E6EB;--r:18px}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;font-family:"Segoe UI","Microsoft JhengHei UI","Microsoft JhengHei","PingFang TC","Noto Sans TC",system-ui,sans-serif;
color:var(--ink);background:var(--bg);line-height:1.65;-webkit-font-smoothing:antialiased}
[data-lang="zh"] [data-l="en"],[data-lang="en"] [data-l="zh"]{display:none!important}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:1160px;margin:0 auto;padding:0 28px}
/* 上方列 */
nav{position:sticky;top:0;z-index:10;background:rgba(11,27,58,.86);backdrop-filter:saturate(1.4) blur(14px);
-webkit-backdrop-filter:saturate(1.4) blur(14px);border-bottom:1px solid rgba(255,255,255,.08)}
nav .wrap{display:flex;align-items:center;gap:26px;height:62px}
.brand{display:flex;align-items:center;gap:10px;color:#fff;font-weight:700;font-size:19px;letter-spacing:.2px}
.brand img{width:32px;height:32px}
.brand:hover{text-decoration:none}
nav .links{display:flex;gap:22px;margin-left:auto}
nav .links a{color:rgba(255,255,255,.82);font-size:15px}
nav .links a:hover{color:#fff;text-decoration:none}
.lang{display:flex;border:1px solid rgba(255,255,255,.28);border-radius:999px;overflow:hidden}
.lang button{all:unset;cursor:pointer;color:rgba(255,255,255,.75);font-size:13px;padding:5px 12px}
.lang button[aria-pressed="true"]{background:#fff;color:var(--navy);font-weight:600}
.navdl{background:var(--gold);color:var(--navy)!important;font-weight:700;padding:7px 16px;border-radius:999px;font-size:14px}
.navdl:hover{text-decoration:none;filter:brightness(1.05)}
/* 首屏 */
.hero{position:relative;overflow:hidden;color:#fff;
background:linear-gradient(135deg,var(--navy) 0%,#123A8C 58%,var(--blue) 100%)}
.hero::before{content:"";position:absolute;inset:0;opacity:.55;
background-image:linear-gradient(rgba(255,255,255,.06) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.06) 1px,transparent 1px);
background-size:28px 28px}
.hero::after{content:"";position:absolute;right:-10%;top:-30%;width:70%;height:120%;
background:radial-gradient(closest-side,rgba(80,160,255,.35),transparent);pointer-events:none}
.hero .wrap{position:relative;z-index:1;display:grid;grid-template-columns:1fr 1.15fr;gap:48px;align-items:center;padding-top:84px;padding-bottom:96px}
.hero h1{font-size:clamp(52px,7vw,84px);line-height:1;margin:0 0 22px;letter-spacing:-1px}
.mark{position:relative;display:inline-block;z-index:0}
.mark::after{content:"";position:absolute;left:2%;right:2%;bottom:.02em;height:.16em;background:var(--gold);border-radius:99px;z-index:-1;transform:rotate(-1deg)}
.hero .tag{font-size:clamp(22px,2.6vw,30px);font-weight:600;margin:0 0 14px}
.hero .sub{font-size:17px;color:rgba(255,255,255,.8);margin:0 0 34px;max-width:30em}
.btn{display:inline-flex;align-items:center;gap:12px;background:var(--gold);color:var(--navy);font-weight:700;font-size:18px;
padding:15px 28px;border-radius:14px;box-shadow:0 10px 30px rgba(245,197,66,.28);transition:transform .15s,box-shadow .15s}
.btn:hover{text-decoration:none;transform:translateY(-2px);box-shadow:0 14px 36px rgba(245,197,66,.38)}
.btn svg{width:22px;height:22px}
.meta{margin-top:14px;font-size:14px;color:rgba(255,255,255,.66)}
.shot-hero{position:relative}
.shot-hero img{width:100%;border-radius:14px;transform:perspective(1600px) rotateY(-9deg) rotateX(3deg);
box-shadow:0 40px 80px rgba(0,0,0,.45),0 0 0 1px rgba(255,255,255,.18);display:block}
.chips{display:flex;flex-wrap:wrap;gap:10px;margin-top:30px}
.chip{font-size:13px;padding:6px 12px;border-radius:999px;background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.16);color:rgba(255,255,255,.88)}
/* 功能 */
section{padding:96px 0}
.kicker{color:var(--accent);font-weight:700;font-size:14px;letter-spacing:1.5px;text-transform:uppercase;margin:0 0 10px}
h2{font-size:clamp(30px,3.6vw,42px);line-height:1.2;margin:0 0 16px;letter-spacing:-.3px}
.lead{font-size:18px;color:var(--ink2);max-width:40em;margin:0}
.feature{display:grid;grid-template-columns:1.35fr 1fr;gap:56px;align-items:center;margin-top:88px}
.feature:nth-child(even){grid-template-columns:1fr 1.35fr}
.feature:nth-child(even) .fig{order:2}
.fig img{width:100%;display:block;border-radius:14px;box-shadow:0 24px 60px rgba(16,32,64,.16),0 0 0 1px var(--line)}
.feature h3{font-size:30px;margin:0 0 12px;line-height:1.25}
.feature p{color:var(--ink2);font-size:17px;margin:0 0 18px}
.feature ul{list-style:none;padding:0;margin:0}
.feature li{position:relative;padding-left:30px;margin:10px 0;font-size:16px}
.feature li::before{content:"";position:absolute;left:0;top:.5em;width:16px;height:10px;border-left:3px solid var(--accent);border-bottom:3px solid var(--accent);transform:rotate(-45deg) translateY(-3px)}
.num{display:inline-block;font-weight:800;color:#fff;background:var(--accent);border-radius:8px;font-size:14px;padding:2px 9px;margin-bottom:12px}
/* 更多 */
.more{background:#fff;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:20px;margin-top:44px}
.cell{background:var(--bg);border-radius:var(--r);padding:24px;border:1px solid var(--line)}
.cell b{display:block;font-size:17px;margin-bottom:6px}
.cell span{color:var(--ink2);font-size:15px}
.ico{width:40px;height:40px;border-radius:12px;background:#E7F0FF;color:var(--accent);display:grid;place-items:center;font-size:20px;margin-bottom:14px}
/* 下載 */
.dl{background:linear-gradient(135deg,var(--navy),#143F96);color:#fff;position:relative;overflow:hidden}
.dl::before{content:"";position:absolute;inset:0;opacity:.5;
background-image:linear-gradient(rgba(255,255,255,.06) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.06) 1px,transparent 1px);background-size:28px 28px}
.dl .wrap{position:relative}
.dl h2{color:#fff}
.dl .lead{color:rgba(255,255,255,.78)}
.dlbox{display:grid;grid-template-columns:1fr 1.2fr;gap:44px;margin-top:44px;align-items:start}
.card{background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.16);border-radius:22px;padding:34px}
.card .icon{width:84px;height:84px;margin-bottom:18px}
.card h3{margin:0 0 6px;font-size:26px}
.card .meta{margin:0 0 24px}
.linux{margin-top:40px;padding:28px 32px;border-radius:22px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.14)}
.lhead{display:flex;gap:18px;align-items:flex-start}
.lhead svg{width:42px;height:42px;flex:none;color:#fff;opacity:.9;margin-top:2px}
.lhead h3{margin:0 0 4px;font-size:22px}
.lhead p{margin:0;color:rgba(255,255,255,.72);font-size:15px}
.lbtns{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0 16px 60px}
.lbtn{display:inline-flex;align-items:baseline;gap:10px;padding:11px 20px;border-radius:12px;border:1.5px solid var(--gold);color:#fff;text-decoration:none;transition:background .2s,transform .2s}
.lbtn:hover{background:rgba(245,197,66,.14);transform:translateY(-2px)}
.lbtn b{font-size:16px}.lbtn span{font-size:13px;color:rgba(255,255,255,.65)}
.lhow{margin-left:60px;font-size:14px;color:rgba(255,255,255,.78)}
.lhow p{margin:6px 0}
.lhow code{display:inline-block;margin-left:6px;padding:2px 8px;border-radius:6px;background:rgba(0,0,0,.28);font-family:Consolas,monospace;font-size:13px;color:#fff;word-break:break-all}
.meta a{color:inherit}
.req{margin:26px 0 0;padding:0;list-style:none;font-size:15px;color:rgba(255,255,255,.8)}
.req li{padding:7px 0;border-top:1px solid rgba(255,255,255,.12)}
.req li b{display:inline-block;min-width:7em;color:#fff;font-weight:600}
.steps{counter-reset:s;list-style:none;margin:0;padding:0}
.steps li{counter-increment:s;position:relative;padding:0 0 26px 58px}
.steps li::before{content:counter(s);position:absolute;left:0;top:0;width:38px;height:38px;border-radius:50%;background:var(--gold);color:var(--navy);font-weight:800;display:grid;place-items:center}
.steps b{display:block;font-size:18px;margin-bottom:2px}
.steps span{color:rgba(255,255,255,.78);font-size:15px}
/* 常見問題 */
.faq{max-width:820px}
details{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px 22px;margin:12px 0}
summary{cursor:pointer;font-weight:600;font-size:17px;list-style:none;display:flex;justify-content:space-between;gap:16px}
summary::-webkit-details-marker{display:none}
summary::after{content:"+";color:var(--accent);font-size:22px;line-height:1;transition:transform .2s}
details[open] summary::after{transform:rotate(45deg)}
details p{margin:12px 0 0;color:var(--ink2)}
footer{padding:40px 0;color:var(--ink2);font-size:14px;border-top:1px solid var(--line)}
footer .wrap{display:flex;flex-wrap:wrap;gap:8px 22px;justify-content:space-between}
/* ---- 動畫：有 JS 才把要浮現的東西先藏起來（沒 JS 照樣全部看得到）---- */
@keyframes up{from{opacity:0;transform:translateY(26px)}to{opacity:1;transform:none}}
@keyframes pop{0%{opacity:0;transform:scale(.6)}70%{transform:scale(1.08)}100%{opacity:1;transform:none}}
@keyframes underline{from{transform:rotate(-1deg) scaleX(0)}to{transform:rotate(-1deg) scaleX(1)}}
@keyframes float{0%,100%{transform:translateY(0)}50%{transform:translateY(-12px)}}
@keyframes shine{0%{left:-60%}60%,100%{left:130%}}
@keyframes draw{to{stroke-dashoffset:0}}
@keyframes glow{0%,100%{opacity:.55}50%{opacity:.9}}
.js .hero .in{opacity:0;animation:up .8s cubic-bezier(.2,.7,.2,1) forwards}
.mark::after{transform-origin:left center;transform:rotate(-1deg)}
.js .mark::after{transform:rotate(-1deg) scaleX(0);animation:underline .7s .55s cubic-bezier(.6,0,.2,1) forwards}
.hero::after{animation:glow 7s ease-in-out infinite}
.shot-hero{animation:float 7s ease-in-out 1.4s infinite}
.btn{position:relative;overflow:hidden}
.btn::after{content:"";position:absolute;top:0;bottom:0;width:40%;left:-60%;
background:linear-gradient(100deg,transparent,rgba(255,255,255,.55),transparent);transform:skewX(-18deg);animation:shine 4.5s 1.6s infinite}
.integral{position:absolute;right:4%;top:8%;height:84%;z-index:0;pointer-events:none;opacity:.22}
.integral path{fill:none;stroke:#fff;stroke-width:5;stroke-linecap:round;stroke-dasharray:1200;stroke-dashoffset:1200;animation:draw 2.6s .4s ease-in-out forwards}
.js .reveal{opacity:0;transform:translateY(34px);transition:opacity .8s cubic-bezier(.2,.7,.2,1),transform .8s cubic-bezier(.2,.7,.2,1);transition-delay:var(--d,0s)}
.js .reveal.from-left{transform:translateX(-46px)}
.js .reveal.from-right{transform:translateX(46px)}
.js .reveal.zoom{transform:scale(.94)}
.js .reveal.shown{opacity:1;transform:none}
.js .steps li.reveal.shown::before{animation:pop .5s var(--d,0s) both}
.fig img{transition:transform .5s cubic-bezier(.2,.7,.2,1),box-shadow .5s}
.fig:hover img{transform:translateY(-6px) scale(1.015);box-shadow:0 34px 80px rgba(16,32,64,.22),0 0 0 1px var(--line)}
.cell{transition:transform .3s,box-shadow .3s,border-color .3s}
.cell:hover{transform:translateY(-4px);box-shadow:0 16px 36px rgba(16,32,64,.1);border-color:#C9D8F5}
.js .feature li{opacity:0;transform:translateX(14px);transition:opacity .5s,transform .5s}
.js .feature .shown li{opacity:1;transform:none}
.js .feature .shown li:nth-child(1){transition-delay:.25s}.js .feature .shown li:nth-child(2){transition-delay:.37s}
.js .feature .shown li:nth-child(3){transition-delay:.49s}.js .feature .shown li:nth-child(4){transition-delay:.61s}
#bar{position:fixed;left:0;top:0;height:3px;width:100%;background:var(--gold);transform-origin:left;transform:scaleX(0);z-index:20}
.fade{animation:up .45s ease both}
@media (prefers-reduced-motion:reduce){
 *,*::before,*::after{animation:none!important;transition:none!important}
 .js .reveal,.js .hero .in,.js .feature li{opacity:1!important;transform:none!important}
 .js .mark::after{transform:rotate(-1deg)!important}
 .integral path{stroke-dashoffset:0}
}
@media (max-width:900px){
 .hero .wrap,.feature,.feature:nth-child(even),.dlbox{grid-template-columns:1fr}
 .lbtns,.lhow{margin-left:0}
 .feature:nth-child(even) .fig{order:0}
 .grid{grid-template-columns:1fr 1fr}
 nav .links{display:none}
 .lang{margin-left:auto}
 .shot-hero img{transform:none}
 .integral{display:none}
 section{padding:72px 0}
}
@media (max-width:560px){.grid{grid-template-columns:1fr}.navdl{display:none}}
"""

DL_ICON = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" '
           'stroke-linejoin="round"><path d="M12 3v12"/><path d="m6 10 6 6 6-6"/><path d="M4 20h16"/></svg>')

MORE = [
    ("✂", "截圖與錯題本", "Snips and mistakes", "框一塊題目，自動收進錯題本，點一下回到那一頁。",
     "Snip a problem; it goes into your mistakes list and takes you back to the page."),
    ("◐", "深色模式", "Dark mode", "介面淺色、深色或跟著 Windows；深色時紙張是柔和的米黃色。",
     "Light, dark or follow Windows; in dark mode the paper turns a soft cream."),
    ("#", "印刷頁碼", "Printed page numbers", "Ctrl+G 打課本上印的頁碼就跳過去，羅馬數字也行。",
     "Ctrl+G jumps by the number printed in the book, Roman numerals included."),
    ("⇩", "匯出與分享", "Export and share", "匯出含劃記的 PDF，或把書和筆記打包成一個檔給同學。",
     "Export a PDF with your marks, or pack the book and notes into one file for a classmate."),
    ("A", "中文、英文介面", "Chinese and English", "設定裡切換介面語言，也能匯入自己的字型。",
     "Switch the interface language in Settings, and import your own fonts."),
    ("⌘", "每個功能都有快捷鍵", "A key for everything", "P 鋼筆、H 螢光筆、Ctrl+K 手寫計算，完整列表在使用說明。",
     "P for pen, H for highlighter, Ctrl+K for handwriting math; the Guide lists them all."),
]


def build() -> str:
    from build_icon import draw

    icon = encode(draw(256), "png")
    feats = []
    for i, (name, box, tz, te, dz, de, points) in enumerate(FEATURES, 1):
        lis = "".join(f"<li>{t(z, e)}</li>" for z, e in points)
        feats.append(f"""
    <div class="feature">
      <div class="fig reveal {"from-left" if i % 2 else "from-right"}">{pic(name, tz, te, box=box)}</div>
      <div class="reveal" style="--d:.15s"><span class="num">0{i}</span><h3>{t(tz, te)}</h3><p>{t(dz, de)}</p><ul>{lis}</ul></div>
    </div>""")
    more = "".join(f'<div class="cell reveal" style="--d:{(k % 3) * .1:.1f}s"><div class="ico">{ic}</div><b>{t(z, e)}</b><span>{t(dz, de)}</span></div>'
                   for k, (ic, z, e, dz, de) in enumerate(MORE))
    faq = "".join(f"<details class=\"reveal\" style=\"--d:{k * .06:.2f}s\"><summary>{t(qz, qe)}</summary><p>{t(az, ae)}</p></details>" for k, (qz, qe, az, ae) in enumerate(FAQ))
    meta = t(f"版本 {__version__} · {SIZE_MB} MB · Windows 10／11（64 位元）· 也有 <a href=\"#linux\">Linux 版</a>",
             f"Version {__version__} · {SIZE_MB} MB · Windows 10/11 (64-bit) · also on <a href=\"#linux\">Linux</a>")
    analytics = (f'\n<script data-goatcounter="https://{GOATCOUNTER}.goatcounter.com/count" async src="https://gc.zgo.at/count.js"></script>'
                 if GOATCOUNTER else "")
    click = ' data-goatcounter-click="download"' if GOATCOUNTER else ""
    click_linux = click.replace('"download"', '"download-linux"')
    linux_btns = "".join(
        f'<a class="lbtn" href="{html.escape(url)}" rel="noopener"{click_linux}><b>{name}</b><span>{mb} MB</span></a>'
        for name, url, mb in LINUX)
    download = f'<a class="btn" href="{html.escape(DOWNLOAD)}" rel="noopener"{click}>{DL_ICON}{t("免費下載 Windows 版", "Download for Windows — free")}</a>'
    return f"""<!DOCTYPE html>
<html lang="zh-Hant" data-lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>NoteX — 讀課本、寫筆記、算數學，都在同一頁</title>
<meta name="description" content="NoteX：給理工科學生的 Windows 電子課本閱讀器。直接在課本上寫筆記、手寫算式馬上算、選字就翻譯。A Windows e-textbook reader for STEM students.">
<link rel="icon" href="{icon}">
<link rel="canonical" href="{SITE_URL}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="NoteX">
<meta property="og:url" content="{SITE_URL}">
<meta property="og:title" content="NoteX — 讀課本、寫筆記、算數學，都在同一頁">
<meta property="og:description" content="給理工科學生的免費 Windows 電子課本閱讀器：直接在 PDF 上寫筆記、手寫算式馬上算、選字就翻譯。Free e-textbook reader for STEM students.">
<meta property="og:image" content="{OG_URL}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:locale" content="zh_TW">
<meta property="og:locale:alternate" content="en_US">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="NoteX — Read, take notes and do the math on one page">
<meta name="twitter:description" content="A free Windows e-textbook reader for STEM students: write on PDFs, handwrite math and get the answer, select text to translate.">
<meta name="twitter:image" content="{OG_URL}">
<meta name="theme-color" content="#0B1B3A">
<script type="application/ld+json">{json.dumps(LD, ensure_ascii=False)}</script>{analytics}
<script>
(function(){{var s=null;try{{s=localStorage.getItem("notex-lang")}}catch(e){{}}
var l=s||((navigator.language||"").toLowerCase().indexOf("zh")===0?"zh":"en");
document.documentElement.setAttribute("data-lang",l);document.documentElement.lang=l==="zh"?"zh-Hant":"en";
if("IntersectionObserver" in window)document.documentElement.className+=" js";}})();
</script>
<style>{CSS}</style>
</head>
<body>
<div id="bar"></div>
<nav><div class="wrap">
  <a class="brand" href="#top"><img src="{icon}" alt="">NoteX</a>
  <div class="links">
    <a href="#features">{t("功能", "Features")}</a>
    <a href="#download">{t("下載", "Download")}</a>
    <a href="#faq">{t("常見問題", "FAQ")}</a>
  </div>
  <div class="lang" role="group" aria-label="Language">
    <button type="button" data-set="zh">中文</button><button type="button" data-set="en">EN</button>
  </div>
  <a class="navdl" href="{html.escape(DOWNLOAD)}" rel="noopener"{click}>{t("下載", "Download")}</a>
</div></nav>

<header class="hero" id="top">
<svg class="integral" viewBox="0 0 200 600" aria-hidden="true"><path d="M150 60 C 120 10, 85 40, 95 140 C 108 270, 118 380, 100 470 C 85 560, 45 575, 35 530"/></svg>
<div class="wrap">
  <div>
    <h1 class="in" style="animation-delay:.05s"><span class="mark">NoteX</span></h1>
    <p class="tag in" style="animation-delay:.2s">{t("讀課本、寫筆記、算數學，<br>都在同一頁。", "Read your textbook, take notes<br>and do the math, all on one page.")}</p>
    <p class="sub in" style="animation-delay:.35s">{t("給理工科學生的 Windows 電子課本閱讀器：直接在 PDF 上寫字、手寫算式馬上算出答案、選字就翻譯。",
                     "A Windows e-textbook reader for STEM students: write on your PDFs, handwrite math and get the answer, select text to translate.")}</p>
    <div class="in" style="animation-delay:.5s">{download}</div>
    <div class="meta in" style="animation-delay:.6s">{meta}</div>
    <div class="chips in" style="animation-delay:.7s">
      <span class="chip">{t("免費", "Free")}</span><span class="chip">{t("不用系統管理員權限", "No admin rights")}</span>
      <span class="chip">{t("筆記存在自己的電腦", "Your notes stay on your PC")}</span><span class="chip">{t("中文／English", "English / 中文")}</span>
    </div>
  </div>
  <div class="in" style="animation-delay:.3s"><div class="shot-hero">{pic("notes", "在課本上寫筆記", "Notes on a textbook page", width=1400)}</div></div>
</div></header>

<section id="features"><div class="wrap">
  <p class="kicker reveal">{t("功能", "Features")}</p>
  <h2 class="reveal" style="--d:.08s">{t("課本、筆記本、計算機，合成一個", "Textbook, notebook and calculator in one")}</h2>
  <p class="lead reveal" style="--d:.16s">{t("不用在 PDF 閱讀器、筆記軟體、計算機和翻譯網站之間切來切去。",
                    "Stop switching between a PDF reader, a notes app, a calculator and a translation site.")}</p>
  {"".join(feats)}
</div></section>

<section class="more"><div class="wrap">
  <p class="kicker reveal">{t("還有", "And more")}</p>
  <h2 class="reveal" style="--d:.08s">{t("讀書時用得到的小地方", "The little things that help you study")}</h2>
  <div class="grid">{more}</div>
</div></section>

<section class="dl" id="download"><div class="wrap">
  <p class="kicker reveal" style="color:var(--gold)">{t("下載", "Download")}</p>
  <h2 class="reveal" style="--d:.08s">{t("半分鐘裝好", "Installed in half a minute")}</h2>
  <p class="lead reveal" style="--d:.16s">{t("下載、執行、按「安裝」，就這樣。", "Download, run, click Install. That's it.")}</p>
  <div class="dlbox">
    <div class="card reveal zoom">
      <img class="icon" src="{icon}" alt="">
      <h3>NoteX {__version__}</h3>
      <p class="meta">{t(f"Windows 安裝檔 · {SIZE_MB} MB", f"Windows installer · {SIZE_MB} MB")}</p>
      {download}
      <ul class="req">
        <li><b>{t("系統", "System")}</b>{t("Windows 10／11，64 位元", "Windows 10/11, 64-bit")}</li>
        <li><b>{t("空間", "Disk")}</b>{t("約 650 MB", "About 650 MB")}</li>
        <li><b>{t("權限", "Rights")}</b>{t("只裝給自己，不用系統管理員", "Installs for you only, no admin needed")}</li>
        <li><b>{t("檔案", "Files")}</b>PDF、EPUB</li>
      </ul>
    </div>
    <ol class="steps">
      <li class="reveal" style="--d:0.10s"><b>{t("下載安裝檔", "Download the installer")}</b><span>{t("按左邊的按鈕，存下 NoteX-Setup-0.1.0.exe。", "Click the button to save NoteX-Setup-0.1.0.exe.")}</span></li>
      <li class="reveal" style="--d:0.22s"><b>{t("執行它", "Run it")}</b><span>{t("如果 Windows 跳出「已保護您的電腦」，按「其他資訊」→「仍要執行」。安裝檔還沒有付費簽章，所以會這樣。",
                                                 "If Windows says it protected your PC, click More info → Run anyway. The installer is not code-signed yet.")}</span></li>
      <li class="reveal" style="--d:0.34s"><b>{t("按「安裝」", "Click Install")}</b><span>{t("裝好後打開 NoteX，書櫃上有一本使用說明，可以直接在上面練習。",
                                                         "Open NoteX when it's done. A Guide is waiting on your shelf to practice on.")}</span></li>
      <li class="reveal" style="--d:0.46s"><b>{t("把課本拖進來", "Drag in your textbooks")}</b><span>{t("PDF 拖進 NoteX 的視窗就放上書櫃，點封面開始讀。",
                                                                    "Drop PDFs onto the NoteX window, then click a cover to start reading.")}</span></li>
    </ol>
  </div>
  <div class="linux reveal" id="linux">
    <div class="lhead">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2c-2.2 0-3.6 1.9-3.6 4.6 0 1.3.3 2.2-.4 3.4-.9 1.5-2.9 3.6-2.9 6.4 0 .8.2 1.5.5 2.1-.6.3-1.4.6-1.4 1.4 0 .9 1.2 1.1 2.6 1.5 1.1.3 1.8.6 2.4.6.8 0 1.2-.4 1.6-.8.4 0 .9.1 1.4.1s1-.1 1.4-.1c.4.4.8.8 1.6.8.6 0 1.3-.3 2.4-.6 1.4-.4 2.6-.6 2.6-1.5 0-.8-.8-1.1-1.4-1.4.3-.6.5-1.3.5-2.1 0-2.8-2-4.9-2.9-6.4-.7-1.2-.4-2.1-.4-3.4C15.6 3.9 14.2 2 12 2zm-1.6 4.2c.4 0 .7.5.7 1.1s-.3 1.1-.7 1.1-.7-.5-.7-1.1.3-1.1.7-1.1zm3.2 0c.4 0 .7.5.7 1.1s-.3 1.1-.7 1.1-.7-.5-.7-1.1.3-1.1.7-1.1zM12 9.3c.9 0 2 .6 2 1.1s-1.1 1-2 1-2-.5-2-1 1.1-1.1 2-1.1z"/></svg>
      <div><h3>{t("Linux 版", "Linux")}</h3>
      <p>{t("64 位元 · Ubuntu 22.04 以後、Debian 12、Fedora 等較新的發行版。框選圖片辨識文字與手寫轉文字目前只有 Windows 版有。",
            "64-bit · Ubuntu 22.04 or newer, Debian 12, Fedora and other recent distros. Recognizing text in images and converting handwriting to text are Windows-only for now.")}</p></div>
    </div>
    <div class="lbtns">{linux_btns}</div>
    <div class="lhow">
      <p><b>AppImage</b>{t("：所有發行版都能用，下載後設成可執行就能開：", ": works on any distro. Make it executable and run it:")}<code>chmod +x NoteX-{__version__}-x86_64.AppImage</code></p>
      <p><b>.deb</b>{t("：Ubuntu／Debian，裝好會出現在應用程式選單：", ": Ubuntu/Debian, adds NoteX to your app menu:")}<code>sudo apt install ./notex_{__version__}_amd64.deb</code></p>
    </div>
  </div>
</div></section>

<section id="faq"><div class="wrap faq">
  <p class="kicker reveal">{t("常見問題", "FAQ")}</p>
  <h2 class="reveal" style="--d:.08s">{t("你可能想知道", "You might be wondering")}</h2>
  {faq}
</div></section>

<footer><div class="wrap">
  <span>NoteX {__version__} · {t("製作人", "Made by")} Chris Zhang</span>
  <span><a href="notex-privacy">{t("隱私權政策", "Privacy policy")}</a></span>
  <span>{t("問題或 BUG", "Questions or bugs")}：<a href="mailto:{CONTACT}?subject={quote("NoteX " + __version__ + " 回報 / Feedback")}">{CONTACT}</a></span>
</div></footer>

<script>
(function(){{
  var titles={{zh:"NoteX — 讀課本、寫筆記、算數學，都在同一頁",en:"NoteX — Read, take notes and do the math on one page"}};
  function set(l,anim){{
    document.documentElement.setAttribute("data-lang",l);
    document.documentElement.lang=l==="zh"?"zh-Hant":"en";
    document.title=titles[l];
    document.querySelectorAll(".lang button").forEach(function(b){{b.setAttribute("aria-pressed",b.dataset.set===l?"true":"false")}});
    if(anim){{document.querySelectorAll("header,section,footer").forEach(function(s){{s.classList.remove("fade");void s.offsetWidth;s.classList.add("fade")}})}}
  }}
  document.querySelectorAll(".lang button").forEach(function(b){{
    b.addEventListener("click",function(){{if(b.dataset.set===document.documentElement.getAttribute("data-lang"))return;set(b.dataset.set,true);try{{localStorage.setItem("notex-lang",b.dataset.set)}}catch(e){{}}}});
  }});
  set(document.documentElement.getAttribute("data-lang"));
  // 捲到才浮現（只浮一次）
  if("IntersectionObserver" in window){{
    var io=new IntersectionObserver(function(es){{es.forEach(function(e){{if(e.isIntersecting){{e.target.classList.add("shown");io.unobserve(e.target)}}}})}},{{threshold:.15,rootMargin:"0px 0px -40px 0px"}});
    document.querySelectorAll(".reveal").forEach(function(el){{io.observe(el)}});
  }}
  // 上方的閱讀進度條
  var bar=document.getElementById("bar"),tick=false;
  addEventListener("scroll",function(){{if(tick)return;tick=true;requestAnimationFrame(function(){{
    var h=document.documentElement.scrollHeight-innerHeight;bar.style.transform="scaleX("+(h>0?scrollY/h:0)+")";tick=false}})}},{{passive:true}});
}})();
</script>
</body>
</html>
"""


def og_image() -> None:
    """連結預覽圖 1200×630：深藍方格紙、圖示、NoteX、中英標語、右邊斜放筆記截圖。"""
    from build_guide import hero_background, highlight, integral_stroke, shadowed_image
    from build_icon import draw
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter

    w, h = 1200, 630
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)
    hero_background(p, QRectF(0, 0, w, h), grid=30)
    integral_stroke(p, w * 0.47, h * 0.55, h * 0.62, QColor(255, 255, 255, 26), 9)
    shot = QImage(str(SHOTS / "zh_TW" / "notes.png"))
    shot = shot.copy(int(shot.width() * 0.33), int(shot.height() * 0.07), int(shot.width() * 0.39),
                     int(shot.height() * 0.55))
    sw = 540
    shadowed_image(p, shot, QRectF(w - sw - 40, 95, sw, sw * shot.height() / shot.width()), radius=14, angle=-4,
                   border=QColor(255, 255, 255, 80))
    p.drawImage(QRectF(70, 78, 104, 104), draw(256))
    f = QFont("Segoe UI")
    f.setPixelSize(112)
    f.setBold(True)
    fm = QFontMetricsF(f)
    base = 318
    highlight(p, 74, 70 + fm.horizontalAdvance("NoteX") - 6, base, 13)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QPointF(66, base), "NoteX")
    f2 = QFont("Microsoft JhengHei UI")
    f2.setPixelSize(38)
    f2.setBold(True)
    p.setFont(f2)
    p.drawText(QPointF(72, 400), "讀課本、寫筆記、算數學，")
    p.drawText(QPointF(72, 452), "都在同一頁。")
    f3 = QFont("Segoe UI")
    f3.setPixelSize(25)
    p.setFont(f3)
    p.setPen(QColor(255, 255, 255, 200))
    p.drawText(QPointF(72, 512), "Read, take notes and do the math on one page.")
    f4 = QFont("Segoe UI")
    f4.setPixelSize(21)
    f4.setBold(True)
    p.setFont(f4)
    p.setPen(QColor("#F5C542"))
    p.drawText(QPointF(72, 572), "FREE FOR WINDOWS  ·  chriszhang.net/notex")
    p.end()
    OG.parent.mkdir(exist_ok=True)
    img.save(str(OG))
    print(OG.relative_to(ROOT), f"{OG.stat().st_size // 1024} KB")


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841  （畫圖示要有 QApplication）
    og_image()
    page = build()
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(OUT.relative_to(ROOT), f"{len(page.encode()) // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
