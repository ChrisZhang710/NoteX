"""筆的調色盤與粗細：鉛筆盒顏色圓點最後的「＋」點開的小視窗（UI_SPEC「鉛筆盒」）。

內容由上到下：色域方塊（左右＝飽和度，上下＝明暗）、色相條、色碼欄、最近用過的顏色、粗細拉桿、預覽。
改了立刻生效（發 colorPicked／widthPicked），點視窗外面或按 Esc 就關掉。

螢光筆不能選太深的顏色：它用 Multiply 疊在字上，深色會把字蓋掉。所以螢光筆的色域方塊只畫得出夠淺的顏色
（HSL 亮度 HIGHLIGHT_MIN_L 以上），打色碼也會被 ink.highlighter_safe 調淺。
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QSlider, QVBoxLayout, QWidget

from ..i18n import tr
from . import ink, style

FIELD_W, FIELD_H = 236, 140
HUE_H = 14
SLIDER_STEPS = 200
WIDTH_RANGE = {"pen": (0.3, 8.0), "highlighter": (3.0, 30.0)}   # point
MAX_RECENT = 8


def width_to_slider(width: float, kind: str) -> int:
    """粗細用對數刻度：細的那頭差一點點就很明顯，粗的那頭不用那麼細。"""
    lo, hi = WIDTH_RANGE[kind]
    width = min(max(width, lo), hi)
    return round(math.log(width / lo) / math.log(hi / lo) * SLIDER_STEPS)


def slider_to_width(value: int, kind: str) -> float:
    lo, hi = WIDTH_RANGE[kind]
    return round(lo * (hi / lo) ** (value / SLIDER_STEPS), 1)


class ColorField(QWidget):
    """色域方塊＋下面的色相條。pen：HSV（右上最鮮豔、往下變黑）；highlighter：HSL，只有淺色那一段。"""

    changed = Signal(str)

    def __init__(self, kind: str, color: str):
        super().__init__()
        self.kind = kind
        self.setFixedSize(FIELD_W, FIELD_H + 8 + HUE_H)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._image: QImage | None = None
        self._image_hue = -1.0
        self._drag = ""               # field / hue
        self.set_color(color)

    # ---- 顏色 ↔ 位置 ------------------------------------------------------
    def set_color(self, color: str) -> None:
        c = QColor(color)
        hue = c.hslHueF() if self.kind == "highlighter" else c.hsvHueF()
        if hue >= 0:                  # 灰色沒有色相：保留原本的
            self.hue = hue
        elif not hasattr(self, "hue"):
            self.hue = 0.0
        if self.kind == "highlighter":
            self.sx = c.hslSaturationF()
            lo = ink.HIGHLIGHT_MIN_L
            self.sy = 1 - (min(max(c.lightnessF(), lo), 1.0) - lo) / (1.0 - lo)
        else:
            self.sx, self.sy = c.hsvSaturationF(), 1 - c.valueF()
        self.update()

    def color_at(self, sx: float, sy: float) -> str:
        """方塊裡 (sx, sy)（0–1）的顏色。"""
        if self.kind == "highlighter":
            lo = ink.HIGHLIGHT_MIN_L
            return QColor.fromHslF(self.hue, sx, 1.0 - sy * (1.0 - lo)).name()
        return QColor.fromHsvF(self.hue, sx, 1 - sy).name()

    def color(self) -> str:
        return self.color_at(self.sx, self.sy)

    def _field_image(self) -> QImage:
        """整塊色域用 numpy 一次算好（換色相時才重算）。公式見模組說明。"""
        if self._image is not None and self._image_hue == self.hue:
            return self._image
        pure = QColor.fromHsvF(self.hue, 1, 1)
        h_rgb = np.array([pure.redF(), pure.greenF(), pure.blueF()])
        s = np.linspace(0, 1, FIELD_W)[None, :, None]
        t = np.linspace(0, 1, FIELD_H)[:, None, None]
        if self.kind == "highlighter":
            light = 1.0 - t * (1.0 - ink.HIGHLIGHT_MIN_L)
            chroma = (1 - np.abs(2 * light - 1)) * s
            rgb = light + chroma * (h_rgb - 0.5)
        else:
            rgb = (1 - t) * (1 - s + s * h_rgb)
        arr = np.empty((FIELD_H, FIELD_W, 4), np.uint8)
        arr[..., :3] = np.clip(rgb[..., ::-1] * 255 + 0.5, 0, 255)  # QImage 的 RGB32 在記憶體裡是 B G R A
        arr[..., 3] = 255
        self._image = QImage(arr.tobytes(), FIELD_W, FIELD_H, FIELD_W * 4, QImage.Format.Format_RGB32).copy()
        self._image_hue = self.hue
        return self._image

    # ---- 滑鼠 -----------------------------------------------------------
    def mousePressEvent(self, ev) -> None:
        self._drag = "field" if ev.position().y() < FIELD_H + 4 else "hue"
        self._pick(ev.position())

    def mouseMoveEvent(self, ev) -> None:
        if self._drag:
            self._pick(ev.position())

    def mouseReleaseEvent(self, ev) -> None:
        self._drag = ""

    def _pick(self, pos: QPointF) -> None:
        if self._drag == "field":
            self.sx = min(max(pos.x() / (FIELD_W - 1), 0.0), 1.0)
            self.sy = min(max(pos.y() / (FIELD_H - 1), 0.0), 1.0)
        else:
            self.hue = min(max(pos.x() / (FIELD_W - 1), 0.0), 0.999)
        self.update()
        self.changed.emit(self.color())

    # ---- 畫 -------------------------------------------------------------
    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        field = QPainterPath()
        field.addRoundedRect(QRectF(0, 0, FIELD_W, FIELD_H), 8, 8)
        p.setClipPath(field)
        p.drawImage(0, 0, self._field_image())
        p.setClipping(False)
        p.setPen(QPen(style.c("line2"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(field)
        mark = QPointF(self.sx * (FIELD_W - 1), self.sy * (FIELD_H - 1))
        p.setPen(QPen(QColor("white"), 2.2))
        p.setBrush(QColor(self.color()))
        p.drawEllipse(mark, 7, 7)
        p.setPen(QPen(QColor(0, 0, 0, 90), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(mark, 8.2, 8.2)
        # 色相條
        bar = QRectF(0, FIELD_H + 8, FIELD_W, HUE_H)
        grad = QLinearGradient(bar.topLeft(), bar.topRight())
        for i in range(7):
            grad.setColorAt(i / 6, QColor.fromHsvF(min(i / 6, 0.999), 1, 1))
        p.setPen(QPen(style.c("line2"), 1))
        p.setBrush(grad)
        p.drawRoundedRect(bar, HUE_H / 2, HUE_H / 2)
        knob = QPointF(self.hue * (FIELD_W - 1), bar.center().y())
        p.setPen(QPen(QColor("white"), 2.2))
        p.setBrush(QColor.fromHsvF(self.hue, 1, 1))
        p.drawEllipse(knob, HUE_H / 2 + 1, HUE_H / 2 + 1)


class WidthPreview(QWidget):
    """一小段波浪線，用目前的顏色和粗細畫（和書頁上 100% 縮放時一樣粗）。"""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(46)
        self.color, self.width_pt, self.highlighter = "#000000", 1.4, False

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(style.c("line"), 1))
        p.setBrush(QColor("#FFFFFF"))   # 書頁是白的，預覽也用白底，才看得出螢光筆真正的樣子
        p.drawRoundedRect(r, 8, 8)
        zoom = 96 / 72                  # 100% 縮放：1 point = 96/72 像素
        if self.highlighter:            # 螢光筆底下放一行字，看得出會不會把字蓋掉
            p.setPen(QColor("#202020"))
            p.setFont(style.font(10))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, tr("螢光筆 highlight 示範"))
        path = QPainterPath()
        y = r.center().y()
        path.moveTo(r.left() + 16, y)
        for i in range(1, 41):
            x = r.left() + 16 + (r.width() - 32) * i / 40
            path.lineTo(x, y + (0 if self.highlighter else math.sin(i / 40 * math.tau) * 8))
        pen = QPen(QColor(self.color), max(0.6, self.width_pt * zoom))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap if self.highlighter else Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        if self.highlighter:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)


class InkPicker(QFrame):
    """kind：pen（鋼筆、文字、圖形共用這組顏色）或 highlighter。with_width：這個工具有沒有粗細。"""

    colorPicked = Signal(str)
    widthPicked = Signal(float)
    closed = Signal()

    def __init__(self, parent: QWidget, kind: str, title: str, color: str, width: float | None,
                 recent: list[str]):
        super().__init__(parent, Qt.WindowType.Popup)
        self.kind = kind
        self.setObjectName("InkPicker")
        style.sheet(self, "QFrame#InkPicker { background: @surface; border: 1px solid @line2; border-radius: 12px; }"
                          " QLabel { color: @text2; } QLabel#Title { color: @text; }"
                          " QLineEdit { background: @field; color: @text; border: 1px solid @line2;"
                          " border-radius: 6px; padding: 3px 6px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        head = QLabel(title)
        head.setObjectName("Title")
        head.setFont(style.font(10.5, "bold"))
        lay.addWidget(head)
        self.field = ColorField(kind, color)
        self.field.changed.connect(self._field_changed)
        lay.addWidget(self.field)

        row = QHBoxLayout()
        row.addWidget(QLabel(tr("色碼")))
        self.hex = QLineEdit(QColor(color).name().upper())
        self.hex.setMaxLength(7)
        self.hex.setFixedWidth(86)
        self.hex.editingFinished.connect(self._hex_entered)
        row.addWidget(self.hex)
        row.addStretch(1)
        self.note = QLabel("")         # 螢光筆被調淺時說一聲
        style.sheet(self.note, "color: @warn;")
        row.addWidget(self.note)
        lay.addLayout(row)

        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(6)
        self._recent_buttons: list[QWidget] = []
        if recent:
            label = QLabel(tr("最近用過"))
            lay.addWidget(label)
            for c in recent[:MAX_RECENT]:
                b = _RecentDot(c)
                b.clicked.connect(self._recent_clicked)
                self.recent_row.addWidget(b)
                self._recent_buttons.append(b)
            self.recent_row.addStretch(1)
            lay.addLayout(self.recent_row)

        self.slider = None
        self.preview = WidthPreview()
        self.preview.highlighter = kind == "highlighter"
        self.preview.color = QColor(color).name()
        if width is not None:
            wrow = QHBoxLayout()
            wrow.addWidget(QLabel(tr("粗細")))
            self.slider = QSlider(Qt.Orientation.Horizontal)
            self.slider.setRange(0, SLIDER_STEPS)
            self.slider.setValue(width_to_slider(width, kind))
            self.slider.valueChanged.connect(self._slider_moved)
            wrow.addWidget(self.slider, 1)
            self.width_label = QLabel()
            self.width_label.setFixedWidth(52)
            self.width_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            wrow.addWidget(self.width_label)
            lay.addLayout(wrow)
            self.preview.width_pt = width
            self._show_width(width)
        else:
            self.preview.width_pt = 1.4
        lay.addWidget(self.preview)
        self.adjustSize()

    # ---- 顏色 -----------------------------------------------------------
    def _apply(self, color: str, from_field: bool = False) -> None:
        if self.kind == "highlighter":
            safe = ink.highlighter_safe(color)
            self.note.setText("" if safe == color.lower() else tr("已調淺，不會蓋住字"))
            color = safe
        if not from_field:
            self.field.set_color(color)
        self.hex.setText(color.upper())
        self.preview.color = color
        self.preview.update()
        self.colorPicked.emit(color)

    def _field_changed(self, color: str) -> None:
        self._apply(color, from_field=True)

    def _hex_entered(self) -> None:
        text = self.hex.text().strip()
        if not text.startswith("#"):
            text = "#" + text
        c = QColor(text)
        if len(text) == 7 and c.isValid():
            self._apply(c.name())
        else:
            self.hex.setText(self.field.color().upper())   # 看不懂的色碼：改回目前的顏色

    def _recent_clicked(self, color: str) -> None:
        self._apply(color)

    def color(self) -> str:
        return self.hex.text().lower()

    # ---- 粗細 -----------------------------------------------------------
    def _slider_moved(self, value: int) -> None:
        width = slider_to_width(value, "highlighter" if self.kind == "highlighter" else "pen")
        self._show_width(width)
        self.preview.width_pt = width
        self.preview.update()
        self.widthPicked.emit(width)

    def _show_width(self, width: float) -> None:
        self.width_label.setText(f"{width:.1f} pt")

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self.closed.emit()


class _RecentDot(QWidget):
    clicked = Signal(str)

    def __init__(self, color: str):
        super().__init__()
        self.color = color
        self.setFixedSize(22, 22)
        self.setToolTip(color.upper())
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, ev) -> None:
        self.clicked.emit(self.color)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(style.c("line2"), 1))
        p.setBrush(QColor(self.color))
        p.drawEllipse(QRectF(self.rect()).adjusted(2, 2, -2, -2))
