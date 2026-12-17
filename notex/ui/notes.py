"""便利貼卡片（展開狀態）與便利貼／文字方塊編輯器。

NoteCard：滑鼠停在標籤上時浮出的黃色卡片，內容以「文字＋LaTeX」排版。釘選的卡片會一直顯示。
NoteEditor：上方原始碼、下方即時預覽（UI_SPEC「便利貼」第 3 種狀態）。Ctrl+Enter 或「完成」存檔，Esc 放棄。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

from ..core.annotations import Note
from . import ink, skin

CARD_W = 280
CARD_PAD = 12
CARD_FONT_PX = 14


class NoteCard(QWidget):
    """展開的便利貼。父元件是閱讀器的檢視區；位置由閱讀器決定（標籤左邊）。"""

    pinToggled = Signal(str)
    editRequested = Signal(str)
    hoverChanged = Signal(bool)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.note: Note | None = None
        self._layout: ink.RichLayout | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("點一下釘選／取消釘選，雙擊編輯")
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
        if len(lines) >= 2:
            self._title, body = lines[0].strip(), "\n".join(lines[1:]).strip()
        else:
            self._title, body = "", (lines[0] if lines else "（空白便利貼）")
        self._layout = ink.layout_rich(body, CARD_FONT_PX, CARD_W - 2 * CARD_PAD, "#2A2410",
                                       self.devicePixelRatioF())
        title_h = 24 if self._title else 0
        h = CARD_PAD * 2 + title_h + self._layout.height + 6
        w = min(CARD_W, max(160.0, self._layout.width + 2 * CARD_PAD + 10)) + 8
        self.resize(int(w), int(min(h, 520)) + 8)
        self.update()

    def paintEvent(self, ev) -> None:
        if self.note is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -7, -7)
        path = QPainterPath()
        path.addRoundedRect(r, 3, 3)
        for i, a in enumerate((40, 25, 12)):
            p.fillPath(path.translated(2 + i, 3 + i), QColor(0, 0, 0, a))
        base = QColor(self.note.color)
        p.fillPath(path, base)
        # 上緣一條比較深的膠帶色（便利貼的黏膠區）
        p.save()
        p.setClipPath(path)
        p.fillRect(QRectF(r.left(), r.top(), r.width(), 6), base.darker(112))
        p.restore()
        p.setPen(QPen(base.darker(140), 0.8))
        p.drawPath(path)
        y = r.top() + CARD_PAD
        if self._title:
            f = skin.ui_font(10.5, bold=True)
            p.setFont(f)
            p.setPen(QColor(60, 48, 10))
            p.drawText(QRectF(r.left() + CARD_PAD, y, r.width() - 2 * CARD_PAD - 14, 20),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)
            y += 24
        if self.note.pinned:
            p.setBrush(QColor("#C62828"))
            p.setPen(QPen(QColor(90, 0, 0), 0.8))
            p.drawEllipse(QPointF(r.right() - 12, r.top() + 13), 5, 5)
        if self._layout is not None:
            p.setClipRect(r.adjusted(0, 0, 0, -4))
            self._layout.paint(p, QPointF(r.left() + CARD_PAD, y))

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
        self.color = QColor("#FFE680")
        self.setMinimumHeight(120)

    def set_content(self, body: str, color: str, px: float, width: float) -> None:
        self.color = QColor(color)
        self.layout_ = ink.layout_rich(body, px, width, "#202020", self.devicePixelRatioF())
        self.setMinimumHeight(int(max(120, self.layout_.height + 24)))
        self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self.color)
        p.setPen(QPen(self.color.darker(130), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.layout_ is not None:
            self.layout_.paint(p, QPointF(12, 12))


class NoteEditor(QDialog):
    """編輯便利貼或文字方塊。exec() 後看 result_action：'save' / 'delete' / None（取消）。"""

    def __init__(self, note: Note, parent: QWidget | None = None, is_new: bool = False):
        super().__init__(parent)
        self.note = note
        self.result_action: str | None = None
        sticky = note.kind == "sticky"
        self.setWindowTitle(("新增" if is_new else "編輯") + ("便利貼" if sticky else "文字方塊"))
        self.resize(560, 520)
        hint = QLabel("可用 $…$ 寫行內公式、$$…$$ 寫獨立公式。" + ("第一行是收合時顯示的標題。" if sticky else "")
                      + "　Ctrl+Enter 完成，Esc 取消。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #555;")
        self.edit = QPlainTextEdit(note.body)
        mono = QFont("Consolas")
        mono.setPointSizeF(11)
        self.edit.setFont(mono)
        self.edit.setPlaceholderText("例如：\n拉氏轉換表\n$\\mathcal{L}\\{t^n\\} = \\frac{n!}{s^{n+1}}$")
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
        labels = ["疑問", "重點", "考試", "其他"] if sticky else ["黑", "藍", "紅", "綠"]
        if not sticky and not note.color.startswith("#"):
            self._color = ink.PEN_COLORS[0]
        if not sticky and self._color not in ink.PEN_COLORS:
            self._color = ink.PEN_COLORS[0]
        options.addWidget(QLabel("顏色："))
        for c, name in zip(colors, labels, strict=True):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setChecked(c.lower() == self._color.lower())
            text_color = "#202020" if sticky else "white"
            b.setStyleSheet(f"QPushButton {{ background: {c}; color: {text_color}; border: 1px solid #888;"
                            f" padding: 4px 10px; border-radius: 4px; }}"
                            f" QPushButton:checked {{ border: 2px solid #2D6AD6; }}")
            b.clicked.connect(lambda _=False, c=c: self._pick_color(c))
            self._swatches.append(b)
            options.addWidget(b)
        self.size_box = None
        if not sticky:
            options.addSpacing(16)
            options.addWidget(QLabel("字級："))
            self.size_box = QSpinBox()
            self.size_box.setRange(6, 48)
            self.size_box.setValue(int(round(note.font_pt)))
            self.size_box.setSuffix(" pt")
            self.size_box.valueChanged.connect(lambda _v: self._debounce.start())
            options.addWidget(self.size_box)
        options.addStretch(1)

        buttons = QHBoxLayout()
        if not is_new:
            delete = QPushButton("刪除")
            delete.clicked.connect(self._delete)
            buttons.addWidget(delete)
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        done = QPushButton("完成")
        done.setDefault(True)
        done.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(done)

        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addWidget(self.edit, 2)
        lay.addLayout(options)
        lay.addWidget(QLabel("預覽："))
        lay.addWidget(self.preview, 3)
        lay.addLayout(buttons)
        self._refresh()
        self.edit.setFocus()
        self.edit.moveCursor(self.edit.textCursor().MoveOperation.End)

    def _pick_color(self, c: str) -> None:
        self._color = c
        for b, col in zip(self._swatches, ink.NOTE_COLORS if self.note.kind == "sticky" else ink.PEN_COLORS,
                          strict=True):
            b.setChecked(col == c)
        self._refresh()

    def _refresh(self) -> None:
        sticky = self.note.kind == "sticky"
        px = CARD_FONT_PX if sticky else (self.size_box.value() if self.size_box else 11) * 96 / 72
        self.preview.set_content(self.edit.toPlainText(), self._color if sticky else "#FFFFFF", px,
                                 CARD_W - 2 * CARD_PAD if sticky else 500)
        if not sticky and self.preview.layout_ is not None:
            self.preview.layout_.color = QColor(self._color)

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._save()
            return
        super().keyPressEvent(ev)

    def values(self) -> dict:
        out = {"body": self.edit.toPlainText().rstrip(), "color": self._color}
        if self.size_box is not None:
            out["font_pt"] = float(self.size_box.value())
        return out

    def _save(self) -> None:
        self.result_action = "save"
        self.accept()

    def _delete(self) -> None:
        self.result_action = "delete"
        self.accept()
