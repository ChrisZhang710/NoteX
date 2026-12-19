"""便利貼卡片（展開狀態）與便利貼／文字方塊編輯器。

NoteCard：滑鼠停在標籤上時浮出的黃色卡片，內容以「文字＋LaTeX」排版，手寫畫在文字下面。釘選的卡片會一直顯示。
NoteEditor：左邊打字與手寫板、右邊即時預覽（UI_SPEC「便利貼」第 3 種狀態）。Ctrl+Enter 或「完成」存檔，Esc 放棄。

便利貼手寫（Note.ink）：JSON {"s": [{"c": 顏色, "w": 粗細, "p": [[x, y], …]}]}，座標是卡片內容區的像素
（寬 INK_W，和卡片一樣寬），所以卡片上原樣畫出來；手寫板放大 PAD_SCALE 倍給滑鼠寫。
手寫板也套用鉛筆盒的形狀校正開關（直線、圓、橢圓、方形）。
"""

from __future__ import annotations

import json

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from ..core.annotations import Note, Stroke
from ..core.shape_fit import KINDS as KIND_NAMES
from ..core.shape_fit import correct as correct_shape
from ..i18n import is_english, tr
from . import ink, skin, style

CARD_W = 280
CARD_PAD = 12
CARD_FONT_PX = 14
INK_W = CARD_W - 2 * CARD_PAD   # 手寫座標的寬（卡片像素）
INK_PEN = 1.8                   # 手寫筆寬（卡片像素）
INK_MIN_H = 60                  # 手寫板最矮（卡片像素）
PAD_SCALE = 1.5                 # 編輯器手寫板的放大倍率
SNAP_MIN = 24                   # 手寫板形狀校正：至少這麼大（卡片像素）才校正


def ink_strokes(note: Note) -> list[dict]:
    if not note.ink:
        return []
    try:
        return [s for s in json.loads(note.ink).get("s", []) if s.get("p")]
    except (ValueError, AttributeError):
        return []


def ink_json(strokes: list[dict]) -> str:
    if not strokes:
        return ""
    return json.dumps({"s": [{"c": s["c"], "w": round(s["w"], 2), "p": [[round(x, 1), round(y, 1)] for x, y in s["p"]]}
                             for s in strokes]}, separators=(",", ":"))


def ink_height(strokes: list[dict]) -> float:
    """手寫占的高度（卡片像素）：最下面一筆再加一點邊。"""
    if not strokes:
        return 0.0
    return max(y for s in strokes for _, y in s["p"]) + 6


def paint_ink(p: QPainter, strokes: list[dict], origin: QPointF, scale: float = 1.0) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for s in strokes:
        pen = QPen(QColor(s["c"]), max(0.8, s["w"] * scale))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPath(ink.stroke_path(s["p"], origin, scale))
    p.restore()


