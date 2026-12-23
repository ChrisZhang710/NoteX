"""劃記的畫法（筆跡、文字方塊、便利貼標籤）與「文字＋LaTeX」排版。

座標換算：所有函式收 origin（頁面左上角在畫布上的位置，像素）與 zoom（每個 PDF point 幾個像素）。
同一套函式畫在三個地方：
- PageCanvas（放大／書寫檢視，即時畫）
- 捲頁檢視的合成圖（頁面圖 + 劃記，交給 PageCurlWidget 當貼圖）
- 截圖（從 PDF 重新渲染的高解析度圖 + 劃記）
所以 zoom 是「畫在那張圖上的像素比例」，不一定是螢幕的。
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen)

from ..core.annotations import Note, Stroke
from ..i18n import tr
from ..mathx.latex import LatexError, render_latex, split_answer, split_text_math
from . import skin, tint

# 筆：黑、藍、紅、綠、橘、紫、青、灰（前四個是原本的，舊劃記的顏色不變）
PEN_COLORS = ["#1B1B1B", "#1A4FA0", "#C62828", "#2E7D32", "#E8710A", "#7B1FA2", "#00838F", "#78797D"]
PEN_COLOR_NAMES = [tr("黑"), tr("藍"), tr("紅"), tr("綠"), tr("橘"), tr("紫"), tr("青"), tr("灰")]
HIGHLIGHT_COLORS = ["#FFE14D", "#9BE564", "#FF9EC7", "#7FD3FF", "#FFB54D", "#C9A2FF"]
NOTE_COLORS = ["#FFE680", "#B8F0A0", "#FFB8D9", "#A8DDFF"]  # 黃＝疑問、綠＝重點、粉紅＝考試範圍、藍＝自訂
PEN_WIDTHS = [0.8, 1.4, 2.6]          # point：細、中（原本的預設）、粗
HIGHLIGHT_WIDTHS = [6.0, 11.0, 18.0]
PEN_WIDTH = PEN_WIDTHS[1]
HIGHLIGHT_MIN_L = 0.55   # 螢光筆最深只能到這個 HSL 亮度：它用 Multiply 疊在字上，再深就把字蓋掉了
HIGHLIGHT_WIDTH = HIGHLIGHT_WIDTHS[1]
TAB_H = 22              # 便利貼標籤高度（像素，縮放時不變）
TAB_MAX_W = 128
TAB_OUT = 10            # 標籤突出頁緣多少像素


GRID_PAPER = "#EEF6E8"
GRID_MINOR = "#C4E0BA"
GRID_MAJOR = "#93C487"
GRID_STEP_PT = 72 / 25.4 * 5  # 5 mm 一格


def highlighter_safe(color: str) -> str:
    """螢光筆用得了的顏色：太深的保留色相與飽和度、調亮到 HIGHLIGHT_MIN_L。回傳小寫 #rrggbb。"""
    c = QColor(color)
    if not c.isValid():
        return HIGHLIGHT_COLORS[0].lower()
    if c.lightnessF() >= HIGHLIGHT_MIN_L:
        return c.name()
    return QColor.fromHslF(max(0.0, c.hslHueF()), c.hslSaturationF(), HIGHLIGHT_MIN_L).name()


# ---- 方格紙頁 -------------------------------------------------------------------
def paint_grid_paper(p: QPainter, origin: QPointF, size_pt: tuple[float, float], zoom: float,
                     clip: QRectF | None = None, colors: tuple[str, str, str] | None = None) -> None:
    """淡綠工程方格紙：5 mm 細線、每 5 格一條粗線。origin、zoom 的意義同其他函式。

    clip（畫布像素）：只畫這個範圍內的線（放大很多倍時整頁的線很多）。
    colors：（底色, 細線, 粗線），預設淡綠；側邊面板在深色模式傳米黃色（style.grid_colors）。
    """
    paper, minor_c, major_c = colors or (GRID_PAPER, GRID_MINOR, GRID_MAJOR)
    w, h = size_pt[0] * zoom, size_pt[1] * zoom
    page = QRectF(origin.x(), origin.y(), w, h)
    area = page.intersected(clip) if clip is not None else page
    p.save()
    p.fillRect(area, QColor(paper))
    step = GRID_STEP_PT * zoom
    minor = QPen(QColor(minor_c), max(1.0, 0.25 * zoom))
    major = QPen(QColor(major_c), max(1.0, 0.5 * zoom))
    minor.setCosmetic(False)
    i0 = max(0, int((area.left() - origin.x()) / step))
    i1 = int((area.right() - origin.x()) / step) + 1
    for i in range(i0, i1 + 1):
        x = origin.x() + i * step
        if x > page.right():
            break
        p.setPen(major if i % 5 == 0 else minor)
        p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
    j0 = max(0, int((area.top() - origin.y()) / step))
    j1 = int((area.bottom() - origin.y()) / step) + 1
    for j in range(j0, j1 + 1):
        y = origin.y() + j * step
        if y > page.bottom():
            break
        p.setPen(major if j % 5 == 0 else minor)
        p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
    p.restore()


