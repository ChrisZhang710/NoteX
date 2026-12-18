"""產生 NoteX 的程式圖示：notex/resources/notex.ico（多尺寸）與 notex/resources/icons/notex.png（256 px）。

用法：.venv\\Scripts\\python tools\\build_icon.py

圖案：藍色布面精裝書，燙金 N、金色框線、米色書頁切口、紅色書籤緞帶。全部用 QPainter 向量畫，
每個尺寸各自畫一次（不是大圖縮小），16 px 也清楚；48 px 以下省略細節（框線、布紋）。
改了圖案就重跑，再重新打包（packaging/notex.spec 與 notex.iss 都用這個 .ico）。
"""

from __future__ import annotations

import sys
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (QBrush, QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter,  # noqa: E402
                           QPainterPath, QPen, QRadialGradient, QTransform)

from notex.ui import skin  # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
OUT_ICO = ROOT / "notex" / "resources" / "notex.ico"
OUT_PNG = ROOT / "notex" / "resources" / "icons" / "notex.png"


def draw(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.scale(size / 256, size / 256)   # 以 256×256 設計
    detail = size >= 48

    # 落在桌上的影子
    shadow = QRadialGradient(QPointF(132, 232), 110)
    shadow.setColorAt(0, QColor(0, 0, 0, 110))
    shadow.setColorAt(1, QColor(0, 0, 0, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(shadow)
    p.drawEllipse(QRectF(24, 214, 216, 34))

    # 書頁切口（封面後面露出的米色紙）
    pages = QPainterPath()
    pages.addRoundedRect(QRectF(46, 30, 178, 196), 10, 10)
    g = QLinearGradient(QPointF(0, 30), QPointF(0, 226))
    g.setColorAt(0, QColor("#FFF9EC"))
    g.setColorAt(1, QColor("#E6D9BD"))
    p.setBrush(g)
    p.setPen(QPen(QColor(120, 100, 70), 2))
    p.drawPath(pages)
    if detail:  # 紙張一頁頁的細線
        p.setPen(QPen(QColor(170, 150, 115, 150), 1.2))
        for i in range(5):
            x = 211 + i * 2.4
            p.drawLine(QPointF(x, 44), QPointF(x, 214))
            y = 214 + i * 2.2
            p.drawLine(QPointF(60, y), QPointF(208, y))

    # 紅色書籤緞帶（夾在書頁裡，從下緣垂出來）
    ribbon = QPainterPath()
    ribbon.moveTo(168, 200)
    ribbon.lineTo(190, 200)
    ribbon.lineTo(190, 248)
    ribbon.lineTo(179, 238)
    ribbon.lineTo(168, 248)
    ribbon.closeSubpath()
    g = QLinearGradient(QPointF(168, 0), QPointF(190, 0))
    g.setColorAt(0, QColor("#B3202A"))
    g.setColorAt(0.5, QColor("#E2414B"))
    g.setColorAt(1, QColor("#9C1820"))
    p.setBrush(g)
    p.setPen(QPen(QColor(90, 10, 15), 1.5))
    p.drawPath(ribbon)

    # 封面：藍色布面
    cover_rect = QRectF(30, 18, 178, 200)
    cover = QPainterPath()
    cover.addRoundedRect(cover_rect, 12, 12)
    g = QLinearGradient(cover_rect.topLeft(), cover_rect.bottomRight())
    g.setColorAt(0, QColor("#3F6FB6"))
    g.setColorAt(0.55, QColor("#244D8C"))
    g.setColorAt(1, QColor("#17325F"))
    p.setBrush(g)
    p.setPen(QPen(QColor(12, 28, 58), 2.5))
    p.drawPath(cover)
    if detail:  # 布紋：亞麻材質淡淡疊上去
        p.save()
        p.setClipPath(cover)
        p.setOpacity(0.22)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Overlay)
        tex = QBrush(skin.texture("linen"))
        tex.setTransform(QTransform().scale(0.5, 0.5))
        p.fillPath(cover, tex)
        p.restore()

    # 書背：左邊一條較深的布＋壓痕高光
    spine = QPainterPath()
    spine.addRoundedRect(QRectF(30, 18, 30, 200), 12, 12)
    spine = spine.intersected(cover)
    g = QLinearGradient(QPointF(30, 0), QPointF(60, 0))
    g.setColorAt(0, QColor(10, 22, 48, 200))
    g.setColorAt(0.6, QColor(10, 22, 48, 60))
    g.setColorAt(1, QColor(10, 22, 48, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawPath(spine)
    p.setPen(QPen(QColor(255, 255, 255, 70), 2))
    p.drawLine(QPointF(58, 26), QPointF(58, 210))
    p.setPen(QPen(QColor(0, 0, 0, 90), 2))
    p.drawLine(QPointF(61, 26), QPointF(61, 210))

    # 封面上緣的光澤
    gloss = QLinearGradient(QPointF(0, 18), QPointF(0, 110))
    gloss.setColorAt(0, QColor(255, 255, 255, 70))
    gloss.setColorAt(1, QColor(255, 255, 255, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gloss)
    p.drawPath(cover)

    gold = QLinearGradient(QPointF(0, 50), QPointF(0, 190))
    gold.setColorAt(0, QColor("#FFF0B0"))
    gold.setColorAt(0.45, QColor("#E3B94F"))
    gold.setColorAt(0.55, QColor("#C99A2E"))
    gold.setColorAt(1, QColor("#F2D47A"))

    if detail:  # 燙金框線
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(74, 36, 118, 164), 6, 6)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 90), 3))
        p.drawPath(frame.translated(0, 1.5))
        p.setPen(QPen(QBrush(gold), 2.6))
        p.drawPath(frame)

    # 燙金 N：先畫一層壓下去的陰影，再畫金色
    font = QFont("Georgia")
    font.setBold(True)
    font.setPixelSize(132)
    n = QPainterPath()
    n.addText(0, 0, font, "N")
    box = n.boundingRect()
    n.translate(133 - box.center().x(), 118 - box.center().y())
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(5, 15, 35, 150))
    p.drawPath(n.translated(0, 3))
    p.setBrush(gold)
    p.setPen(QPen(QColor(120, 85, 20), 1.6 if detail else 0.01))
    p.drawPath(n)
    p.end()
    return img


def to_pil(img: QImage) -> Image.Image:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return Image.open(BytesIO(bytes(buf.data()))).convert("RGBA")


def main() -> int:
    QGuiApplication(sys.argv)
    images = [to_pil(draw(s)) for s in SIZES]
    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    images[-1].save(OUT_PNG)
    # 最大的當主圖，其餘各尺寸用各自畫好的那張（不讓 Pillow 縮圖）
    images[-1].save(OUT_ICO, format="ICO", sizes=[(s, s) for s in SIZES], append_images=images[:-1])
    print(f"{OUT_ICO.relative_to(ROOT)}（{OUT_ICO.stat().st_size // 1024} KB，{len(SIZES)} 種尺寸）、{OUT_PNG.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
