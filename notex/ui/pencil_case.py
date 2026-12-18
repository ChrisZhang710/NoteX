"""鉛筆盒：閱讀器左側的直立工具列（UI_SPEC「鉛筆盒」）。
現代風：素色側欄（style 的 surface2）、工具是 Lucide 線條圖示（ui/icons.py），選中的工具底下一塊淡藍圓角底、圖示變強調色；
鋼筆與螢光筆的圖示右下角有一顆目前顏色的小圓點（GoodNotes 那種做法）。

由上到下：手形、鋼筆、螢光筆、圖形、橡皮擦、套索、文字、便利貼、截圖（剪刀，按了是動作不是工具）。
下方是目前工具的顏色圓點（排成兩欄，矮視窗四欄；筆八色、螢光筆六色），鋼筆／螢光筆／圖形再加一列粗細（細、中、粗），再下面是選項（哪種圖形、整筆或局部擦除）。
鋼筆與螢光筆的選項是形狀校正開關（直線、圓、橢圓、方形，加一個全開／全關），兩支筆共用，開關畫成 iOS 的撥動開關。
視窗矮的時候每格會縮短、圓點與選項排成兩欄，讓下面的圓點與選項放得下。
快捷鍵在 ReaderWindow 註冊（V P H S E L T N、Ctrl+Shift+S）。
"""

from __future__ import annotations

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..core.geometry import SHAPES
from ..core.shape_fit import KINDS as SNAP_KINDS
from . import icons, ink, style

ICONS = {"hand": "hand", "pen": "pen-line", "highlighter": "highlighter", "shape": "shapes", "eraser": "eraser",
         "lasso": "lasso", "text": "type", "sticky": "sticky-note", "snip": "scissors"}
TOOLS = [
    ("hand", "手形：拖曳平移、翻頁（V）"),
    ("pen", "鋼筆（P）"),
    ("highlighter", "螢光筆（H）"),
    ("shape", "圖形：直線、箭頭、方框、橢圓；按住 Shift 對齊 45 度或畫正方形、正圓（S）"),
    ("eraser", "橡皮擦：整筆或局部（E）"),
    ("lasso", "套索：圈選或拖方框選筆跡與文字，拖曳移動、拉右下角縮放、Delete 刪除（L）"),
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
           "lasso": [("free", "自由"), ("rect", "方形")],
           **{t: [*SNAP_KINDS.items(), ("all", "全開")] for t in SNAP_TOOLS}}
MAX_OPTIONS = max(len(v) for v in OPTIONS.values())
SLOT_H = 50
MIN_SLOT_H = 33
OPTION_H = 24
COMPACT_H = 600
WIDTH = 74
TILE_W = 46          # 選中／滑過時那塊圓角底的寬度
DOT_R = 7
DOT_ROW = 2 * DOT_R + 8      # 顏色圓點一列的高度
WIDTH_ROW = 26               # 粗細那一列
WIDTH_TOOLS = ("pen", "highlighter", "shape")   # 圖形用鋼筆的粗細
WIDTH_NAMES = ["細", "中", "粗"]


