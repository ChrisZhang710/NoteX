"""產生使用說明書（PDF）與安裝檔的圖。

用法：.venv\\Scripts\\python tools\\build_guide.py            兩種語言都做（截圖約 1 分鐘一種）
      .venv\\Scripts\\python tools\\build_guide.py zh_TW      只做一種
      加 --reuse：沿用上次的截圖（spikes/out/guide/<語言>），只重排版

輸出：
- notex/resources/guide/guide_zh_TW.pdf、guide_en.pdf：使用說明書。第一次開 NoteX 會放上書櫃（notex/guide.py），
  設定最下面的「使用說明」也會打開它。這本書本身可以寫字、翻譯，第二頁有「試試看」的框。
- packaging/art/：安裝檔的圖。welcome_*.png 歡迎與完成頁左邊的直幅圖、small_*.png 右上角小圖、
  slide_<語言>_<n>.png 安裝時輪播的功能介紹（notex.iss 的 [Code]）。

截圖是真的 NoteX 介面（tools/guide_shots.py，淺色、暫時的資料夾）。文字在 tools/guide_text.py。
介面或功能改了以後重跑，再重新打包。PDF 用 Qt 的 QPdfWriter 排版（字型內嵌子集），再用 PyMuPDF 加目錄與連結。
"""

from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt  # noqa: E402
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPageSize, QPainter,  # noqa: E402
                           QPainterPath, QPdfWriter, QPen, QRadialGradient)
from PySide6.QtWidgets import QApplication  # noqa: E402

from guide_text import GUIDE, SLIDES  # noqa: E402

LANGS = ("zh_TW", "en")
SHOTS = ROOT / "spikes" / "out" / "guide"
OUT_PDF = ROOT / "notex" / "resources" / "guide"
OUT_ART = ROOT / "packaging" / "art"

PW, PH = 595.0, 842.0
M = 46.0
CW = PW - 2 * M
ACCENT = QColor("#0A6CF5")
INK = QColor("#1C1C1E")
GRAY = QColor("#5F6368")
LINE = QColor("#E3E6EB")
NAVY = QColor("#0B1B3A")
BLUE = QColor("#1450C8")
HILITE = QColor("#F5C542")


def family(lang: str) -> str:
    return "Microsoft JhengHei UI" if lang == "zh_TW" else "Segoe UI"


def font(lang: str, size: float, bold: bool = False, weight: QFont.Weight | None = None) -> QFont:
    f = QFont(family(lang))
    f.setPointSizeF(size)
    if weight is not None:
        f.setWeight(weight)
    elif bold:
        f.setBold(True)
    return f


# ---- 共用的小零件 ---------------------------------------------------------------------------
def hero_background(p: QPainter, rect: QRectF, grid: float = 18.0) -> None:
    """深藍漸層＋方格紙的淡線（跟手寫計算板一樣的方格），右上一團柔光。"""
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0, NAVY)
    g.setColorAt(1, BLUE)
    p.fillRect(rect, g)
    glow = QRadialGradient(rect.right() - rect.width() * 0.15, rect.top() + rect.height() * 0.1, rect.width() * 0.7)
    glow.setColorAt(0, QColor(80, 160, 255, 90))
    glow.setColorAt(1, QColor(80, 160, 255, 0))
    p.fillRect(rect, glow)
    p.save()
    p.setClipRect(rect)
    p.setPen(QPen(QColor(255, 255, 255, 16), max(0.5, grid / 36)))
    x = rect.left()
    while x < rect.right():
        p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
        x += grid
    y = rect.top()
    while y < rect.bottom():
        p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        y += grid
    p.restore()


def integral_stroke(p: QPainter, x: float, y: float, h: float, color: QColor, width: float) -> None:
    """手寫感的 ∫（裝飾）。"""
    path = QPainterPath(QPointF(x + h * 0.36, y + h * 0.06))
    path.cubicTo(x + h * 0.30, y - h * 0.04, x + h * 0.18, y + h * 0.02, x + h * 0.18, y + h * 0.22)
    path.cubicTo(x + h * 0.18, y + h * 0.48, x + h * 0.16, y + h * 0.75, x + h * 0.12, y + h * 0.90)
    path.cubicTo(x + h * 0.09, y + h * 1.02, x - h * 0.02, y + h * 1.02, x - h * 0.03, y + h * 0.93)
    p.save()
    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.restore()