def grid_image(size_pt: tuple[float, float], scale: float,
               clip: tuple[float, float, float, float] | None = None) -> QImage:
    """方格紙頁的點陣圖（捲頁貼圖、截圖用）。clip 是 PDF point 範圍，同 RenderClient.render。"""
    x0, y0, x1, y1 = clip if clip else (0.0, 0.0, *size_pt)
    img = QImage(max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale)), QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    paint_grid_paper(p, QPointF(-x0 * scale, -y0 * scale), size_pt, scale)
    p.end()
    return img


# ---- 筆跡 ---------------------------------------------------------------------
def stroke_path(points, origin: QPointF, zoom: float) -> QPainterPath:
    """用中點二次曲線把點連成平滑路徑（滑鼠取樣不均時看起來比較像手寫）。"""
    path = QPainterPath()
    pts = [QPointF(origin.x() + x * zoom, origin.y() + y * zoom) for x, y in points]
    if not pts:
        return path
    path.moveTo(pts[0])
    if len(pts) == 1 or all(abs(q.x() - pts[0].x()) + abs(q.y() - pts[0].y()) < 1e-3 for q in pts):
        # 點一下（或觸控筆在同一點送了好幾次）：長度 0 的線 Qt 不畫，拉一點點才會畫出圓點（i、j 的點、\cdot）
        path.lineTo(pts[0] + QPointF(0.01, 0))
        return path
    if len(pts) == 2:
        path.lineTo(pts[1])
        return path
    for a, b in zip(pts[1:-1], pts[2:], strict=False):
        mid = (a + b) / 2
        path.quadTo(a, mid)
    path.lineTo(pts[-1])
    return path


def paint_stroke(p: QPainter, s: Stroke, origin: QPointF, zoom: float, night: bool = False) -> None:
    """night：之後會被夜間模式反相，顏色先換好（見 tint.ink_color）。"""
    path = stroke_path(s.points, origin, zoom)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if s.tool == "highlighter":
        # Multiply：螢光筆疊在黑字上字還是黑的，疊兩次也不會越塗越不透明得太誇張
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        pen = QPen(QColor(tint.ink_color(s.color, night)), s.width * zoom)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap if len(s.points) > 1 else Qt.PenCapStyle.SquareCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    else:
        pen = QPen(QColor(tint.ink_color(s.color, night)), max(0.6, s.width * zoom))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.restore()


def strokes_image(strokes: list[Stroke], scale: float = 3.0, pad_pt: float = 10.0) -> QImage:
    """手寫辨識用：白底黑字畫出選取的筆跡（不論原本顏色），每 point scale 像素、四周留白 pad_pt。

    3 px/pt 與筆寬至少 2 px 是用實際滑鼠筆跡測過的設定（見 mathx/formula_ocr.py 的說明）。
    """
    x0 = min(min(x for x, _ in s.points) for s in strokes)
    y0 = min(min(y for _, y in s.points) for s in strokes)
    x1 = max(max(x for x, _ in s.points) for s in strokes)
    y1 = max(max(y for _, y in s.points) for s in strokes)
    w = max(16, int((x1 - x0 + 2 * pad_pt) * scale))
    h = max(16, int((y1 - y0 + 2 * pad_pt) * scale))
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    origin = QPointF((pad_pt - x0) * scale, (pad_pt - y0) * scale)
    for s in strokes:
        black = replace(s, color="#000000", width=max(s.width, 2.0 / scale))
        paint_stroke(p, black, origin, scale)
    p.end()
    return img