class PencilCase(QWidget):
    toolChanged = Signal(str)
    colorChanged = Signal(str, str)  # 工具, 顏色
    snipRequested = Signal()
    snapChanged = Signal(object)     # 開著的形狀校正（set，鍵是 shape_fit.KINDS）
    widthsChanged = Signal(object)   # {"pen": 0..2, "highlighter": 0..2}（ink.PEN_WIDTHS／HIGHLIGHT_WIDTHS 的索引）

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedWidth(WIDTH)
        self.setMouseTracking(True)
        self.tool = "hand"
        self.colors = {"pen": ink.PEN_COLORS[0], "highlighter": ink.HIGHLIGHT_COLORS[0], "text": ink.PEN_COLORS[0],
                       "shape": ink.PEN_COLORS[2]}
        self.options = {"shape": "arrow", "eraser": "stroke", "lasso": "free"}
        self.snap: set[str] = set()   # 形狀校正開關（閱讀器從書庫設定載入）
        self.widths = {"pen": 1, "highlighter": 1}   # 粗細（索引；閱讀器從書庫設定載入）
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

    @staticmethod
    def _width_key(tool: str) -> str:
        return "highlighter" if tool == "highlighter" else "pen"

    def stroke_width(self, tool: str | None = None) -> float:
        """目前的筆寬（point）。圖形用鋼筆的粗細。"""
        key = self._width_key(tool or self.tool)
        table = ink.HIGHLIGHT_WIDTHS if key == "highlighter" else ink.PEN_WIDTHS
        return table[self.widths[key]]

    def set_widths(self, widths, notify: bool = True) -> None:
        new = dict(self.widths)
        for key in new:
            v = (widths or {}).get(key)
            if isinstance(v, int) and 0 <= v < len(WIDTH_NAMES):
                new[key] = v
        if new != self.widths:
            self.widths = new
            self.update()
            if notify:
                self.widthsChanged.emit(dict(new))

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
        dot_rows = -(-len(ink.PEN_COLORS) // self._dot_columns())
        below = dot_rows * self._dot_row() + WIDTH_ROW + -(-MAX_OPTIONS // cols) * self._option_h() + 46  # 最多的顏色、粗細、選項
        return max(MIN_SLOT_H, min(SLOT_H, (self.height() - below) / len(TOOLS)))

    def _columns(self) -> int:
        """視窗矮的時候選項排成兩欄。"""
        return 2 if self.height() < COMPACT_H else 1

    def _dot_columns(self) -> int:
        """顏色圓點平常兩欄，視窗矮時四欄（圓點也縮小），下面的粗細與選項才放得下。"""
        return 4 if self.height() < COMPACT_H else 2

    def _option_h(self) -> float:
        return OPTION_H - 2 if self._columns() == 2 else OPTION_H

    def _dot_r(self) -> float:
        return DOT_R - 1.5 if self._dot_columns() == 4 else DOT_R

    def _dot_row(self) -> float:
        return 2 * self._dot_r() + 6 if self._dot_columns() == 4 else DOT_ROW

    def _width_rects(self) -> list[QRectF]:
        """粗細三格（只有鋼筆、螢光筆、圖形有）。"""
        if self.tool not in WIDTH_TOOLS:
            return []
        dots = self._dot_centers()
        top = (dots[-1].y() + self._dot_r() + 8) if dots else 10 + len(TOOLS) * self._slot_h() + 10
        w = (WIDTH - 12) / 3
        return [QRectF(6 + i * w, top, w - 2, WIDTH_ROW - 4) for i in range(len(WIDTH_NAMES))]

    def _option_rects(self) -> list[tuple[str, str, QRectF]]:
        widths = self._width_rects()
        dots = self._dot_centers()
        if widths:
            top = widths[-1].bottom() + (8 if self._columns() == 1 else 5)
        else:
            top = dots[-1].y() + self._dot_r() + 12 if dots else 10 + len(TOOLS) * self._slot_h() + 10
        cols, oh = self._columns(), self._option_h()
        w = (WIDTH - 12) / cols
        return [(value, name, QRectF(4 + i % cols * w, top + i // cols * oh, w - 2, oh - 4))
                for i, (value, name) in enumerate(OPTIONS.get(self.tool, []))]

    def _dot_centers(self) -> list[QPointF]:
        cols, r = self._dot_columns(), self._dot_r()
        top = 10 + len(TOOLS) * self._slot_h() + 8 + r
        gap = 2 * r + (12 if cols == 2 else 4)
        return [QPointF(WIDTH / 2 + (i % cols - (cols - 1) / 2) * gap, top + i // cols * self._dot_row())
                for i in range(len(self._palette()))]

    def _hit(self, pos: QPointF) -> tuple[str, str] | None:
        for i, (name, _) in enumerate(TOOLS):
            if self._slot_rect(i).contains(pos):
                return ("tool", name)
        near = [(QLineF(pos, center).length(), c) for c, center in zip(self._palette(), self._dot_centers(), strict=False)]
        if near and min(near)[0] <= self._dot_r() + 4:   # 圓點排很密時選最近的那顆
            return ("color", min(near)[1])
        for i, r in enumerate(self._width_rects()):
            if r.adjusted(-1, -2, 1, 2).contains(pos):
                return ("width", str(i))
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
        elif hit and hit[0] == "width":
            self.setToolTip(f"筆的粗細：{WIDTH_NAMES[int(hit[1])]}")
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
        elif hit[0] == "width":
            self.set_widths({self._width_key(self.tool): int(hit[1])})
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
        # 側欄：素色底＋右邊一條細線
        p.fillRect(self.rect(), style.c("surface2"))
        p.setPen(QPen(style.c("line"), 1))
        p.drawLine(QPointF(WIDTH - 0.5, 0), QPointF(WIDTH - 0.5, self.height()))
        dpr = self.devicePixelRatioF()
        for i, (name, _) in enumerate(TOOLS):
            r = self._slot_rect(i)
            selected = name == self.tool
            tile = QRectF(WIDTH / 2 - TILE_W / 2, r.top() + 3, TILE_W, r.height() - 6)
            self._tile(p, tile, selected, name == self._hover)
            size = int(min(24, r.height() - 14))
            box = QRectF(tile.center().x() - size / 2, tile.center().y() - size / 2, size, size)
            icons.draw(p, ICONS[name], box, style.c("accent") if selected else style.c("text"), dpr)
            if name in ("pen", "highlighter"):          # 目前顏色
                dot = QPointF(box.right() + 1, box.bottom())
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(style.c("surface2"))           # 和圖示線條隔開的一圈底色（選中時再疊上淡藍底，才和圓角底同色）
                p.drawEllipse(dot, 6, 6)
                if selected:
                    p.setBrush(style.c("accent_soft"))
                    p.drawEllipse(dot, 6, 6)
                p.setPen(QPen(style.c("line2"), 0.8))      # 細外框：黑色在深色模式也看得到
                p.setBrush(QColor(self.colors[name]))
                p.drawEllipse(dot, 4.2, 4.2)
        # 顏色圓點
        r = self._dot_r()
        for c, center in zip(self._palette(), self._dot_centers(), strict=False):
            p.setPen(QPen(style.c("line2"), 1))
            p.setBrush(QColor(c))
            p.drawEllipse(center, r, r)
            if c == self.color():
                p.setPen(QPen(style.c("accent"), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(center, r + 2.5, r + 2.5)
        self._draw_widths(p)
        p.setFont(style.font(8.5, "medium"))
        if self.tool in SNAP_TOOLS:
            self._draw_switches(p)
            return
        for value, name, r in self._option_rects():
            on = value == self.options[self.tool]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(style.c("accent") if on else style.c("hover"))
            p.drawRoundedRect(r, 8, 8)
            p.setPen(style.c("on_accent") if on else style.c("text"))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, name)

    def _draw_widths(self, p: QPainter) -> None:
        """粗細三格：每格畫一小段目前顏色、對應粗細的線，選中的格子淡藍底。"""
        rects = self._width_rects()
        if not rects:
            return
        key = self._width_key(self.tool)
        color = QColor(self.color())
        if key == "highlighter":
            color.setAlpha(170)
        for i, r in enumerate(rects):
            on = i == self.widths[key]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(style.c("accent_soft") if on else style.c("hover"))
            p.drawRoundedRect(r, 7, 7)
            shown = (1.2, 2.4, 4.2)[i] if key == "pen" else (4.0, 7.0, 10.0)[i]
            pen = QPen(color, min(shown, r.height() - 6))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap if key == "pen" else Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            y = r.center().y()
            p.drawLine(QPointF(r.left() + 5, y), QPointF(r.right() - 5, y))
            if on:
                p.setPen(QPen(style.c("accent"), 1.2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 7, 7)

    def _draw_switches(self, p: QPainter) -> None:
        """形狀校正：一欄時「文字＋撥動開關」，兩欄（視窗矮）時亮起來的小籤。"""
        all_on = self.snap == set(SNAP_KINDS)
        wide = self._columns() == 1
        for value, name, r in self._option_rects():
            if value == "all":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(style.c("hover"))
                p.drawRoundedRect(r, 8, 8)
                p.setPen(style.c("accent"))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "全關" if all_on else "全開")
                continue
            on = value in self.snap
            if not wide:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(style.c("accent") if on else style.c("hover"))
                p.drawRoundedRect(r, 8, 8)
                p.setPen(style.c("on_accent") if on else style.c("text2"))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, name[0])
                continue
            p.setPen(style.c("text"))
            p.drawText(QRectF(r.left() + 2, r.top(), 30, r.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            sw = QRectF(r.right() - 28, r.center().y() - 8, 28, 16)
            track = QPainterPath()
            track.addRoundedRect(sw, 8, 8)
            p.fillPath(track, style.c("accent") if on else style.c("line2"))
            knob = QPointF(sw.right() - 8 if on else sw.left() + 8, sw.center().y())
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 40))
            p.drawEllipse(knob + QPointF(0, 0.8), 6.6, 6.6)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(knob, 6.4, 6.4)

    @staticmethod
    def _tile(p: QPainter, r: QRectF, selected: bool, hovered: bool) -> None:
        """選中的工具底下一塊淡藍圓角底；滑過時淡灰底；其他時候什麼都不畫。"""
        if not (selected or hovered):
            return
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        p.fillPath(path, style.c("accent_soft") if selected else style.c("hover"))
