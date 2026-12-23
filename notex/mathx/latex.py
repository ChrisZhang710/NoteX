"""LaTeX 數學式排版：LaTeX 字串 → SVG → QImage。

用 ziamath（純 Python，LaTeX → MathML → SVG，附 STIX Two Math 字型），
不需要安裝 TeX，也不需要 QtWebEngine。

便利貼、文字方塊的「文字夾公式」排版：
    split_text_math() 把 "初值定理 $f(0^+)=\\lim sF(s)$ 用在例 3" 切成文字段與公式段，
    文字段交給 Qt 用系統中文字型排，公式段用 render_latex() 變成圖片嵌入。
    （ziamath.Text 也能排混合文字，但它不會用系統的中文字型，所以不用它。）

已知限制（M0 實測，見 docs/M0_REPORT.md）：不支援的語法會丟 LatexError，
呼叫端應該顯示原始碼並標紅，而不是讓程式崩潰。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import ziamath
from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from ..i18n import tr


# Qt 的 SVG 渲染器只支援 SVG Tiny 1.2：不認得 ziamath 預設輸出的 <symbol> + <use>，
# 結果只畫出分數線、字形全部消失。關掉 svg2 後字形直接輸出成 <path>，Qt 才畫得出來。
ziamath.config.svg2 = False


class LatexError(ValueError):
    """這段 LaTeX 無法排版。訊息裡含原始碼，方便顯示給使用者。"""


@dataclass(frozen=True)
class Segment:
    kind: str  # "text" | "inline" | "display"
    text: str


# $$...$$ 先比對，再比對 $...$；\$ 是跳脫的錢字號，不算公式邊界。
_MATH_RE = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$|(?<!\\)\$(.+?)(?<!\\)\$", re.S)


def split_text_math(source: str) -> list[Segment]:
    """把「文字 + $公式$」的混合字串切段。不成對的 $ 當作一般文字。"""
    out: list[Segment] = []
    pos = 0
    for m in _MATH_RE.finditer(source):
        if m.start() > pos:
            out.append(Segment("text", source[pos:m.start()].replace(r"\$", "$")))
        if m.group(1) is not None:
            out.append(Segment("display", m.group(1).strip()))
        else:
            out.append(Segment("inline", m.group(2).strip()))
        pos = m.end()
    if pos < len(source):
        out.append(Segment("text", source[pos:].replace(r"\$", "$")))
    return out


_BREAK = re.compile(r",\\;|\\quad\s*/\s*\\quad|(?=\\;\\;\()")


def split_answer(tex: str) -> list[str]:
    """太長的公式可以斷行的地方：一串答案的「,\\;」、聯立解的「/」、通解的 (n ∈ ℤ) 前面。大括號裡的不斷。"""
    out, start = [], 0
    for m in _BREAK.finditer(tex):
        head = tex[:m.start()]
        if head.count("{") != head.count("}") or head.count("\\left") != head.count("\\right") or not head.strip():
            continue
        mark = "," if m.group(0).startswith(",") else r"\;/" if "/" in m.group(0) else ""
        out.append(tex[start:m.start()] + mark)
        start = m.end()
    out.append(tex[start:].removeprefix("\\;\\;"))
    return [p.strip() for p in out if p.strip()]


@lru_cache(maxsize=512)
def latex_to_svg(tex: str, size: float = 20.0, color: str = "#202020", inline: bool = True) -> str:
    """回傳 SVG 原始碼。結果有快取（同一段公式重畫不重算）。"""
    try:
        svg = ziamath.Latex(tex, size=size, color=color, inline=inline).svg()
    except Exception as exc:  # ziamath / latex2mathml 會丟各種例外
        raise LatexError(tr("無法排版：{tex}（{exc}）", tex=tex, exc=exc)) from exc
    if not svg or "<svg" not in svg:
        raise LatexError(tr("無法排版：{tex}", tex=tex))
    return svg


def render_latex(tex: str, size: float = 20.0, color: str = "#202020", inline: bool = True,
                 scale: float = 1.0) -> QImage:
    """把公式畫成透明背景的 QImage。scale 給高 DPI 螢幕或放大時用。"""
    svg = latex_to_svg(tex, size, color, inline)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    if not renderer.isValid():
        raise LatexError(tr("SVG 無效：{tex}", tex=tex))
    view = renderer.viewBoxF()
    w = max(1, int(round(view.width() * scale)))
    h = max(1, int(round(view.height() * scale)))
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, w, h))
    painter.end()
    return img
