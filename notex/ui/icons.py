"""線條圖示：Lucide（ISC 授權，notex/resources/icons/tools/，來源見 resources/ASSETS.md）。

SVG 的 stroke 是 currentColor，畫的時候換成指定顏色（淺色／深色模式、選中時的強調色），
線寬改成 1.75（Lucide 預設 2，在 24 px 下偏粗）。結果依（名稱、顏色、大小、DPR）快取成 QPixmap。
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..paths import resource_dir

STROKE = "1.75"


@lru_cache(maxsize=32)
def _source(name: str) -> str:
    path = resource_dir() / "icons" / "tools" / f"{name}.svg"
    return path.read_text(encoding="utf-8")


@lru_cache(maxsize=256)
def _pixmap(name: str, hex_color: str, opacity: float, size: int, dpr: float) -> QPixmap:
    # Qt 的 SVG 解析器不認 rgba()，透明度另外用 stroke-opacity
    svg = (_source(name).replace('stroke="currentColor"', f'stroke="{hex_color}" stroke-opacity="{opacity:.3f}"')
           .replace("currentColor", hex_color).replace('stroke-width="2"', f'stroke-width="{STROKE}"'))
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    px = max(1, round(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p, QRectF(0, 0, px, px))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def pixmap(name: str, color: QColor, size: int = 24, dpr: float = 1.0) -> QPixmap:
    """名稱是 resources/icons/tools 裡的檔名（不含 .svg）。"""
    return _pixmap(name, color.name(), round(color.alphaF(), 3), size, round(dpr, 2))


def draw(p: QPainter, name: str, rect: QRectF, color: QColor, dpr: float = 1.0) -> None:
    """把圖示畫在 rect 中央（rect 取短邊當大小）。"""
    size = int(min(rect.width(), rect.height()))
    pm = pixmap(name, color, size, dpr)
    p.drawPixmap(int(rect.center().x() - size / 2), int(rect.center().y() - size / 2), pm)