# ---- 文字＋LaTeX 排版 ----------------------------------------------------------
@dataclass
class _Item:
    kind: str          # text / math / error
    x: float
    y: float           # text：基線；math：上緣
    text: str = ""
    image: QImage | None = None
    w: float = 0.0
    h: float = 0.0


@dataclass
class RichLayout:
    items: list[_Item]
    width: float
    height: float
    font: QFont
    color: QColor

    def paint(self, p: QPainter, top_left: QPointF) -> None:
        p.save()
        p.setFont(self.font)
        for it in self.items:
            if it.kind == "math":
                p.drawImage(QRectF(top_left.x() + it.x, top_left.y() + it.y, it.w, it.h), it.image)
            else:
                p.setPen(QColor("#C62828") if it.kind == "error" else self.color)
                p.drawText(QPointF(top_left.x() + it.x, top_left.y() + it.y), it.text)
        p.restore()


_TOKEN_RE = re.compile(r"[A-Za-z0-9_.,;:!?'\"()\[\]{}+\-*/=<>^%&|~@#\\]+[ \t]*|[ \t]+|\n|.", re.S)


def layout_rich(body: str, px: float, max_width: float, color: str = "#202020", dpr: float = 1.0,
                typing: bool = False) -> RichLayout:
    """把「文字 + $公式$ + $$獨立公式$$」排成數行。px = 字的像素大小；max_width = 最大寬度（像素）。

    英數字以單字換行、中文以字換行；行內公式當作一個不可拆的字。公式排版失敗時以紅字顯示原始碼。
    公式比一整行還寬時（一長串答案）從逗號斷開；斷不開就縮小到放得下，不會被切掉。
    typing=True：使用者打的字（文字方塊、便利貼），用設定視窗選的打字字型。
    """
    if typing:
        from . import style

        font = style.typing_font(px)
    else:
        font = skin.ui_font(10)
        font.setPixelSize(max(1, round(px)))
    fm = QFontMetricsF(font)
    ascent, descent = fm.ascent(), fm.descent()
    line_gap = px * 0.35
    items: list[_Item] = []
    lines: list[list[_Item]] = [[]]
    x = 0.0
    widest = 0.0

    def new_line():
        nonlocal x
        lines.append([])
        x = 0.0

    def place(item: _Item, advance: float):
        nonlocal x, widest
        if x > 0 and x + advance > max_width:
            new_line()
            if item.kind == "text" and not item.text.strip():
                return  # 行首的空白丟掉
        item.x = x
        lines[-1].append(item)
        x += advance
        widest = max(widest, x)

    def formula(tex: str, inline: bool) -> _Item:
        try:
            img = render_latex(tex, size=px * (1.0 if inline else 1.15), color=color, inline=inline, scale=dpr)
            return _Item("math", 0, 0, image=img, w=img.width() / dpr, h=img.height() / dpr)
        except LatexError:
            raw = f"${tex}$" if inline else f"$${tex}$$"
            return _Item("error", 0, 0, raw, w=fm.horizontalAdvance(raw), h=ascent + descent)

    def shrink(item: _Item) -> None:
        if item.kind == "math" and item.w > max_width:
            item.w, item.h = max_width, item.h * max_width / item.w

    for seg in split_text_math(body):
        if seg.kind == "text":
            for tok in _TOKEN_RE.findall(seg.text):
                if tok == "\n":
                    new_line()
                    continue
                place(_Item("text", 0, 0, tok), fm.horizontalAdvance(tok))
        else:
            inline = seg.kind == "inline"
            item = formula(seg.text, inline)
            if inline and item.kind == "math" and item.w > max_width:
                pieces = [formula(part, True) for part in split_answer(seg.text)]
                if len(pieces) > 1 and all(piece.kind == "math" for piece in pieces):
                    for piece in pieces:
                        shrink(piece)
                        place(piece, piece.w)
                        x += px * 0.5
                    continue
            shrink(item)
            if inline:
                place(item, item.w)
            else:
                if lines[-1]:
                    new_line()
                place(item, item.w)
                lines[-1].append(_Item("display-end", 0, 0))
                new_line()

    y = 0.0
    for i, line in enumerate(lines):
        real = [it for it in line if it.kind != "display-end"]
        is_display = any(it.kind == "display-end" for it in line)
        # 行高：文字的 ascent/descent 與公式高度取大（公式垂直置中在文字中線）
        mid = ascent * 0.62  # 基線上方的「中線」位置
        up, down = ascent, descent
        for it in real:
            if it.kind == "math":
                up = max(up, mid + it.h / 2)
                down = max(down, it.h / 2 - mid)
        baseline = y + up
        if is_display and real:
            offset = max(0.0, (max_width - real[0].w) / 2) if max_width < 10_000 else 0.0
            real[0].x += offset
            widest = max(widest, real[0].x + real[0].w)
        for it in real:
            if it.kind == "math":
                it.y = baseline - mid - it.h / 2
            else:
                it.y = baseline
            items.append(it)
        y = baseline + down + (line_gap if i < len(lines) - 1 else 0)
    return RichLayout(items, widest, y, font, QColor(color))