def highlight(p: QPainter, x0: float, x1: float, y: float, h: float) -> None:
    """金色的一筆，像用螢光筆在字底下劃過（y 是字的基線，畫在基線下面一點）。"""
    p.save()
    p.setPen(QPen(HILITE, h, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    path = QPainterPath(QPointF(x0, y + h * 0.9))
    path.quadTo(QPointF((x0 + x1) / 2, y + h * 0.55), QPointF(x1, y + h * 0.75))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.restore()


def shadowed_image(p: QPainter, img: QImage, rect: QRectF, radius: float = 8.0, angle: float = 0.0,
                   border: QColor | None = None) -> None:
    """圓角、細框、柔和陰影的截圖。"""
    p.save()
    if angle:
        c = rect.center()
        p.translate(c)
        p.rotate(angle)
        p.translate(-c)
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(10, 0, -1):    # 假的模糊陰影：一圈一圈越來越淡
        p.setBrush(QColor(15, 23, 42, int(5 + (10 - i) * 0.9)))
        r = rect.adjusted(-i * 0.6, -i * 0.3, i * 0.6, i * 0.9 + 2)
        p.drawRoundedRect(r, radius + i * 0.6, radius + i * 0.6)
    clip = QPainterPath()
    clip.addRoundedRect(rect, radius, radius)
    p.setClipPath(clip)
    opaque_image(p, rect, img)
    p.setClipping(False)
    p.setPen(QPen(border if border is not None else QColor("#D0D5DC"), 0.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(rect, radius, radius)
    p.restore()


def opaque_image(p: QPainter, rect: QRectF, img: QImage) -> None:
    """畫圖片之前先換回不透明的筆刷：Qt 的 PDF 輸出會把上一個半透明筆刷的透明度套到圖片上（圖片變淡）。"""
    p.setPen(QColor(0, 0, 0))
    p.setBrush(QColor(0, 0, 0))
    p.drawImage(rect, img)


def crop(img: QImage, box: tuple[float, float, float, float]) -> QImage:
    x0, y0, x1, y1 = box
    return img.copy(int(img.width() * x0), int(img.height() * y0),
                    int(img.width() * (x1 - x0)), int(img.height() * (y1 - y0)))


def keycaps(p: QPainter, lang: str, right: float, base_y: float, keys: str) -> float:
    """在 right 靠右畫一排鍵帽（兩個空白隔開），回傳最左邊的 x。"""
    f = font(lang, 7.2, weight=QFont.Weight.DemiBold)
    fm = QFontMetricsF(f, p.device())
    x = right
    p.save()
    p.setFont(f)
    for key in reversed([k for k in keys.split("  ") if k]):
        w = fm.horizontalAdvance(key) + 9
        r = QRectF(x - w, base_y - 10.5, w, 14)
        p.setPen(QPen(QColor("#C9CFD8"), 0.6))
        p.setBrush(QColor("#F4F6F9"))
        p.drawRoundedRect(r, 3.5, 3.5)
        p.setPen(QPen(QColor("#B4BCC8"), 1.1))
        p.drawLine(QPointF(r.left() + 2.5, r.bottom()), QPointF(r.right() - 2.5, r.bottom()))
        p.setPen(QColor("#3C4350"))
        p.drawText(r.adjusted(0, -0.5, 0, 0), Qt.AlignmentFlag.AlignCenter, key)
        x -= w + 4
    p.restore()
    return x


def text_block(p: QPainter, f: QFont, color: QColor, rect: QRectF, text: str,
               flags=Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, draw: bool = True) -> float:
    """畫一段會換行的字，回傳實際高度。"""
    p.save()
    p.setFont(f)
    br = p.boundingRect(rect, int(flags), text)
    if draw:
        p.setPen(color)
        p.drawText(rect, int(flags), text)
    p.restore()
    return br.height()


# ---- 說明書 -----------------------------------------------------------------------------------
class Guide:
    def __init__(self, lang: str, shots: Path, out: Path):
        from notex import __version__

        self.lang, self.shots, self.out = lang, shots, out
        self.t = GUIDE[lang]
        self.version = __version__
        self.links: list[tuple[int, QRectF, int]] = []     # （第幾頁, 區塊, 跳到第幾頁）
        self.toc: list[tuple[str, int]] = []
        self.page_no = 0

    def img(self, name: str) -> QImage:
        img = QImage(str(self.shots / f"{name}.png"))
        if img.isNull():
            raise FileNotFoundError(self.shots / f"{name}.png")
        return img

    def build(self) -> Path:
        self.out.parent.mkdir(parents=True, exist_ok=True)
        w = QPdfWriter(str(self.out))
        w.setPageSize(QPageSize(QSizeF(PW, PH), QPageSize.Unit.Point))
        w.setPageMargins(QMarginsF(0, 0, 0, 0))
        w.setResolution(72)
        w.setTitle(self.t["doc_title"])
        w.setCreator("NoteX")
        self.writer = w
        p = QPainter(w)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)
        pages = self.t["pages"]
        titles = [self.t["start"]["title"]] + [pg["title"] for pg in pages] + [self.t["last"]["title"]]
        self.cover(p, titles)
        w.newPage()
        self.page_no = 1
        self.start(p)
        for i, pg in enumerate(pages):
            w.newPage()
            self.page_no = i + 2
            self.content(p, pg)
        w.newPage()
        self.page_no = len(pages) + 2
        self.last(p)
        p.end()
        self._finish(titles)
        return self.out

    # 頁首、頁尾
    def header(self, p: QPainter, section: str, title: str, subtitle: str) -> float:
        lang = self.lang
        y = M
        p.setFont(font(lang, 8.5, bold=True))
        p.setPen(ACCENT)
        label = f"{self.page_no:02d}   {section.upper() if lang == 'en' else section}"
        p.drawText(QRectF(M, y, CW, 14), int(Qt.AlignmentFlag.AlignLeft), label)
        y += 18
        h = text_block(p, font(lang, 21, bold=True), INK, QRectF(M, y, CW, 60), title)
        y += h + 2
        h = text_block(p, font(lang, 10.5), GRAY, QRectF(M, y, CW, 40), subtitle)
        return y + h + 14

    def footer(self, p: QPainter) -> None:
        p.setPen(QPen(LINE, 0.6))
        p.drawLine(QPointF(M, PH - 34), QPointF(PW - M, PH - 34))
        p.setFont(font(self.lang, 7.8))
        p.setPen(QColor("#9AA0A6"))
        p.drawText(QRectF(M, PH - 30, CW, 14), int(Qt.AlignmentFlag.AlignLeft), self.t["footer"])
        p.drawText(QRectF(M, PH - 30, CW, 14), int(Qt.AlignmentFlag.AlignRight), str(self.page_no + 1))

    def items(self, p: QPainter, items, x: float, y: float, width: float, cols: int = 2) -> float:
        """功能說明：每項一個粗體標題（右邊鍵帽）加一段說明，排成 cols 欄、同一列對齊。"""
        gap = 20.0
        cw = (width - gap * (cols - 1)) / cols
        tf, df = font(self.lang, 10.5, bold=True), font(self.lang, 9.4)
        for row in range(0, len(items), cols):
            heights = []
            for j, (title, keys, desc) in enumerate(items[row:row + cols]):
                cx = x + j * (cw + gap)
                p.setPen(QPen(ACCENT, 1.6))
                p.drawLine(QPointF(cx, y + 2), QPointF(cx, y + 12))
                left = keycaps(p, self.lang, cx + cw, y + 11.5, keys) if keys else cx + cw
                text_block(p, tf, INK, QRectF(cx + 8, y - 1, left - cx - 12, 16), title,
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                dh = text_block(p, df, QColor("#45494F"), QRectF(cx + 8, y + 18, cw - 8, 200), desc)
                heights.append(18 + dh)
            y += max(heights) + 17
        return y

    # 封面
    def cover(self, p: QPainter, titles: list[str]) -> None:
        from build_icon import draw

        lang, c = self.lang, self.t["cover"]
        band = QRectF(0, 0, PW, 452)
        k = 3.0
        hero = QImage(int(PW * k), int(band.height() * k), QImage.Format.Format_ARGB32_Premultiplied)
        hp = QPainter(hero)
        hp.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        hp.scale(k, k)
        hero_background(hp, band)
        integral_stroke(hp, PW - 120, 40, 170, QColor(255, 255, 255, 30), 7)
        shot = crop(self.img("notes"), (0.33, 0.07, 0.72, 0.62))      # 右邊斜放一張筆記的截圖
        shadowed_image(hp, shot, QRectF(318, 150, 250, 250 * shot.height() / shot.width()), radius=9, angle=-5,
                       border=QColor(255, 255, 255, 70))
        hp.drawImage(QRectF(M - 6, 72, 96, 96), draw(512))
        f = font(lang, 50, bold=True)
        fm = QFontMetricsF(f, p.device())
        highlight(hp, M, M + fm.horizontalAdvance("NoteX") - 4, 262, 7)
        hp.end()
        opaque_image(p, band, hero)
        p.setFont(f)
        p.setPen(Qt.GlobalColor.white)
        p.drawText(QPointF(M - 2, 262), "NoteX")
        p.setFont(font(lang, 20, bold=lang == "zh_TW"))
        p.setPen(QColor(255, 255, 255, 230))
        p.drawText(QPointF(M, 300), c["kicker"])
        text_block(p, font(lang, 12), QColor(255, 255, 255, 205), QRectF(M, 318, 250, 80), c["tagline"])
        # 下半：介紹、目錄
        y = band.bottom() + 30
        y += text_block(p, font(lang, 10.5), INK, QRectF(M, y, CW, 60), c["intro"]) + 22
        p.setFont(font(lang, 12, bold=True))
        p.setPen(INK)
        p.drawText(QPointF(M, y + 10), c["contents"])
        y += 24
        f = font(lang, 10.5)
        fm = QFontMetricsF(f, p.device())
        for i, title in enumerate(titles):
            page = i + 2
            row = QRectF(M, y, CW, 21)
            p.setFont(font(lang, 9, bold=True))
            p.setPen(ACCENT)
            p.drawText(QRectF(M, y, 24, 21), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), f"{i + 1:02d}")
            p.setFont(f)
            p.setPen(INK)
            p.drawText(QRectF(M + 26, y, CW, 21), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)
            tw = fm.horizontalAdvance(title)
            p.setPen(QPen(QColor("#C4C9D0"), 0.8, Qt.PenStyle.DotLine))
            p.drawLine(QPointF(M + 26 + tw + 8, y + 14), QPointF(PW - M - 22, y + 14))
            p.setPen(GRAY)
            p.drawText(QRectF(M, y, CW, 21), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(page))
            self.links.append((0, row, page - 1))
            y += 21
        p.setFont(font(lang, 7.8))
        p.setPen(QColor("#9AA0A6"))
        p.drawText(QRectF(M, PH - 40, CW, 14), int(Qt.AlignmentFlag.AlignLeft), c["meta"].format(version=self.version))

    # 一分鐘上手（含「試試看」的框）
    def start(self, p: QPainter) -> None:
        lang, s = self.lang, self.t["start"]
        y = self.header(p, s["section"], s["title"], s["subtitle"]) + 4
        gap = 14
        cw = (CW - 2 * gap) / 3
        h_max = 0.0
        for i, (title, desc) in enumerate(s["steps"]):
            x = M + i * (cw + gap)
            card = QRectF(x, y, cw, 150)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#F3F6FB"))
            p.drawRoundedRect(card, 10, 10)
            p.setBrush(ACCENT)
            p.drawEllipse(QRectF(x + 14, y + 14, 26, 26))
            p.setFont(font(lang, 12, bold=True))
            p.setPen(Qt.GlobalColor.white)
            p.drawText(QRectF(x + 14, y + 14, 26, 26), int(Qt.AlignmentFlag.AlignCenter), str(i + 1))
            th = text_block(p, font(lang, 11, bold=True), INK, QRectF(x + 14, y + 50, cw - 28, 40), title)
            dh = text_block(p, font(lang, 9), QColor("#45494F"), QRectF(x + 14, y + 56 + th, cw - 28, 120), desc)
            h_max = max(h_max, 56 + th + dh + 14)
        # 卡片高度一致
        y += max(150.0, h_max) + 26
        # 試試看：橫線筆記紙
        box = QRectF(M, y, CW, PH - 60 - y)
        p.setPen(QPen(QColor("#BCD3F7"), 1.0, Qt.PenStyle.DashLine))
        p.setBrush(QColor("#FBFCFE"))
        p.drawRoundedRect(box, 12, 12)
        p.setFont(font(lang, 11, bold=True))
        p.setPen(ACCENT)
        p.drawText(QPointF(box.left() + 18, box.top() + 26), "✎  " + s["try_title"])
        text_block(p, font(lang, 9), GRAY, QRectF(box.left() + 18, box.top() + 34, box.width() - 36, 30), s["try_hint"])
        p.setPen(QPen(QColor("#DCE6F5"), 0.7))
        ly = box.top() + 78
        while ly < box.bottom() - 14:
            p.drawLine(QPointF(box.left() + 18, ly), QPointF(box.right() - 18, ly))
            ly += 26
        self.footer(p)

    # 一般的功能頁
    def content(self, p: QPainter, pg: dict) -> None:
        y = self.header(p, pg["section"], pg["title"], pg["subtitle"])
        shot = crop(self.img(pg["shot"]), pg.get("crop", (0, 0, 1, 1)))
        h = CW * shot.height() / shot.width()
        rect = QRectF(M, y, CW, h)
        shadowed_image(p, shot, rect)
        if pg.get("inset"):
            inset = self.img(pg["inset"])
            iw = 150.0 if pg.get("inset_at") != "top" else 130.0
            ih = iw * inset.height() / inset.width()
            if pg.get("inset_at") == "top":     # 接在書櫃名稱底下，像點開的樣子
                at = QRectF(rect.center().x() - iw * 0.2, rect.top() + 22, iw, ih)
            else:
                at = QRectF(rect.right() - iw - 14, rect.bottom() - ih - 12, iw, ih)
            shadowed_image(p, inset, at, radius=8)
        y = rect.bottom() + 26
        y = self.items(p, pg["items"], M, y, CW)
        if pg.get("note"):
            f = font(self.lang, 9.4)
            nh = text_block(p, f, INK, QRectF(M + 34, y, CW - 48, 60), pg["note"], draw=False)
            box = QRectF(M, y, CW, nh + 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FFF6D6"))
            p.drawRoundedRect(box, 9, 9)
            p.setBrush(QColor("#F5C542"))
            p.drawRoundedRect(QRectF(M, y, 5, box.height()), 2.5, 2.5)
            p.setFont(font(self.lang, 11))
            p.setPen(QColor("#B7791F"))
            p.drawText(QRectF(M + 12, y, 20, box.height()), int(Qt.AlignmentFlag.AlignCenter), "💡")
            text_block(p, f, INK, QRectF(M + 34, y + 11, CW - 48, 60), pg["note"])
        self.footer(p)

    # 最後一頁：設定、快捷鍵、聯絡
    def last(self, p: QPainter) -> None:
        lang, s = self.lang, self.t["last"]
        y = self.header(p, s["section"], s["title"], s["subtitle"])
        shot = self.img(s["shot"])
        sw = 236.0
        sh = sw * shot.height() / shot.width()
        shadowed_image(p, shot, QRectF(M, y, sw, sh))
        yy = self.items(p, s["items"], M + sw + 22, y + 2, CW - sw - 22, cols=1)
        y = max(y + sh, yy) + 20
        p.setFont(font(lang, 12, bold=True))
        p.setPen(INK)
        p.drawText(QPointF(M, y + 10), s["keys_title"])
        y += 22
        keys = s["keys"]
        cols = 3
        rows = math.ceil(len(keys) / cols)
        cw = CW / cols
        f = font(lang, 9)
        for i, (key, action) in enumerate(keys):
            col, row = i // rows, i % rows
            x = M + col * cw
            ky = y + row * 20.5
            left = keycaps(p, lang, x + 84, ky + 12, key)
            del left
            p.setFont(f)
            p.setPen(INK)
            p.drawText(QRectF(x + 90, ky + 1, cw - 92, 16), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), action)
        y += rows * 20.5 + 16
        box = QRectF(M, y, CW, 38)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#EAF2FE"))
        p.drawRoundedRect(box, 9, 9)
        p.setFont(font(lang, 9.5, bold=True))
        p.setPen(ACCENT)
        p.drawText(box.adjusted(16, 0, -16, 0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "✉  " + s["contact"])
        self.footer(p)

    def _finish(self, titles: list[str]) -> None:
        """PyMuPDF：目錄（書籤）、封面目錄的連結、文件資訊。"""
        import pymupdf

        tmp = self.out.with_suffix(".tmp.pdf")
        doc = pymupdf.open(self.out)
        for page_index, rect, target in self.links:
            doc[page_index].insert_link({"kind": pymupdf.LINK_GOTO, "page": target,
                                         "from": pymupdf.Rect(rect.left(), rect.top(), rect.right(), rect.bottom())})
        doc.set_toc([[1, title, i + 2] for i, title in enumerate(titles)])
        doc.set_metadata({"title": self.t["doc_title"], "author": "Chris Zhang", "creator": "NoteX",
                          "subject": f"NoteX {self.version}"})
        doc.save(tmp, garbage=3, deflate=True)
        doc.close()
        tmp.replace(self.out)


# ---- 安裝檔的圖 -----------------------------------------------------------------------------
# Inno Setup 各種螢幕縮放（100%～250%）的圖片區大小：給齊了它會挑剛好的，不用縮放（不糊）
WELCOME_SIZES = ((202, 386), (269, 515), (336, 643), (403, 772), (430, 824), (498, 953), (534, 1022))
SMALL_SIZES = (58, 77, 97, 116, 124, 143, 159)
SLIDE_SIZE = (1000, 440)
# 安裝中輪播圖的寬度：安裝檔執行時挑「放得下的最大一張」原尺寸顯示（Inno 自己縮放圖片很醜）
SLIDE_WIDTHS = (420, 480, 540, 600, 680, 760, 860, 1000)


def welcome_image(w: int, h: int) -> QImage:
    """歡迎頁、完成頁左邊的直幅圖：方格紙深藍底、圖示、NoteX（螢光筆劃過）、手寫 ∫。"""
    from build_icon import draw

    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)
    k = w / 202
    hero_background(p, QRectF(0, 0, w, h), grid=14 * k)
    integral_stroke(p, w * 0.58, h * 0.60, h * 0.30, QColor(255, 255, 255, 34), 5 * k)
    s = int(w * 0.52)
    top = h * 0.22
    p.drawImage(QRectF((w - s) / 2, top, s, s), draw(max(256, s)))
    f = QFont("Segoe UI")
    f.setPixelSize(int(38 * k))
    f.setBold(True)
    p.setFont(f)
    fm = QFontMetricsF(f)
    tw = fm.horizontalAdvance("NoteX")
    base = top + s + 58 * k
    highlight(p, (w - tw) / 2 + 2 * k, (w + tw) / 2 - 2 * k, base, 5 * k)
    p.setPen(Qt.GlobalColor.white)
    p.drawText(QPointF((w - tw) / 2, base), "NoteX")
    f2 = QFont("Segoe UI")
    f2.setPixelSize(int(11.5 * k))
    p.setFont(f2)
    p.setPen(QColor(255, 255, 255, 190))
    sub = "READ · WRITE · SOLVE"
    p.drawText(QPointF((w - QFontMetricsF(f2).horizontalAdvance(sub)) / 2, base + 24 * k), sub)
    p.end()
    return img


def small_image(size: int) -> QImage:
    from build_icon import draw

    return draw(size)


def slide_image(lang: str, shots: Path, index: int) -> QImage:
    """安裝時輪播的一張：左邊標題與一句話、右邊截圖，底下幾個點表示第幾張。圓角外面透明。"""
    title, desc, shot_name, box = SLIDES[lang][index]
    w, h = SLIDE_SIZE
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)
    card = QPainterPath()
    card.addRoundedRect(QRectF(0, 0, w, h), 26, 26)
    p.setClipPath(card)
    hero_background(p, QRectF(0, 0, w, h), grid=26)
    integral_stroke(p, w * 0.30, h * 0.52, h * 0.5, QColor(255, 255, 255, 22), 8)
    shot = crop(QImage(str(shots / f"{shot_name}.png")), box)
    sw = w * 0.56
    sh = sw * shot.height() / shot.width()
    if sh > h * 0.86:
        sh = h * 0.86
        sw = sh * shot.width() / shot.height()
    r = QRectF(w - sw - 34, (h - sh) / 2 + 6, sw, sh)
    shadowed_image(p, shot, r, radius=14, border=QColor(255, 255, 255, 80))
    fam = family(lang)
    f = QFont(fam)
    f.setPixelSize(40 if lang == "zh_TW" else 36)
    f.setBold(True)
    left_w = r.left() - 56 - 30
    th = text_block(p, f, Qt.GlobalColor.white, QRectF(56, 96, left_w, 140), title)
    fm = QFontMetricsF(f)
    first_line = min(fm.horizontalAdvance(title), left_w)
    highlight(p, 58, 56 + first_line * 0.6, 96 + fm.ascent(), 7)
    text_block(p, f, Qt.GlobalColor.white, QRectF(56, 96, left_w, 140), title)
    f2 = QFont(fam)
    f2.setPixelSize(24)
    text_block(p, f2, QColor(255, 255, 255, 215), QRectF(56, 96 + th + 18, left_w, 160), desc)
    n = len(SLIDES[lang])
    for i in range(n):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 235 if i == index else 80))
        dw = 26 if i == index else 9
        x = 56 + sum((26 if j == index else 9) + 8 for j in range(i))
        p.drawRoundedRect(QRectF(x, h - 58, dw, 9), 4.5, 4.5)
    p.end()
    return img


