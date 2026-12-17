"""鉛筆盒：閱讀器左側的直立工具盤，工具畫成實物（UI_SPEC「鉛筆盒」）。

由上到下：手形、鋼筆、螢光筆、橡皮擦、文字、便利貼、截圖（剪刀，按了是動作不是工具）。
每樣工具躺在一道凹槽裡，選中的往右抽出 12 px、凹槽亮起來。下方是目前工具的顏色圓點（鋼筆／螢光筆／文字）。
快捷鍵在 ReaderWindow 註冊（V P H E T N、Ctrl+Shift+S）。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import ink, skin

TOOLS = [
    ("hand", "手形：拖曳平移、翻頁（V）"),
    ("pen", "鋼筆（P）"),
    ("highlighter", "螢光筆（H）"),
    ("eraser", "橡皮擦：整筆擦掉（E）"),
    ("text", "文字方塊：點頁面打字（T）"),
    ("sticky", "便利貼：點要註解的位置（N）"),
    ("snip", "截圖：拖框複製到剪貼簿（Ctrl+Shift+S）"),
]
SLOT_H = 50
WIDTH = 74
PULL = 12
DOT_R = 8


class PencilCase(QWidget):
    toolChanged = Signal(str)
    colorChanged = Signal(str, str)  # 工具, 顏色
    snipRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedWidth(WIDTH)
        self.setMouseTracking(True)
        self.tool = "hand"
        self.colors = {"pen": ink.PEN_COLORS[0], "highlighter": ink.HIGHLIGHT_COLORS[0], "text": ink.PEN_COLORS[0]}
        self._hover: str | None = None

    # ---- 狀態 -----------------------------------------------------------
    def set_tool(self, tool: str) -> None:
        if tool == "snip":
            self.snipRequested.emit()
            return
        if tool != self.tool:
            self.tool = tool
            self.update()
            self.toolChanged.emit(tool)

    def color(self, tool: str | None = None) -> str:
        return self.colors.get(tool or self.tool, ink.PEN_COLORS[0])

    def _palette(self) -> list[str]:
        if self.tool == "highlighter":
            return ink.HIGHLIGHT_COLORS
        if self.tool in ("pen", "text"):
            return ink.PEN_COLORS
        return []

    # ---- 幾何 -----------------------------------------------------------
    def _slot_rect(self, i: int) -> QRectF:
        return QRectF(0, 10 + i * SLOT_H, WIDTH, SLOT_H)

    def _dot_centers(self) -> list[QPointF]:
        top = 10 + len(TOOLS) * SLOT_H + 18
        return [QPointF(WIDTH / 2, top + i * (2 * DOT_R + 10)) for i in range(len(self._palette()))]

    def _hit(self, pos: QPointF) -> tuple[str, str] | None:
        for i, (name, _) in enumerate(TOOLS):
            if self._slot_rect(i).contains(pos):
                return ("tool", name)
        for c, center in zip(self._palette(), self._dot_centers(), strict=False):
            if (pos - center).manhattanLength() <= DOT_R * 1.6:
                return ("color", c)
        return None

    def mouseMoveEvent(self, ev) -> None:
        hit = self._hit(ev.position())
        name = hit[1] if hit and hit[0] == "tool" else None
        if name != self._hover:
            self._hover = name
            self.setToolTip(dict(TOOLS).get(name, "") if name else "")
            self.update()
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)

    def leaveEvent(self, ev) -> None:
        self._hover = None
        self.update()

    def mousePressEvent(self, ev) -> None:
        hit = self._hit(ev.position())
        if hit is None:
            return
        if hit[0] == "tool":
            self.set_tool(hit[1])
        else:
            self.colors[self.tool] = hit[1]
            self.update()
            self.colorChanged.emit(self.tool, hit[1])

    # ---- 畫 -------------------------------------------------------------
    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # 盒子：深色絨布底 + 右側木邊
        p.fillRect(self.rect(), QColor("#2B3A2E"))
        p.fillRect(self.rect(), skin.brush("linen"))
        p.fillRect(self.rect(), QColor(30, 60, 38, 170))
        g = QLinearGradient(0, 0, 10, 0)
        g.setColorAt(0, QColor(0, 0, 0, 110))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, 10, self.height()), g)
        p.fillRect(QRectF(WIDTH - 5, 0, 5, self.height()), skin.brush("wood"))
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.drawLine(QPointF(WIDTH - 5.5, 0), QPointF(WIDTH - 5.5, self.height()))
        for i, (name, _) in enumerate(TOOLS):
            r = self._slot_rect(i)
            dx = PULL if name == self.tool else (4 if name == self._hover else 0)
            self._groove(p, QRectF(-8, r.top() + 5, WIDTH - 1, SLOT_H - 10), name == self.tool, name == self._hover)
            p.save()
            p.translate(dx - 6, r.center().y())
            p.setPen(Qt.PenStyle.NoPen)
            for k in range(3):  # 物件在凹槽裡的柔和陰影
                p.setBrush(QColor(0, 0, 0, 34))
                p.drawRoundedRect(QRectF(4 - k, -7 + k, WIDTH - 20 + 2 * k, 18), 7, 7)
            getattr(self, f"_draw_{name}")(p)
            p.restore()
        # 顏色圓點
        for c, center in zip(self._palette(), self._dot_centers(), strict=False):
            p.setPen(QPen(QColor(0, 0, 0, 150), 1))
            p.setBrush(QColor(c))
            p.drawEllipse(center, DOT_R, DOT_R)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 80))  # 像一滴顏料的反光
            p.drawEllipse(center + QPointF(-2.2, -2.8), 2.8, 2.0)
            if c == self.color():
                p.setPen(QPen(QColor("white"), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(center, DOT_R + 3, DOT_R + 3)

    @staticmethod
    def _groove(p: QPainter, r: QRectF, selected: bool, hovered: bool) -> None:
        """絨布上壓出來的凹槽：上緣內陰影、下緣一條反光；選中時透出暖光。"""
        path = QPainterPath()
        path.addRoundedRect(r, 11, 11)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor(0, 0, 0, 120))
        g.setColorAt(0.35, QColor(0, 0, 0, 55))
        g.setColorAt(1, QColor(0, 0, 0, 25))
        p.fillPath(path, g)
        if selected or hovered:
            glow = QLinearGradient(r.topLeft(), r.topRight())
            glow.setColorAt(0, QColor(255, 225, 150, 0))
            glow.setColorAt(1, QColor(255, 225, 150, 95 if selected else 35))
            p.fillPath(path, glow)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 38), 1))
        p.drawPath(path.translated(0, 1))
        p.setPen(QPen(QColor(0, 0, 0, 110), 1))
        p.drawPath(path)

    # 每個工具畫在 (0, -12)~(60, 12) 左右的範圍，筆尖朝右
    @staticmethod
    def _body(p: QPainter, rect: QRectF, top: str, bottom: str, radius: float = 4) -> None:
        g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        g.setColorAt(0, QColor(top))
        g.setColorAt(0.45, QColor(top).lighter(125))
        g.setColorAt(1, QColor(bottom))
        p.setBrush(g)
        p.setPen(QPen(QColor(0, 0, 0, 130), 0.8))
        p.drawRoundedRect(rect, radius, radius)

    def _draw_hand(self, p: QPainter) -> None:
        self._body(p, QRectF(4, -12, 52, 24), "#D9D2C3", "#A69C88", 6)
        p.setPen(QColor(70, 60, 45))
        f = skin.ui_font(13)
        p.setFont(f)
        p.drawText(QRectF(4, -12, 52, 24), Qt.AlignmentFlag.AlignCenter, "✋")

    def _draw_pen(self, p: QPainter) -> None:
        color = self.colors["pen"]
        self._body(p, QRectF(0, -6, 40, 12), "#2B2B2B", "#0E0E0E", 5)
        p.setBrush(QColor("#C9A548"))  # 金屬環
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(36, -6, 4, 12))
        nib = QPainterPath()
        nib.moveTo(40, -5)
        nib.lineTo(56, 0)
        nib.lineTo(40, 5)
        nib.closeSubpath()
        p.setBrush(QColor("#D8D8D8"))
        p.setPen(QPen(QColor(80, 80, 80), 0.8))
        p.drawPath(nib)
        p.setPen(QPen(QColor(color), 2))
        p.drawLine(QPointF(48, 0), QPointF(56, 0))
        p.setBrush(QColor(color))  # 筆夾上的顏色標示
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(6, -8, 18, 3), 1.5, 1.5)

    def _draw_highlighter(self, p: QPainter) -> None:
        color = self.colors["highlighter"]
        self._body(p, QRectF(0, -9, 40, 18), color, QColor(color).darker(140).name(), 4)
        p.setBrush(QColor("#EFEFEF"))
        p.setPen(QPen(QColor(0, 0, 0, 110), 0.8))
        p.drawRect(QRectF(40, -7, 6, 14))
        tip = QPainterPath()
        tip.moveTo(46, -6)
        tip.lineTo(56, -3)
        tip.lineTo(56, 5)
        tip.lineTo(46, 6)
        tip.closeSubpath()
        p.setBrush(QColor(color).darker(115))
        p.drawPath(tip)

    def _draw_eraser(self, p: QPainter) -> None:
        self._body(p, QRectF(14, -9, 26, 18), "#3E6FB8", "#24477E", 2)  # 紙套
        self._body(p, QRectF(36, -9, 20, 18), "#F2A8B4", "#C97786", 4)  # 橡皮
        p.setPen(QPen(QColor(255, 255, 255, 150), 1))
        for x in (20, 26, 32):  # 紙套上的壓紋
            p.drawLine(QPointF(x, -6), QPointF(x, 6))

    def _draw_text(self, p: QPainter) -> None:
        self._body(p, QRectF(8, -12, 44, 24), "#F4EEDC", "#CFC5A8", 3)
        p.setPen(QColor(self.colors["text"]))
        f = skin.ui_font(13, bold=True)
        f.setFamily("Times New Roman")
        p.setFont(f)
        p.drawText(QRectF(8, -12, 44, 24), Qt.AlignmentFlag.AlignCenter, "T")

    def _draw_sticky(self, p: QPainter) -> None:
        for i, c in enumerate(("#B8F0A0", "#FFB8D9", "#FFE680")):
            p.setBrush(QColor(c))
            p.setPen(QPen(QColor(0, 0, 0, 80), 0.6))
            p.drawRect(QRectF(14 + i * 4, -12 + i * 2, 28, 22))
        p.setPen(QPen(QColor(120, 100, 40), 1))
        for y in (-1, 4):
            p.drawLine(QPointF(26, y), QPointF(44, y))

    def _draw_snip(self, p: QPainter) -> None:
        p.setPen(QPen(QColor("#9AA3AE"), 2.2))
        p.drawLine(QPointF(26, -2), QPointF(56, -9))
        p.drawLine(QPointF(26, 2), QPointF(56, 9))
        p.setPen(QPen(QColor("#C62828"), 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(16, -6), 6, 4.5)
        p.drawEllipse(QPointF(16, 6), 6, 4.5)