# ---- 文字方塊 -------------------------------------------------------------------
def textbox_layout(n: Note, zoom: float, dpr: float = 1.0, night: bool = False) -> RichLayout:
    width = n.w * zoom if n.w > 0 else 10_000.0
    color = tint.ink_color(n.color if n.color.startswith("#") else "#1A1A1A", night)
    return layout_rich(n.body, n.font_pt * zoom, width, color, dpr, typing=True)


@lru_cache(maxsize=32)
def _decode(body: str) -> QImage:
    return QImage.fromData(base64.b64decode(body))


def note_image(n: Note) -> QImage:
    """kind=image 的圖。解不開時給一個小灰塊，至少選得到、刪得掉。"""
    img = _decode(n.body)
    if img.isNull():
        img = QImage(40, 30, QImage.Format.Format_RGB32)
        img.fill(QColor("#BBBBBB"))
    return img


def textbox_rect(n: Note, origin: QPointF, zoom: float) -> QRectF:
    """文字方塊或圖片在畫布上的範圍。"""
    if n.kind == "image":
        img = note_image(n)
        return QRectF(origin.x() + n.x * zoom, origin.y() + n.y * zoom, n.w * zoom,
                      n.w * zoom * img.height() / img.width())
    lay = textbox_layout(n, zoom)
    return QRectF(origin.x() + n.x * zoom, origin.y() + n.y * zoom, max(lay.width, 8), max(lay.height, 8))


def paint_textbox(p: QPainter, n: Note, origin: QPointF, zoom: float, dpr: float = 1.0, night: bool = False) -> None:
    if n.kind == "image":
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(textbox_rect(n, origin, zoom), note_image(n))
        p.restore()
        return
    lay = textbox_layout(n, zoom, dpr, night)
    lay.paint(p, QPointF(origin.x() + n.x * zoom, origin.y() + n.y * zoom))


def content_box(image: QImage, scale: float) -> QRectF | None:
    """頁面上有內容的範圍（point），給「裁掉白邊」用；空白頁回傳 None。

    一列或一行要有至少兩個暗畫素才算，掃描書的零星髒點就不會把範圍撐大。
    """
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    arr = np.frombuffer(gray.constBits(), np.uint8).reshape(gray.height(), gray.bytesPerLine())[:, : gray.width()]
    dark = arr < np.median(arr) - 60
    ys, xs = np.nonzero(dark.sum(1) >= 2)[0], np.nonzero(dark.sum(0) >= 2)[0]
    if len(ys) == 0 or len(xs) == 0:
        return None
    return QRectF(xs[0] / scale, ys[0] / scale, (xs[-1] - xs[0] + 1) / scale, (ys[-1] - ys[0] + 1) / scale)


