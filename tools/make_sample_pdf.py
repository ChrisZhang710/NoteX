"""產生一本假的「工程數學」教科書 PDF，給開發與測試用。

特色（刻意模仿真實教科書會遇到的狀況）：
- 前 4 頁是前言，印刷頁碼用羅馬數字 i–iv；正文從第 1 頁開始（測試「印刷頁碼跳頁」）。
- 有目錄（PDF outline）、章節、例題、習題、小字下標。
- 頁數可調，預設 60 頁。

用法：python tools/make_sample_pdf.py [輸出路徑] [頁數]
"""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

A4 = pymupdf.paper_rect("a4")
MARGIN = 56

CHAPTERS = ["一階微分方程", "高階線性方程", "拉氏轉換", "傅立葉級數", "矩陣與特徵值", "向量微積分"]

BODY = (
    "設 f(t) 在 t ≥ 0 有定義，其拉氏轉換定義為 F(s) = ∫₀^∞ e^(−st) f(t) dt。"
    "若 f 為分段連續且為指數階，則 F(s) 在 Re(s) > α 時存在。"
    "初值定理：f(0⁺) = lim_(s→∞) s·F(s)；終值定理：lim_(t→∞) f(t) = lim_(s→0) s·F(s)。"
    "對線性常係數方程 a y″ + b y′ + c y = g(t)，兩邊取拉氏轉換即可把微分方程化為代數方程。"
)


def _page_html(chapter: int, idx: int) -> str:
    title = CHAPTERS[chapter % len(CHAPTERS)]
    paras = "".join(f"<p>{BODY}</p>" for _ in range(3))
    exercises = "".join(
        f"<li>求 f(t) = t<sup>{k}</sup>·e<sup>{k}t</sup> 的拉氏轉換，並以初值定理驗證 f(0<sup>+</sup>)。</li>"
        for k in range(1, 5)
    )
    return (
        f"<h2>第 {chapter + 1} 章 {title}（{idx + 1}）</h2>{paras}"
        f"<h3>例題 {chapter + 1}.{idx + 1}</h3><p>解 y″ + 4y = sin t，y(0) = 0，y′(0) = 1。</p>"
        f"<h3>習題</h3><ol>{exercises}</ol>"
    )


def build(out: Path, pages: int = 60) -> Path:
    doc = pymupdf.open()
    front = 4
    toc: list[list] = []

    for i in range(pages):
        page = doc.new_page(width=A4.width, height=A4.height)
        rect = A4 + (MARGIN, MARGIN, -MARGIN, -MARGIN - 24)
        if i < front:
            html = "<h1>工程數學</h1><p>前言：本書為 NoteX 開發測試用的假教科書。</p>" if i == 0 else f"<h2>前言 {i + 1}</h2><p>{BODY}</p>"
        else:
            body_idx = i - front
            chapter = body_idx // 10
            if body_idx % 10 == 0:
                toc.append([1, f"第 {chapter + 1} 章 {CHAPTERS[chapter % len(CHAPTERS)]}", i + 1])
            html = _page_html(chapter, body_idx % 10)
        page.insert_htmlbox(rect, html, css="* {font-family: sans-serif; font-size: 11pt;} h1{font-size:28pt} sup{font-size:7pt}")
        label = ["i", "ii", "iii", "iv"][i] if i < front else str(i - front + 1)
        page.insert_text((A4.width / 2 - 8, A4.height - 30), label, fontsize=9)

    doc.set_toc(toc)
    doc.set_page_labels([
        {"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1},
        {"startpage": front, "prefix": "", "style": "D", "firstpagenum": 1},
    ])
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out, garbage=3, deflate=True)
    return out


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "samples" / "engineering_math.pdf"
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    print(build(target, count))
