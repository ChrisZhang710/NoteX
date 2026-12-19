"""紙張顏色：白、米白、護眼綠、夜間。

頁面圖（RenderClient 給的）永遠是原色，最後畫到畫面上時才染色，所以切換不必重新渲染，截圖與匯出也不受影響。
畫的順序：頁面 → 筆跡與文字方塊 → 染色 → 便利貼標籤等介面元素（標籤不染色）。

夜間 = 整張反相再調暖。反相會讓筆跡顏色跑掉（藍筆變橘），所以夜間畫筆跡時先用 ink_color() 換成
「反相之後剛好是同色調的亮色」。螢光筆是 Multiply 混色，同樣的換法也成立。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from ..i18n import tr

MODES = {"white": tr("白紙"), "cream": tr("米白"), "green": tr("護眼綠"), "night": tr("夜間")}
_MULTIPLY = {"cream": QColor("#FBF4E2"), "green": QColor("#DFEBD3")}
_NIGHT_WARM = QColor("#DED5C3")    # 反相後的白字調成暖灰，不刺眼
_NIGHT_PAPER = QColor("#211F1C")   # 反相後的黑底抬亮成深灰
PAPER_BACK = {"white": (0.975, 0.965, 0.94), "cream": (0.965, 0.94, 0.88), "green": (0.87, 0.92, 0.83),
              "night": (0.17, 0.16, 0.15)}  # 捲頁時紙背的顏色（RGB 0–1）


def paint(p: QPainter, rect: QRectF, mode: str) -> None:
    """把 rect 範圍內已經畫好的內容染色。"""
    if mode not in _MULTIPLY and mode != "night":
        return
    modes = QPainter.CompositionMode
    p.save()
    if mode == "night":
        p.setCompositionMode(modes.CompositionMode_Difference)
        p.fillRect(rect, QColor("white"))
        p.setCompositionMode(modes.CompositionMode_Multiply)
        p.fillRect(rect, _NIGHT_WARM)
        p.setCompositionMode(modes.CompositionMode_Screen)
        p.fillRect(rect, _NIGHT_PAPER)
    else:
        p.setCompositionMode(modes.CompositionMode_Multiply)
        p.fillRect(rect, _MULTIPLY[mode])
    p.restore()


def apply(image: QImage, mode: str) -> QImage:
    """回傳染好色的新圖；白紙直接回傳原圖。"""
    if mode not in _MULTIPLY and mode != "night":
        return image
    out = image.convertToFormat(QImage.Format.Format_RGB32)
    p = QPainter(out)
    paint(p, QRectF(out.rect()), mode)
    p.end()
    return out


def ink_color(color: str, night: bool) -> str:
    """夜間模式下筆跡要用的顏色（還沒反相）。白天原樣回傳。"""
    if not night:
        return color
    c = QColor(color)
    h, s, lightness, _ = c.getHslF()
    shown = QColor.fromHslF(max(0.0, h), s, 1.0 - lightness)  # 想在深色紙上看到的顏色：同色相、明暗對調
    return QColor(255 - shown.red(), 255 - shown.green(), 255 - shown.blue()).name()