def build_art(langs) -> None:
    OUT_ART.mkdir(parents=True, exist_ok=True)
    for w, h in WELCOME_SIZES:
        welcome_image(w, h).save(str(OUT_ART / f"welcome_{w}.png"))
    for s in SMALL_SIZES:
        small_image(s).save(str(OUT_ART / f"small_{s}.png"))
    for lang in langs:
        for old in OUT_ART.glob(f"slide_{lang}_*.png"):
            old.unlink()
        for i in range(len(SLIDES[lang])):
            img = slide_image(lang, SHOTS / lang, i)
            for w in SLIDE_WIDTHS:
                small = img if w == img.width() else img.scaledToWidth(w, Qt.TransformationMode.SmoothTransformation)
                small.save(str(OUT_ART / f"slide_{lang}_{i + 1}_{w}.png"))


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    langs = [a for a in args if a in LANGS] or list(LANGS)
    reuse = "--reuse" in sys.argv
    for lang in langs:
        shots = SHOTS / lang
        if not (reuse and (shots / "notes.png").exists()):
            print("截圖", lang)
            subprocess.run([sys.executable, str(ROOT / "tools" / "guide_shots.py"), lang, str(shots)], check=True)
    app = QApplication.instance() or QApplication([])
    del app
    for lang in langs:
        out = Guide(lang, SHOTS / lang, OUT_PDF / f"guide_{lang}.pdf").build()
        print("說明書", out.relative_to(ROOT), f"{out.stat().st_size / 1024:.0f} KB")
    build_art(langs)
    print("安裝檔的圖", OUT_ART.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