def blank_spot(image: QImage, scale: float, size: tuple[float, float], near: QPointF,
               taken: list[QRectF]) -> QPointF | None:
    """在頁面圖上找一塊放得下 size（point）的空白，回傳最靠近 near 的左上角；整頁都滿了回傳 None。

    image 是整頁的渲染圖（scale = 每 point 幾像素），taken 是已經有文字方塊的範圍（point）。
    先縮成每格 4 point 的小圖：一格裡只要有比紙張暗的畫素就算有內容；再用累加表快速查每個位置。
    """
    cell = 4.0
    cols, rows = int(image.width() / scale / cell), int(image.height() / scale / cell)
    need_w, need_h = int(np.ceil(size[0] / cell)) + 2, int(np.ceil(size[1] / cell)) + 2
    if need_w > cols or need_h > rows:
        return None
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    arr = np.frombuffer(gray.constBits(), np.uint8).reshape(gray.height(), gray.bytesPerLine())[:, : gray.width()]
    paper = np.median(arr)  # 掃描書的紙張不是純白
    ys = (np.arange(rows + 1) * cell * scale).astype(int)
    xs = (np.arange(cols + 1) * cell * scale).astype(int)
    dark = np.minimum.reduceat(np.minimum.reduceat(arr, ys[:-1], axis=0), xs[:-1], axis=1) < paper - 60
    for r in taken:
        dark[max(0, int(r.top() / cell)): int(r.bottom() / cell) + 1,
             max(0, int(r.left() / cell)): int(r.right() / cell) + 1] = True
    total = np.pad(dark.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    used = (total[need_h:, need_w:] - total[:-need_h, need_w:] - total[need_h:, :-need_w]
            + total[:-need_h, :-need_w])
    free_y, free_x = np.nonzero(used == 0)
    if len(free_y) == 0:
        return None
    best = np.argmin(np.hypot((free_x + 1) * cell - near.x(), (free_y + 1) * cell - near.y()))
    return QPointF((free_x[best] + 1) * cell, (free_y[best] + 1) * cell)


# ---- 便利貼標籤 ------------------------------------------------------------------
def _tab_font(scale: float = 1.0) -> QFont:
    f = skin.ui_font(9, bold=True)
    f.setPixelSize(max(1, round(12 * scale)))
    return f


def sticky_tabs(notes: list[Note], page_w_pt: float, page_h_pt: float, zoom: float,
                scale: float = 1.0, out: float = TAB_OUT) -> list[tuple[Note, QRectF]]:
    """便利貼標籤的位置（相對頁面左上角的像素）。標籤貼在右側頁緣、依註解位置由上往下排，不重疊。

    放不下時最後一格是「+N」（kind="more" 的假便利貼，不在書庫裡），點了列出全部。
    scale：標籤本身的大小倍率（螢幕上 = 1；畫進高解析度貼圖時 = 螢幕倍率）。
    out：標籤突出頁緣多少（邏輯像素）；畫進捲頁貼圖時是 0，因為貼圖外面畫不到。
    """
    tabs = sorted((n for n in notes if n.kind == "sticky"), key=lambda n: (n.y, n.created_at))
    fm = QFontMetricsF(_tab_font(scale))
    h = TAB_H * scale
    gap, page_h = 3 * scale, page_h_pt * zoom
    room = max(1, int((page_h - 6 * scale) / (h + gap)))
    if len(tabs) > room:
        rest = len(tabs) - room + 1
        tabs = [*tabs[:room - 1], Note("+more", tabs[0].page_key, "more", 0, page_h_pt, f"+{rest}", color="#E8E2D0")]
    # 先由上往下排，超出下緣的再由下往上推回來，才不會疊在一起
    tops, next_free = [], 4 * scale
    for n in tabs:
        tops.append(max(next_free, n.y * zoom - h / 2))
        next_free = tops[-1] + h + gap
    limit = page_h - h - 2 * scale
    for i in range(len(tops) - 1, -1, -1):
        tops[i] = min(tops[i], limit)
        limit = tops[i] - h - gap
    result: list[tuple[Note, QRectF]] = []
    for n, y in zip(tabs, tops, strict=True):
        # 左邊 12（釘選紅點的位置）+ 文字 + 右邊 6 + 突出頁緣的部分
        w = min((TAB_MAX_W + out) * scale, fm.horizontalAdvance(n.title) + (18 + out) * scale)
        x = page_w_pt * zoom - w + out * scale
        result.append((n, QRectF(x, y, w, h)))
    return result


def paint_sticky_tabs(p: QPainter, notes: list[Note], origin: QPointF, page_w_pt: float, page_h_pt: float,
                      zoom: float, scale: float = 1.0, hovered: str | None = None, out: float = TAB_OUT) -> None:
    font = _tab_font(scale)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for n, r in sticky_tabs(notes, page_w_pt, page_h_pt, zoom, scale, out):
        r = r.translated(origin)
        anchor = QPointF(origin.x() + n.x * zoom, origin.y() + n.y * zoom)
        # 虛線連到註解位置，並在那裡點一個小圓點
        pen = QPen(QColor(120, 100, 40, 150), 1.0 * scale, Qt.PenStyle.DashLine)
        p.setPen(pen)
        if n.kind != "more":
            p.drawLine(anchor, QPointF(r.left(), r.center().y()))
            p.setBrush(QColor(n.color).darker(130))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(anchor, 2.6 * scale, 2.6 * scale)
        # 標籤：紙張色、左側圓角、陰影
        path = QPainterPath()
        path.addRoundedRect(r, 4 * scale, 4 * scale)
        p.fillPath(path.translated(1.2 * scale, 1.8 * scale), QColor(0, 0, 0, 60))
        color = QColor(n.color)
        if hovered == n.id:
            color = color.lighter(108)
        face = QLinearGradient(r.topLeft(), r.bottomLeft())
        face.setColorAt(0, color.lighter(106))
        face.setColorAt(1, color.darker(106))
        p.fillPath(path, face)
        p.setBrush(Qt.BrushStyle.NoBrush)  # 上面畫圓點用的深色筆刷還在，不清掉會把整個標籤塗髒
        p.setPen(QPen(color.darker(135), 0.8 * scale))
        p.drawPath(path)
        if n.pinned:
            p.setBrush(QColor("#C62828"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(r.left() + 7 * scale, r.center().y()), 2.5 * scale, 2.5 * scale)
        p.setFont(font)
        p.setPen(QColor(60, 50, 20))
        text_r = r.adjusted(12 * scale, 0, -(out + 4) * scale, 0)
        p.drawText(text_r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QFontMetricsF(font).elidedText(n.title, Qt.TextElideMode.ElideRight, text_r.width()))
    p.restore()


def paint_highlights(p: QPainter, rects, origin: QPointF, zoom: float, current=None) -> None:
    """搜尋結果的標記（畫在染色之後，各種紙色都看得清楚）。current：在此頁搜尋目前這一個，標得比較深。"""
    def box(r) -> QRectF:
        x0, y0, x1, y1 = r
        return QRectF(origin.x() + x0 * zoom, origin.y() + y0 * zoom, (x1 - x0) * zoom, (y1 - y0) * zoom) \
            .adjusted(-1, -1, 1, 1)

    p.save()
    p.setPen(QPen(QColor(214, 120, 0, 200), 1))
    p.setBrush(QColor(255, 176, 32, 80))
    for r in rects:
        if r != current:
            p.drawRect(box(r))
    if current is not None:
        p.setPen(QPen(QColor(222, 90, 0, 255), 2))
        p.setBrush(QColor(255, 140, 0, 120))
        p.drawRect(box(current).adjusted(-1, -1, 1, 1))
    p.restore()


def paint_page_ink(p: QPainter, strokes: list[Stroke], notes: list[Note], origin: QPointF,
                   page_size_pt: tuple[float, float], zoom: float, dpr: float = 1.0,
                   hidden: set[str] | None = None, night: bool = False) -> None:
    """寫在紙上的劃記：圖片（最底，才能在圖上寫字）→ 螢光筆 → 鋼筆 → 文字方塊。便利貼標籤是介面，另外用 paint_sticky_tabs 畫。"""
    hidden = hidden or set()
    p.save()
    # 已經有裁切範圍時（快取圖層只重畫一小塊）要取交集，不能蓋掉，否則整頁的筆會再疊畫一次
    p.setClipRect(QRectF(origin.x() - 1, origin.y() - 1, page_size_pt[0] * zoom + 2, page_size_pt[1] * zoom + 2),
                  Qt.ClipOperation.IntersectClip if p.hasClipping() else Qt.ClipOperation.ReplaceClip)
    for n in notes:
        if n.kind == "image" and n.id not in hidden:
            paint_textbox(p, n, origin, zoom, dpr, night)
    for s in strokes:
        if s.tool == "highlighter" and s.id not in hidden:
            paint_stroke(p, s, origin, zoom, night)
    for s in strokes:
        if s.tool != "highlighter" and s.id not in hidden:
            paint_stroke(p, s, origin, zoom, night)
    for n in notes:
        if n.kind == "textbox" and n.id not in hidden:
            paint_textbox(p, n, origin, zoom, dpr, night)
    p.restore()
