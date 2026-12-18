"""鉛筆盒：閱讀器左側的直立工具盤，工具畫成實物（UI_SPEC「鉛筆盒」）。

由上到下：手形、鋼筆、螢光筆、圖形、橡皮擦、套索、文字、便利貼、截圖（剪刀，按了是動作不是工具）。
每樣工具躺在一道凹槽裡，選中的往右抽出 12 px、凹槽亮起來。下方是目前工具的顏色圓點，再下面是選項（哪種圖形、整筆或局部擦除）。
鋼筆與螢光筆的選項是形狀校正開關（直線、圓、橢圓、方形，加一個全開／全關），兩支筆共用，開關畫成 iOS 的撥動開關。
視窗矮的時候凹槽會縮短、圓點與選項排成兩欄，讓下面的圓點與選項放得下。
快捷鍵在 ReaderWindow 註冊（V P H S E L T N、Ctrl+Shift+S）。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QWidget

from ..core.geometry import SHAPES
from ..core.shape_fit import KINDS as SNAP_KINDS
from . import ink, skin

TOOLS = [
    ("hand", "手形：拖曳平移、翻頁（V）"),
    ("pen", "鋼筆（P）"),
    ("highlighter", "螢光筆（H）"),
    ("shape", "圖形：直線、箭頭、方框、橢圓；按住 Shift 對齊 45 度或畫正方形、正圓（S）"),
    ("eraser", "橡皮擦：整筆或局部（E）"),
    ("lasso", "套索：圈選筆跡與文字，拖曳移動、拉右下角縮放、Delete 刪除（L）"),
    ("text", "文字方塊：點頁面打字（T）"),
    ("sticky", "便利貼：點要註解的位置（N）"),
    ("snip", "截圖：拖框複製到剪貼簿（Ctrl+Shift+S）"),
]
SNAP_TOOLS = ("pen", "highlighter")
SNAP_TIPS = {
    "line": "直線校正：畫得差不多直的線，放開筆就拉直（接近水平、垂直時擺正）",
    "circle": "圓形校正：畫一圈接近圓的，放開筆變成正圓",
    "ellipse": "橢圓校正：畫一圈扁的，放開筆變成橢圓",
    "rect": "方形校正：一筆畫的方框變成正方形或長方形",
    "all": "形狀校正一鍵全開／全關",
}
OPTIONS = {"shape": list(SHAPES.items()), "eraser": [("stroke", "整筆"), ("part", "局部")],
           **{t: [*SNAP_KINDS.items(), ("all", "全開")] for t in SNAP_TOOLS}}
MAX_OPTIONS = max(len(v) for v in OPTIONS.values())
SLOT_H = 50
MIN_SLOT_H = 34
OPTION_H = 24
COMPACT_H = 600
WIDTH = 74
PULL = 12
DOT_R = 8


class PencilCase(QWidget):
    toolChanged = Signal(str)
    colorChanged = Signal(str, str)  # 工具, 顏色
    snipRequested = Signal()
    snapChanged = Signal(object)     # 開著的形狀校正（set，鍵是 shape_fit.KINDS）

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedWidth(WIDTH)
        self.setMouseTracking(True)
        self.tool = "hand"
        self.colors = {"pen": ink.PEN_COLORS[0], "highlighter": ink.HIGHLIGHT_COLORS[0], "text": ink.PEN_COLORS[0],
                       "shape": ink.PEN_COLORS[2]}
        self.options = {"shape": "arrow", "eraser": "stroke"}
        self.snap: set[str] = set()   # 形狀校正開關（閱讀器從書庫設定載入）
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

    def option(self, tool: str) -> str:
        return self.options[tool]

    def set_snap(self, kinds, notify: bool = True) -> None:
        kinds = {k for k in kinds if k in SNAP_KINDS}
        if kinds != self.snap:
            self.snap = kinds
            self.update()
            if notify:
                self.snapChanged.emit(set(kinds))

    def toggle_snap(self, kind: str) -> None:
        """一個開關切換；kind = "all"：全開時全關，否則全開。"""
        if kind == "all":
            self.set_snap(set() if self.snap == set(SNAP_KINDS) else set(SNAP_KINDS))
        else:
            self.set_snap(self.snap ^ {kind})

    def _palette(self) -> list[str]:
        if self.tool == "highlighter":
            return ink.HIGHLIGHT_COLORS
        if self.tool in ("pen", "text", "shape"):
            return ink.PEN_COLORS
        return []

    # ---- 幾何 -----------------------------------------------------------
    def _slot_rect(self, i: int) -> QRectF:
        h = self._slot_h()
        return QRectF(0, 10 + i * h, WIDTH, h)

    def _slot_h(self) -> float:
        cols = self._columns()
        below = 4 / cols * (2 * DOT_R + 10) + -(-MAX_OPTIONS // cols) * OPTION_H + 40  # 最多四個顏色加 MAX_OPTIONS 個選項
        return max(MIN_SLOT_H, min(SLOT_H, (self.height() - below) / len(TOOLS)))

    def _columns(self) -> int:
        """視窗矮的時候圓點與選項排成兩欄。"""
        return 2 if self.height() < COMPACT_H else 1

    def _option_rects(self) -> list[tuple[str, str, QRectF]]:
        dots = self._dot_centers()
        top = dots[-1].y() + DOT_R + 12 if dots else 10 + len(TOOLS) * self._slot_h() + 10
        cols = self._columns()
        w = (WIDTH - 12) / cols
        return [(value, name, QRectF(4 + i % cols * w, top + i // cols * OPTION_H, w - 2, OPTION_H - 4))
                for i, (value, name) in enumerate(OPTIONS.get(self.tool, []))]

    def _dot_centers(self) -> list[QPointF]:
        top = 10 + len(TOOLS) * self._slot_h() + 18
        cols = self._columns()
        return [QPointF(WIDTH / 2 + (i % cols - (cols - 1) / 2) * 30, top + i // cols * (2 * DOT_R + 10))
                for i in range(len(self._palette()))]

    def _hit(self, pos: QPointF) -> tuple[str, str] | None:
        for i, (name, _) in enumerate(TOOLS):
            if self._slot_rect(i).contains(pos):
                return ("tool", name)
        for c, center in zip(self._palette(), self._dot_centers(), strict=False):
            if (pos - center).manhattanLength() <= DOT_R * 1.6:
                return ("color", c)
        for value, _, r in self._option_rects():
            if r.contains(pos):
                return ("option", value)
        return None

    def mouseMoveEvent(self, ev) -> None:
        hit = self._hit(ev.position())
        name = hit[1] if hit and hit[0] == "tool" else None
        if name != self._hover:
            self._hover = name
            self.setToolTip(dict(TOOLS).get(name, "") if name else "")
            self.update()
        if hit and hit[0] == "option" and self.tool in SNAP_TOOLS:
            self.setToolTip(SNAP_TIPS.get(hit[1], "") + "（Ctrl+Z 可以還原成手繪的樣子）")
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
        elif hit[0] == "option" and self.tool in SNAP_TOOLS:
            self.toggle_snap(hit[1])
        elif hit[0] == "option":
            self.options[self.tool] = hit[1]
            self.update()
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
            self._groove(p, QRectF(-8, r.top() + 4, WIDTH - 1, r.height() - 8), name == self.tool, name == self._hover)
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
        p.setFont(skin.ui_font(9))
        if self.tool in SNAP_TOOLS:
            self._draw_switches(p)
            return
        for value, name, r in self._option_rects():
            on = value == self.options[self.tool]
            p.setPen(QPen(QColor(0, 0, 0, 120), 1))
            p.setBrush(QColor(244, 238, 220, 235) if on else QColor(0, 0, 0, 60))
            p.drawRoundedRect(r, 9, 9)
            p.setPen(QColor("#2B2117") if on else QColor(255, 255, 255, 190))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, name)

    def _draw_switches(self, p: QPainter) -> None:
        """形狀校正：一欄時「文字＋撥動開關」，兩欄（視窗矮）時亮起來的小籤。"""
        all_on = self.snap == set(SNAP_KINDS)
        wide = self._columns() == 1
        for value, name, r in self._option_rects():
            if value == "all":
                p.setPen(QPen(QColor(0, 0, 0, 120), 1))
                p.setBrush(QColor(0, 0, 0, 70))
                p.drawRoundedRect(r, 9, 9)
                p.setPen(QColor(255, 255, 255, 220))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "全關" if all_on else "全開")
                continue
            on = value in self.snap
            if not wide:
                p.setPen(QPen(QColor(0, 0, 0, 120), 1))
                p.setBrush(QColor("#4CD964") if on else QColor(0, 0, 0, 60))
                p.drawRoundedRect(r, 9, 9)
                p.setPen(QColor("#10300F") if on else QColor(255, 255, 255, 190))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, name[0])
                continue
            p.setPen(QColor(255, 255, 255, 215))
            p.drawText(QRectF(r.left() + 2, r.top(), 30, r.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            sw = QRectF(r.right() - 30, r.center().y() - 8, 30, 16)
            track = QPainterPath()
            track.addRoundedRect(sw, 8, 8)
            g = QLinearGradient(sw.topLeft(), sw.bottomLeft())
            g.setColorAt(0, QColor("#3E9E3A") if on else QColor("#9A9A9A"))
            g.setColorAt(1, QColor("#6EE068") if on else QColor("#D8D8D8"))
            p.fillPath(track, g)
            p.setPen(QPen(QColor(0, 0, 0, 140), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)  # 只畫外框（上一個開關的旋鈕筆刷還在，會把軌道蓋成灰色）
            p.drawPath(track)
            knob = QPointF(sw.right() - 8 if on else sw.left() + 8, sw.center().y())
            kg = QLinearGradient(knob.x(), knob.y() - 7, knob.x(), knob.y() + 7)
            kg.setColorAt(0, QColor("#FFFFFF"))
            kg.setColorAt(1, QColor("#CFCFCF"))
            p.setBrush(kg)
            p.setPen(QPen(QColor(0, 0, 0, 110), 0.8))
            p.drawEllipse(knob, 7, 7)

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

    @staticmethod
    def _cylinder(p: QPainter, rect: QRectF, base: str, radius: float = 4) -> None:
        """圓柱形的筆桿：上緣一道亮光（反光），往下漸暗，看起來是圓的而不是扁的。"""
        c = QColor(base)
        g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        g.setColorAt(0, c.lighter(115))
        g.setColorAt(0.22, c.lighter(175) if c.lightness() < 60 else c.lighter(135))
        g.setColorAt(0.4, c)
        g.setColorAt(0.85, c.darker(150))
        g.setColorAt(1, c.darker(185))
        p.setBrush(g)
        p.setPen(QPen(QColor(0, 0, 0, 140), 0.8))
        p.drawRoundedRect(rect, radius, radius)

    @staticmethod
    def _metal(rect: QRectF) -> QLinearGradient:
        g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        g.setColorAt(0, QColor("#FFFFFF"))
        g.setColorAt(0.45, QColor("#C9CED6"))
        g.setColorAt(0.55, QColor("#9AA3AE"))
        g.setColorAt(1, QColor("#E3E7EC"))
        return g

    def _draw_hand(self, p: QPainter) -> None:
        """象牙色的小牌子上一隻張開的手（不用 emoji：每台電腦的 emoji 字型長得不一樣）。"""
        self._body(p, QRectF(4, -12, 52, 24), "#EDE6D6", "#B9AE96", 6)
        hand = QPainterPath()
        hand.addRoundedRect(QRectF(23, -3, 15, 13), 5, 5)                    # 手掌
        for x, top in ((23.2, -8.5), (27.0, -10.5), (30.8, -10.0), (34.6, -7.5)):  # 四根手指
            finger = QPainterPath()
            finger.addRoundedRect(QRectF(x, top, 3.6, 10), 1.8, 1.8)
            hand = hand.united(finger)
        thumb = QPainterPath()
        thumb.addRoundedRect(QRectF(0, -1.9, 10.5, 3.8), 1.9, 1.9)           # 從手掌左側往左上伸出去
        thumb = QTransform().translate(25.5, 5).rotate(215).map(thumb)
        hand = hand.united(thumb)
        g = QLinearGradient(QPointF(0, -11), QPointF(0, 10))
        g.setColorAt(0, QColor("#FBE3C8"))
        g.setColorAt(1, QColor("#E2B48C"))
        p.setPen(QPen(QColor(110, 75, 45), 1.0))
        p.setBrush(g)
        p.drawPath(hand)
        p.setPen(QPen(QColor(150, 105, 70, 150), 0.7))                          # 掌紋
        p.drawLine(QPointF(27, 3), QPointF(33, 1.5))

    def _draw_pen(self, p: QPainter) -> None:
        color = self.colors["pen"]
        self._cylinder(p, QRectF(0, -6, 40, 12), "#2B2B2B", 5)
        ring = QRectF(35, -6, 5, 12)           # 金屬環
        g = QLinearGradient(ring.topLeft(), ring.bottomLeft())
        g.setColorAt(0, QColor("#F6E3A0"))
        g.setColorAt(0.3, QColor("#E2C063"))
        g.setColorAt(1, QColor("#8C6A1E"))
        p.setBrush(g)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(ring)
        band = QRectF(27, -6, 4, 12)           # 筆桿上的色環＝目前的墨水顏色
        p.setBrush(QColor(color))
        p.setOpacity(0.9)
        p.drawRect(band)
        p.setOpacity(1)
        nib = QPainterPath()
        nib.moveTo(40, -5)
        nib.lineTo(56, 0)
        nib.lineTo(40, 5)
        nib.closeSubpath()
        p.setBrush(QColor("#D8D8D8"))
        p.setPen(QPen(QColor(80, 80, 80), 0.8))
        p.drawPath(nib)
        p.setPen(QPen(QColor(60, 60, 60), 0.7))   # 筆尖中間的縫
        p.drawLine(QPointF(45, 0), QPointF(55, 0))
        p.setBrush(QColor(60, 60, 60))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(45, 0), 1.1, 1.1)
        p.setPen(QPen(QColor(color), 1.6))
        p.drawLine(QPointF(53, 0), QPointF(56.5, 0))
        clip = QRectF(5, -8.2, 20, 3)            # 銀色筆夾
        p.setBrush(self._metal(clip))
        p.setPen(QPen(QColor(70, 75, 85), 0.6))
        p.drawRoundedRect(clip, 1.4, 1.4)

    def _draw_highlighter(self, p: QPainter) -> None:
        color = self.colors["highlighter"]
        self._cylinder(p, QRectF(0, -9, 40, 18), color, 4)
        p.setPen(QPen(QColor(0, 0, 0, 45), 0.8))      # 握位的止滑紋
        for x in (8, 11, 14):
            p.drawLine(QPointF(x, -7), QPointF(x, 7))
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

    def _draw_shape(self, p: QPainter) -> None:
        """一把三角板。"""
        tri = QPainterPath()
        tri.moveTo(8, 11)
        tri.lineTo(56, 11)
        tri.lineTo(56, -11)
        tri.closeSubpath()
        hole = QPainterPath()
        hole.moveTo(32, 6)
        hole.lineTo(50, 6)
        hole.lineTo(50, -2)
        hole.closeSubpath()
        p.setBrush(QColor(205, 225, 235, 225))
        p.setPen(QPen(QColor(40, 70, 90, 200), 0.9))
        p.drawPath(tri.subtracted(hole))
        p.setPen(QPen(QColor(self.colors["shape"]), 1))
        for x in range(14, 54, 4):
            p.drawLine(QPointF(x, 11), QPointF(x, 8.5))

    def _draw_lasso(self, p: QPainter) -> None:
        """一圈繩子。"""
        rope = QPainterPath()
        rope.addEllipse(QRectF(22, -10, 32, 17))
        rope.moveTo(24, 3)
        rope.cubicTo(16, 8, 12, 2, 2, 9)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#7A5A2C"), 4))
        p.drawPath(rope)
        pen = QPen(QColor("#E2C48A"), 2.4)
        pen.setDashPattern([1.6, 0.9])
        p.setPen(pen)
        p.drawPath(rope)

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
        """一把剪刀：金屬刀片（微微張開）、螺絲、紅色握把。"""
        pivot = QPointF(28, 0)

        def blade(tip_y: float, side: float) -> QPainterPath:
            path = QPainterPath()
            path.moveTo(pivot.x() - 3, pivot.y() - 2.6 * side)
            path.lineTo(56, tip_y)
            path.lineTo(54, tip_y + 1.8 * side)
            path.lineTo(pivot.x() - 3, pivot.y() + 2.4 * side)
            path.closeSubpath()
            return path

        red = QLinearGradient(QPointF(0, -12), QPointF(0, 12))
        red.setColorAt(0, QColor("#F0675C"))
        red.setColorAt(0.5, QColor("#C62828"))
        red.setColorAt(1, QColor("#8E1A14"))
        for sy in (-1, 1):                                       # 握把：環＋連到螺絲的柄
            ring = QPainterPath()
            ring.addEllipse(QPointF(12, 6.2 * sy), 7.5, 5.2)
            hole = QPainterPath()
            hole.addEllipse(QPointF(12, 6.2 * sy), 4.4, 2.6)
            shank = QPainterPath()
            shank.moveTo(17, 3.6 * sy)
            shank.lineTo(pivot.x() - 2, -1.6 * sy)
            shank.lineTo(pivot.x() - 2, 1.6 * sy)
            shank.lineTo(18.5, 7.5 * sy)
            shank.closeSubpath()
            p.setBrush(red)
            p.setPen(QPen(QColor(90, 15, 10), 0.8))
            p.drawPath(ring.united(shank).subtracted(hole))
        for tip, side in ((-8.5, -1), (8.5, 1)):                 # 刀片
            p.setBrush(self._metal(QRectF(0, min(tip, 0) - 2, 1, abs(tip) + 4)))
            p.setPen(QPen(QColor(70, 75, 85), 0.7))
            p.drawPath(blade(tip, side))
        p.setBrush(self._metal(QRectF(0, -2.4, 1, 4.8)))         # 螺絲
        p.setPen(QPen(QColor(60, 60, 65), 0.7))
        p.drawEllipse(pivot, 2.4, 2.4)
        p.setBrush(QColor(60, 60, 65))
        p.drawEllipse(pivot, 0.7, 0.7)