class NoteCard(QWidget):
    """展開的便利貼。父元件是閱讀器的檢視區；位置由閱讀器決定（標籤左邊）。"""

    pinToggled = Signal(str)
    editRequested = Signal(str)
    hoverChanged = Signal(bool)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.note: Note | None = None
        self._layout: ink.RichLayout | None = None
        self._ink: list[dict] = []
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("點一下釘選／取消釘選，雙擊編輯"))
        self._title = ""
        self._after_double = False
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._single_click)
        self.hide()

    def set_note(self, note: Note) -> None:
        """有兩行以上時第一行當標題（粗體）、其餘當內容；只有一行時整行當內容。"""
        self.note = note
        lines = note.body.strip().splitlines()
        self._ink = ink_strokes(note)
        if len(lines) >= 2:
            self._title, body = lines[0].strip(), "\n".join(lines[1:]).strip()
        else:
            self._title, body = "", (lines[0] if lines else ("" if self._ink else tr("（空白便利貼）")))
        self._layout = ink.layout_rich(body, CARD_FONT_PX, CARD_W - 2 * CARD_PAD, "#2A2410",
                                       self.devicePixelRatioF(), typing=True) if body else None
        title_h = 24 if self._title else 0
        text_h = self._layout.height + 6 if self._layout else 0
        ink_h = ink_height(self._ink)
        h = CARD_PAD * 2 + title_h + text_h + ink_h
        text_w = self._layout.width if self._layout else 0
        ink_w = max((x for st in self._ink for x, _ in st["p"]), default=0) + 6
        w = min(CARD_W, max(160.0, max(text_w, ink_w) + 2 * CARD_PAD + 10)) + 8
        self.resize(int(w), int(min(h, 520)) + 8)
        self.update()

    def paintEvent(self, ev) -> None:
        if self.note is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -7, -7)
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(6, 0, -1):          # 柔和的浮起陰影
            p.setBrush(QColor(0, 0, 0, 7))
            p.drawRoundedRect(r.adjusted(-i * 0.4, i * 0.3 + 1, i * 0.4, i * 0.7 + 1), 10 + i, 10 + i)
        base = QColor(self.note.color)
        p.fillPath(path, base)
        p.setPen(QPen(base.darker(118), 0.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        y = r.top() + CARD_PAD
        if self._title:
            p.setFont(style.font(10.5, "bold"))
            p.setPen(QColor(40, 34, 12))
            p.drawText(QRectF(r.left() + CARD_PAD, y, r.width() - 2 * CARD_PAD - 14, 20),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)
            y += 24
        if self.note.pinned:
            p.setBrush(QColor("#0A6CF5"))
            p.setPen(QPen(QColor(255, 255, 255, 220), 1.5))
            p.drawEllipse(QPointF(r.right() - 12, r.top() + 13), 4.5, 4.5)
        p.setClipRect(r.adjusted(0, 0, 0, -4))
        if self._layout is not None:
            self._layout.paint(p, QPointF(r.left() + CARD_PAD, y))
            y += self._layout.height + 6
        if self._ink:
            paint_ink(p, self._ink, QPointF(r.left() + CARD_PAD, y))

    def enterEvent(self, ev) -> None:
        self.hoverChanged.emit(True)

    def leaveEvent(self, ev) -> None:
        self.hoverChanged.emit(False)

    # 單擊＝釘選切換，雙擊＝編輯。單擊延後到雙擊間隔過了才執行，雙擊時就不會先切換釘選。
    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton or self.note is None:
            return
        if self._after_double:
            self._after_double = False
            return
        self._click_timer.start(QApplication.doubleClickInterval())

    def mouseDoubleClickEvent(self, ev) -> None:
        self._click_timer.stop()
        self._after_double = True
        if self.note is not None:
            self.editRequested.emit(self.note.id)

    def _single_click(self) -> None:
        if self.note is not None:
            self.pinToggled.emit(self.note.id)


class _Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.layout_: ink.RichLayout | None = None
        self.ink: list[dict] = []
        self.color = QColor("#FFE680")
        self.setMinimumHeight(120)

    def set_content(self, body: str, color: str, px: float, width: float, strokes: list[dict] = ()) -> None:
        self.color = QColor(color)
        self.layout_ = (ink.layout_rich(body, px, width, "#202020", self.devicePixelRatioF(), typing=True)
                        if body.strip() else None)
        self.ink = list(strokes)
        text_h = self.layout_.height + 6 if self.layout_ else 0
        self.setMinimumHeight(int(max(120, text_h + ink_height(self.ink) + 24)))
        self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self.color)
        p.setPen(QPen(self.color.darker(130), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        y = 12.0
        if self.layout_ is not None:
            self.layout_.paint(p, QPointF(12, y))
            y += self.layout_.height + 6
        if self.ink:
            paint_ink(p, self.ink, QPointF(12, y))


class InkPad(QWidget):
    """便利貼的手寫板：便利貼底色加橫線，左鍵寫、右鍵拖過去擦掉整筆、Ctrl+Z 復原。

    筆跡存成卡片像素（÷ PAD_SCALE）；snap 是鉛筆盒開著的形狀校正。
    """

    changed = Signal()

    def __init__(self, strokes: list[dict], color: str, snap=()):
        super().__init__()
        self.strokes = [dict(s) for s in strokes]
        self.pen_color = ink.PEN_COLORS[0]
        self.paper = QColor(color)
        self.snap = set(snap)
        self._current: list[tuple[float, float]] | None = None
        self._undo: list[list[dict]] = []
        self._erasing = False
        self._erased = False
        self.setFixedWidth(int(INK_W * PAD_SCALE) + 2)
        self.setMinimumHeight(int(max(INK_MIN_H * 2, ink_height(self.strokes) + 40) * PAD_SCALE))
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _to_card(self, pos: QPointF) -> tuple[float, float]:
        return (min(max(pos.x() / PAD_SCALE, 0.0), INK_W), max(pos.y() / PAD_SCALE, 0.0))

    def _snapshot(self) -> None:
        self._undo.append([dict(s) for s in self.strokes])
        del self._undo[:-100]

    def _bump(self) -> None:
        need = int((ink_height(self.strokes) + 40) * PAD_SCALE)
        if need > self.minimumHeight():  # 寫到底下自動加長
            self.setMinimumHeight(need)
        self.update()
        self.changed.emit()

    def undo(self) -> None:
        if self._undo:
            self.strokes = self._undo.pop()
            self._bump()

    def clear(self) -> None:
        if self.strokes:
            self._snapshot()
            self.strokes = []
            self._bump()

    def grow(self) -> None:
        self.setMinimumHeight(self.minimumHeight() + int(INK_MIN_H * PAD_SCALE))

    def _erase_at(self, pos: QPointF) -> None:
        x, y = self._to_card(pos)
        keep = [s for s in self.strokes if not Stroke.new("", "pen", s["c"], s["w"], s["p"]).hit(x, y, 5)]
        if len(keep) != len(self.strokes):
            self.strokes = keep
            self._erased = True
            self.update()

    def mousePressEvent(self, ev) -> None:
        self.setFocus()
        if ev.button() == Qt.MouseButton.LeftButton:
            self._current = [self._to_card(ev.position())]
        elif ev.button() == Qt.MouseButton.RightButton:
            self._snapshot()
            self._erasing, self._erased = True, False
            self._erase_at(ev.position())

    def mouseMoveEvent(self, ev) -> None:
        if self._current is not None:
            x, y = self._to_card(ev.position())
            lx, ly = self._current[-1]
            if abs(x - lx) + abs(y - ly) >= 0.6:
                self._current.append((x, y))
                self.update()
        elif self._erasing:
            self._erase_at(ev.position())

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self._current is not None:
            pts, self._current = self._current, None
            fixed = correct_shape(pts, self.snap, SNAP_MIN) if len(pts) > 2 else None
            self._snapshot()
            self.strokes.append({"c": self.pen_color, "w": INK_PEN, "p": fixed[1] if fixed else pts})
            self._bump()
        elif ev.button() == Qt.MouseButton.RightButton and self._erasing:
            self._erasing = False
            if self._erased:
                self._bump()
            elif self._undo:
                self._undo.pop()

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Z and ev.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.undo()
            return
        super().keyPressEvent(ev)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self.paper)
        p.setPen(QPen(self.paper.darker(118), 1))
        step = 22 * PAD_SCALE
        y = step
        while y < self.height():
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))
            y += step
        p.setPen(QPen(self.paper.darker(150), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if not self.strokes and self._current is None:
            p.setPen(QColor(0, 0, 0, 90))
            p.setFont(skin.ui_font(10))
            p.drawText(QRectF(self.rect()).adjusted(10, 8, -10, -8), Qt.AlignmentFlag.AlignCenter,
                       tr("在這裡手寫（左鍵寫、右鍵拖過去擦掉一筆、Ctrl+Z 復原）"))
        live = [{"c": self.pen_color, "w": INK_PEN, "p": self._current}] if self._current else []
        paint_ink(p, self.strokes + live, QPointF(0, 0), PAD_SCALE)


def color_swatch(color: str, name: str) -> QPushButton:
    """圓形色塊按鈕（顏色多了以後，寫字的按鈕排不下）；選中時外面一圈強調色。名字放在提示裡。"""
    b = QPushButton()
    b.setCheckable(True)
    b.setFixedSize(24, 24)
    b.setToolTip(name)
    b.setAccessibleName(name)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    style.sheet(b, f"QPushButton {{ background: {color}; border: 1px solid @line2; border-radius: 12px;"
                   f" padding: 0; min-width: 0; min-height: 0; }}"
                   f" QPushButton:hover {{ border: 2px solid @text3; }}"
                   f" QPushButton:checked {{ border: 3px solid @accent; }}")
    return b


class NoteEditor(QDialog):
    """編輯便利貼或文字方塊。exec() 後看 result_action：'save' / 'delete' / None（取消）。"""

    def __init__(self, note: Note, parent: QWidget | None = None, is_new: bool = False, snap=()):
        super().__init__(parent)
        self.note = note
        self.result_action: str | None = None
        sticky = note.kind == "sticky"
        self.setWindowTitle({(True, True): tr("新增便利貼"), (True, False): tr("新增文字方塊"),
                             (False, True): tr("編輯便利貼"), (False, False): tr("編輯文字方塊")}[(is_new, sticky)])
        self.resize(940 if sticky else 560, 640 if sticky else 520)
        hint = QLabel(tr("可用 $…$ 寫行內公式、$$…$$ 寫獨立公式。")
                      + (tr("第一行是收合時顯示的標題；也可以只用手寫。") if sticky else "")
                      + tr("　Ctrl+Enter 完成，Esc 取消。"))
        hint.setWordWrap(True)
        style.sheet(hint, "color: @text2;")
        self.edit = QPlainTextEdit(note.body)
        mono = QFont("Consolas")
        mono.setPointSizeF(11)
        self.edit.setFont(mono)
        self.edit.setPlaceholderText(tr("例如：\n拉氏轉換表\n$\\mathcal{L}\\{t^n\\} = \\frac{n!}{s^{n+1}}$"))
        self.edit.textChanged.connect(lambda: self._debounce.start())
        self.preview = _Preview()
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(self._refresh)

        # 顏色（便利貼）或字級（文字方塊）
        options = QHBoxLayout()
        self._color = note.color
        self._swatches: list[QPushButton] = []
        colors = ink.NOTE_COLORS if sticky else ink.PEN_COLORS
        labels = [tr("疑問"), tr("重點"), tr("考試"), tr("其他")] if sticky else ink.PEN_COLOR_NAMES
        if not sticky and not note.color.startswith("#"):
            self._color = ink.PEN_COLORS[0]
        if not sticky and self._color not in ink.PEN_COLORS:
            self._color = ink.PEN_COLORS[0]
        options.addWidget(QLabel(tr("顏色：")))
        for c, name in zip(colors, labels, strict=True):
            if sticky:  # 便利貼的顏色有意義（疑問、重點…），留著文字
                b = QPushButton(name)
                b.setCheckable(True)
                b.setStyleSheet(f"QPushButton {{ background: {c}; color: #202020; border: 1px solid #888;"
                                f" padding: 4px 10px; border-radius: 4px; }}"
                                f" QPushButton:checked {{ border: 2px solid #2D6AD6; }}")
            else:
                b = color_swatch(c, name)
            b.setChecked(c.lower() == self._color.lower())
            b.clicked.connect(lambda _=False, c=c: self._pick_color(c))
            self._swatches.append(b)
            options.addWidget(b)
        self.size_box = None
        if not sticky:
            options.addSpacing(16)
            options.addWidget(QLabel(tr("字級：")))
            self.size_box = QSpinBox()
            self.size_box.setRange(6, 48)
            self.size_box.setValue(int(round(note.font_pt)))
            self.size_box.setSuffix(" pt")
            self.size_box.valueChanged.connect(lambda _v: self._debounce.start())
            options.addWidget(self.size_box)
        options.addStretch(1)

        buttons = QHBoxLayout()
        if not is_new:
            delete = QPushButton(tr("刪除"))
            delete.clicked.connect(self._delete)
            buttons.addWidget(delete)
        buttons.addStretch(1)
        cancel = QPushButton(tr("取消"))
        cancel.clicked.connect(self.reject)
        done = QPushButton(tr("完成"))
        done.setDefault(True)
        done.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(done)

        self.pad = None
        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        if sticky:
            # 左：打字＋手寫板；右：預覽（和展開的卡片一樣）
            self.pad = InkPad(ink_strokes(note), self._color, snap)
            self.pad.changed.connect(self._refresh)
            ink_bar = QHBoxLayout()
            ink_bar.addWidget(QLabel(tr("手寫：")))
            self._ink_swatches: list[QPushButton] = []
            for c, name in zip(ink.PEN_COLORS, ink.PEN_COLOR_NAMES, strict=True):
                b = color_swatch(c, name)
                b.setChecked(c == self.pad.pen_color)
                b.clicked.connect(lambda _=False, c=c: self._pick_ink(c))
                self._ink_swatches.append(b)
                ink_bar.addWidget(b)
            ink_bar.addStretch(1)
            for text, tip, fn in (("↶", tr("復原一筆（Ctrl+Z）"), self.pad.undo), (tr("清除"), tr("清掉全部手寫"), self.pad.clear),
                                  (tr("加長"), tr("手寫板加長一段"), self.pad.grow)):
                b = QPushButton(text)
                b.setToolTip(tip)
                b.clicked.connect(fn)
                ink_bar.addWidget(b)
            if snap:
                tip = QLabel(tr("形狀校正：") + (", " if is_english() else "、").join(
                    KIND_NAMES[k] for k in KIND_NAMES if k in snap))
                style.sheet(tip, "color: @success;")
                tip.setToolTip(tr("跟著鉛筆盒鋼筆下面的開關"))
                ink_bar.addWidget(tip)
            pad_scroll = QScrollArea()
            pad_scroll.setWidget(self.pad)
            pad_scroll.setWidgetResizable(True)
            pad_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            pad_scroll.setFixedWidth(self.pad.width() + 22)
            left = QVBoxLayout()
            left.addWidget(self.edit, 2)
            left.addLayout(ink_bar)
            left.addWidget(pad_scroll, 3)
            left.addLayout(options)
            right = QVBoxLayout()
            right.addWidget(QLabel(tr("預覽：")))
            preview_scroll = QScrollArea()
            preview_scroll.setWidget(self.preview)
            preview_scroll.setWidgetResizable(True)
            right.addWidget(preview_scroll, 1)
            cols = QHBoxLayout()
            cols.addLayout(left, 3)
            cols.addLayout(right, 2)
            lay.addLayout(cols, 1)
        else:
            lay.addWidget(self.edit, 2)
            lay.addLayout(options)
            lay.addWidget(QLabel(tr("預覽：")))
            lay.addWidget(self.preview, 3)
        lay.addLayout(buttons)
        self._refresh()
        self.edit.setFocus()
        self.edit.moveCursor(self.edit.textCursor().MoveOperation.End)

    def _pick_ink(self, c: str) -> None:
        self.pad.pen_color = c
        for b, col in zip(self._ink_swatches, ink.PEN_COLORS, strict=True):
            b.setChecked(col == c)

    def _pick_color(self, c: str) -> None:
        self._color = c
        if self.pad is not None:
            self.pad.paper = QColor(c)
            self.pad.update()
        for b, col in zip(self._swatches, ink.NOTE_COLORS if self.note.kind == "sticky" else ink.PEN_COLORS,
                          strict=True):
            b.setChecked(col == c)
        self._refresh()

    def _refresh(self) -> None:
        sticky = self.note.kind == "sticky"
        px = CARD_FONT_PX if sticky else (self.size_box.value() if self.size_box else 11) * 96 / 72
        self.preview.set_content(self.edit.toPlainText(), self._color if sticky else "#FFFFFF", px,
                                 CARD_W - 2 * CARD_PAD if sticky else 500, self.pad.strokes if self.pad else ())
        if not sticky and self.preview.layout_ is not None:
            self.preview.layout_.color = QColor(self._color)

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._save()
            return
        super().keyPressEvent(ev)

    def values(self) -> dict:
        out = {"body": self.edit.toPlainText().rstrip(), "color": self._color}
        if self.pad is not None:
            out["ink"] = ink_json(self.pad.strokes)
        if self.size_box is not None:
            out["font_pt"] = float(self.size_box.value())
        return out

    def _save(self) -> None:
        self.result_action = "save"
        self.accept()

    def _delete(self) -> None:
        self.result_action = "delete"
        self.accept()
