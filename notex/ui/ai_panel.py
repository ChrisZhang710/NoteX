"""內建 AI 問答面板（v1）：閱讀器右側，和計算紙並排（Ctrl+J 開關）。

- 提供者在「AI 設定」選（Claude／Gemini／Llama），見 ai/providers.py；對話在背景執行緒串流（ui/tasks.py）。
- 可以附圖：最新一張截圖（Ctrl+Shift+A 截圖並問）、或「附上這頁」把目前整頁送出。
- 回答裡的數學用 ink.layout_rich 排版（$…$、$$…$$）；模型常用的 \\( \\)、\\[ \\] 會先轉成 $。
- 回答下面有「複製」「貼到書頁」「存成便利貼」。
- 對話只放在記憶體，換書或按「清除」就沒了（不寫進書庫，避免把書的內容存到別處）。

已知限制：不支援 Markdown 表格與程式碼上色（原樣顯示）；一次只能進行一個問題。
"""

from __future__ import annotations

import re

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..ai import providers
from ..ai.providers import PROVIDERS, AiConfig
from ..i18n import is_english, tr
from . import ink, skin, style
from .math_panel import _Header, fit_to_header
from .tasks import BackgroundTask, run_in_background

MAX_IMAGE_SIDE = 1600  # 送出的圖最長邊（太大浪費 token，也可能超過服務的上限）

SYSTEM_PROMPT = (
    "你是工程系學生的教科書助教。一律用繁體中文（台灣用語）回答。"
    "數學式一律寫成 LaTeX：行內用 $...$，獨立一行用 $$...$$；不要用 \\( \\) 或 \\[ \\]，也不要用 Markdown 表格。"
    "回答要精簡、步驟清楚；解題時先列出要用的公式，再一步一步代入。"
)


def to_rich(text: str) -> str:
    """模型的回答 → 便利貼格式：統一公式分隔符號、拿掉 Markdown 粗體與標題符號。"""
    s = re.sub(r"\\\[(.+?)\\\]", lambda m: "$$" + m.group(1).strip() + "$$", text, flags=re.S)
    s = re.sub(r"\\\((.+?)\\\)", lambda m: "$" + m.group(1).strip() + "$", s, flags=re.S)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"^#{1,6}\s*", "", s, flags=re.M)
    return s


def image_png(img: QImage) -> bytes:
    if max(img.width(), img.height()) > MAX_IMAGE_SIDE:
        img = img.scaled(MAX_IMAGE_SIDE, MAX_IMAGE_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


class Bubble(QWidget):
    """一則訊息：問題靠右（藍色玻璃泡泡），回答靠左（灰白泡泡）——早期 iOS 簡訊的樣子。"""

    PAD = 10
    THUMB = 64

    def __init__(self, role: str, text: str = "", images: list[QImage] | None = None):
        super().__init__()
        style.on_change(self._recolor)
        self.role = role
        self.text = text
        self.images = images or []
        self.error = False
        self.waiting = role == "assistant" and not text
        self._layout: ink.RichLayout | None = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_text(self, text: str, error: bool = False) -> None:
        self.text, self.error, self.waiting = text, error, False
        self._relayout()

    def _max_width(self) -> float:
        return max(120.0, self.width() * 0.86 - 2 * self.PAD)

    def _relayout(self) -> None:
        color = style.css("danger") if self.error else ("#FFFFFF" if self.role == "user" else style.css("text"))
        body = self.text if self.role == "user" or self.error else to_rich(self.text)
        shown = body or (tr("思考中…") if self.waiting else "")
        self._layout = ink.layout_rich(shown, 14.5, self._max_width(), color, self.devicePixelRatioF())
        thumbs = self.THUMB + 6 if self.images else 0
        self.setFixedHeight(int(self._layout.height + thumbs + 2 * self.PAD + 10))
        self.update()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if ev.oldSize().width() != ev.size().width():
            self._relayout()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        if self._layout is None:
            self._relayout()

    def _recolor(self) -> None:
        """切換淺色／深色：文字顏色是排版時決定的，要重排。"""
        if self._layout is not None:
            self._relayout()

    def bubble_rect(self) -> QRectF:
        lay = self._layout
        w = max(lay.width if lay else 60, (self.THUMB + 6) * len(self.images[:4]) - 6) + 2 * self.PAD
        h = self.height() - 10
        x = self.width() - w - 8 if self.role == "user" else 8
        return QRectF(x, 4, w, h)

    def paintEvent(self, ev) -> None:
        if self._layout is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.bubble_rect()
        path = QPainterPath()
        path.addRoundedRect(r, 16, 16)
        if self.role == "user":
            p.fillPath(path, style.c("accent"))
        else:
            p.fillPath(path, style.c("surface"))
            p.setPen(QPen(style.c("line"), 1))
            p.drawPath(path)
        x, y = r.left() + self.PAD, r.top() + self.PAD
        for img in self.images[:4]:
            s = img.scaled(self.THUMB, self.THUMB, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
            p.drawImage(QPointF(x, y), s)
            x += self.THUMB + 6
        if self.images:
            y += self.THUMB + 6
        self._layout.paint(p, QPointF(r.left() + self.PAD, y))


class AnswerActions(QWidget):
    def __init__(self, bubble: Bubble, panel: "AiPanel"):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 8, 6)
        lay.setSpacing(6)
        for text, fn in ((tr("複製"), lambda: QGuiApplication.clipboard().setText(to_rich(bubble.text))),
                         (tr("貼到書頁"), lambda: panel.pasteRequested.emit(to_rich(bubble.text))),
                         (tr("存成便利貼"), lambda: panel.stickyRequested.emit(to_rich(bubble.text)))):
            b = QPushButton(text)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            style.sheet(b, "QPushButton { color: @accent; background: transparent; border: none;"
                           " border-radius: 6px; padding: 2px 7px; }"
                           "QPushButton:hover { background: @hover; }")
            b.clicked.connect(lambda _=False, f=fn: f())
            lay.addWidget(b)
        lay.addStretch(1)


class InputBox(QPlainTextEdit):
    send = Signal()
    escaped = Signal()

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.send.emit()
            return
        if ev.key() == Qt.Key.Key_Escape:
            self.escaped.emit()
            return
        super().keyPressEvent(ev)


class AiPanel(QWidget):
    pasteRequested = Signal(str)    # 回答貼成目前頁的文字方塊
    stickyRequested = Signal(str)   # 回答存成目前頁的便利貼
    snipRequested = Signal()        # 「截圖並問」：閱讀器開始框選，完成後呼叫 attach_image
    settingsRequested = Signal()
    closeRequested = Signal()
    escaped = Signal()

    def __init__(self, library, context=None, page_image=None, last_snip=None, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.context = context or (lambda: "")          # 「《書名》第 N 頁」
        self.page_image = page_image or (lambda: None)  # 目前頁的 QImage
        self.last_snip = last_snip or (lambda: None)
        self.history: list[dict] = []                   # 已完成的對話（providers 格式）
        self.attached: list[QImage] = []
        self.task: BackgroundTask | None = None
        self._answer: Bubble | None = None
        self._chunks: list[str] = []
        self._pending_user: dict = {}
        self._repaint_timer = QTimer(self, singleShot=True, interval=60)  # 串流時合併重排版
        self._repaint_timer.timeout.connect(lambda: self._answer and self._answer.set_text("".join(self._chunks)))
        self.setMinimumWidth(300)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = self._build_header()
        lay.addWidget(head)
        self.list = QWidget()
        self.list.setObjectName("chat")
        style.sheet(self.list, "#chat { background: @bg; }")
        self.items = QVBoxLayout(self.list)
        self.items.setContentsMargins(0, 8, 0, 8)
        self.items.setSpacing(2)
        self.empty = QLabel()
        self.empty.setWordWrap(True)
        self.empty.setFont(skin.ui_font(10.5))
        style.sheet(self.empty, "color: @text2; padding: 14px 18px;")
        self.items.addWidget(self.empty)
        self.items.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.list)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.verticalScrollBar().rangeChanged.connect(
            lambda _a, b: self._follow and self.scroll.verticalScrollBar().setValue(b))
        self._follow = True
        lay.addWidget(self.scroll, 1)
        box = self._build_input()
        lay.addWidget(box)
        fit_to_header(self, head, box)  # 標頭與下面「截圖並問／附上…」那排都不能被擠扁
        self._update_empty()

    # ---- 畫面 ---------------------------------------------------------------
    def _build_header(self) -> QWidget:
        head = _Header()
        style.sheet(head, _Header.STYLE)
        title = QLabel(tr("問 AI"))
        title.setFont(skin.ui_font(12, bold=True))
        style.sheet(title, "color: @text;")
        self.provider_label = QLabel()
        self.provider_label.setFont(skin.ui_font(9))
        self.provider_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(title)
        row.addWidget(self.provider_label, 1)
        for text, tip, fn in ((tr("設定"), tr("選擇 Claude／Gemini／Llama、貼金鑰"), self.settingsRequested.emit),
                              (tr("清除"), tr("清除這段對話"), self.clear),
                              ("✕", tr("收起（Ctrl+J）"), self.closeRequested.emit)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(b)
        lay = QVBoxLayout(head)
        lay.setContentsMargins(12, 7, 8, 11)
        lay.addLayout(row)
        self.refresh_provider()
        return head

    def _build_input(self) -> QWidget:
        box = QWidget()
        box.setObjectName("inputbar")
        style.sheet(box, "#inputbar { background: @surface2; border-top: 1px solid @line; }"
                         "QPushButton { color: @text; background: @surface; border: 1px solid @line2;"
                         " border-radius: 7px; padding: 4px 9px; }"
                         "QPushButton:hover { background: @hover; }"
                         "QPushButton:checked { background: @accent_soft; color: @accent; border-color: @accent; }"
                         "QPushButton:disabled { color: @text3; }")
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 6, 8, 8)
        v.setSpacing(5)
        tools = QHBoxLayout()
        tools.setSpacing(5)
        self.btn_snip = QPushButton(tr("截圖並問").replace("&", "&&"))  # 英文「Snip & ask」：& 不能被當成快捷鍵記號
        self.btn_snip.setToolTip(tr("框選頁面上的一塊，附在問題裡（Ctrl+Shift+A）"))
        self.btn_snip.clicked.connect(self.snipRequested.emit)
        self.btn_last = QPushButton(tr("附上一張截圖"))
        self.btn_last.setToolTip(tr("附上最近一次截圖（Ctrl+Shift+S 的那張）"))
        self.btn_last.clicked.connect(self.attach_last_snip)
        self.btn_page = QPushButton(tr("附上這頁"))
        self.btn_page.setCheckable(True)
        self.btn_page.setToolTip(tr("把目前整頁的畫面一起送出（問「這頁在講什麼」時用）"))
        for b in (self.btn_snip, self.btn_last, self.btn_page):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            tools.addWidget(b)
        tools.addStretch(1)
        v.addLayout(tools)
        self.chips = QLabel()
        style.sheet(self.chips, "color: @accent;")
        self.chips.hide()
        v.addWidget(self.chips)
        row = QHBoxLayout()
        self.input = InputBox()
        self.input.setPlaceholderText(tr("輸入問題，Enter 送出（Shift+Enter 換行）"))
        self.input.setFixedHeight(64)
        style.sheet(self.input, "QPlainTextEdit { background: @field; border: 1px solid @line2; border-radius: 10px;"
                                " padding: 5px; color: @text; } QPlainTextEdit:focus { border-color: @accent; }")
        self.input.send.connect(self.send)
        self.input.escaped.connect(self.escaped.emit)
        self.btn_send = QPushButton(tr("送出"))
        self.btn_send.setFixedWidth(64)
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        style.sheet(self.btn_send, "QPushButton { color: @on_accent; background: @accent; border: none; border-radius: 8px;"
                                   " padding: 6px 8px; font-weight: 600; } QPushButton:hover { background: @accent_hover; }")
        self.btn_send.clicked.connect(self._send_or_stop)
        row.addWidget(self.input, 1)
        row.addWidget(self.btn_send, 0, Qt.AlignmentFlag.AlignBottom)
        v.addLayout(row)
        return box

    def sizeHint(self) -> QSize:
        return QSize(400, 600)

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape:
            self.escaped.emit()
        ev.accept()  # 和計算紙一樣：不讓按鍵傳回閱讀器（避免單鍵快捷鍵）

    def refresh_provider(self) -> None:
        cfg = AiConfig.load(self.library)
        self.provider_label.setText(f"{re.split(r'（| [(]', PROVIDERS[cfg.provider].name)[0]}・{cfg.model()}")
        self._update_empty()

    def _update_empty(self) -> None:
        if not hasattr(self, "empty"):
            return
        cfg = AiConfig.load(self.library)
        lines = [tr("問任何關於這本書的問題，例如「這頁的拉氏轉換定理怎麼證明？」。"),
                 tr("按「截圖並問」框選一題，AI 會看著圖回答。"),
                 tr("回答下面可以「貼到書頁」或「存成便利貼」。")]
        if PROVIDERS[cfg.provider].needs_key and not providers.has_credentials(cfg.provider):
            lines.insert(0, tr("還沒設定 {name} 的金鑰：請按右上角「設定」。", name=PROVIDERS[cfg.provider].name))
        self.empty.setText("\n\n".join(lines))
        self.empty.setVisible(not self.history and self._answer is None)

    # ---- 附件 ---------------------------------------------------------------
    def attach_image(self, img: QImage) -> None:
        if img is None or img.isNull():
            return
        self.attached.append(img)
        self._update_chips()
        self.input.setFocus()

    def attach_last_snip(self) -> None:
        img = self.last_snip()
        if img is None:
            self.chips.setText(tr("還沒有截圖：先按 Ctrl+Shift+S 截一張，或按「截圖並問」"))
            self.chips.show()
            return
        self.attach_image(img)

    def _update_chips(self) -> None:
        if self.attached:
            self.chips.setText(tr("📎 已附 {n} 張圖（送出後清除）", n=len(self.attached)))
            self.chips.show()
        else:
            self.chips.hide()

    # ---- 對話 ---------------------------------------------------------------
    def _add_widget(self, w: QWidget) -> None:
        self.items.insertWidget(self.items.count() - 1, w)

    def _send_or_stop(self) -> None:
        if self.task is not None:
            self.stop()
        else:
            self.send()

    def send(self) -> None:
        text = self.input.toPlainText().strip()
        images = list(self.attached)
        if self.btn_page.isChecked():
            page = self.page_image()
            if page is not None:
                images.append(page)
        if (not text and not images) or self.task is not None:
            return
        if not text:
            text = tr("請解釋圖中的內容；如果是題目，請一步一步解題。")
        self.input.clear()
        self.attached.clear()
        self.btn_page.setChecked(False)
        self._update_chips()
        self._add_widget(Bubble("user", text, images))
        self._answer = Bubble("assistant")
        self._add_widget(self._answer)
        self._follow = True
        self.empty.hide()
        user_msg = {"role": "user", "text": text, "images": [image_png(i) for i in images]}
        messages = self.history + [user_msg]
        cfg = AiConfig.load(self.library)
        where = self.context()
        system = SYSTEM_PROMPT + (f"使用者正在讀{where}。" if where else "")
        if is_english():  # 英文介面：回答也用英文
            system = system.replace("一律用繁體中文（台灣用語）回答。", "Always answer in English.")
        self._pending_user = user_msg
        self._chunks = []

        def job(emit, cancelled):
            for piece in providers.stream_chat(cfg, messages, system, cancelled=cancelled):
                emit(piece)
            return True

        self.task = run_in_background(job)
        self.task.progress.connect(self._on_piece)
        self.task.finished.connect(self._on_done)
        self.task.failed.connect(self._on_failed)
        self.btn_send.setText(tr("停止"))

    def _on_piece(self, piece: str) -> None:
        self._chunks.append(piece)
        if not self._repaint_timer.isActive():  # 串流很快時合併重排版，避免每個字都重算公式
            self._repaint_timer.start()

    def _finish(self) -> None:
        self.task = None
        self.btn_send.setText(tr("送出"))
        self._repaint_timer.stop()

    def _on_done(self, _result) -> None:
        text = "".join(self._chunks)
        bubble = self._answer
        self._finish()
        if bubble is None:
            return
        bubble.set_text(text or tr("（沒有回覆）"))
        self.history += [self._pending_user, {"role": "assistant", "text": text}]
        self._add_widget(AnswerActions(bubble, self))
        self._answer = None

    def _on_failed(self, message: str) -> None:
        bubble = self._answer
        self._finish()
        self._answer = None
        if bubble is not None:
            partial = "".join(self._chunks)
            bubble.set_text((partial + "\n\n" if partial else "") + message, error=True)

    def stop(self) -> None:
        if self.task is None:
            return
        self.task.cancel()
        text = "".join(self._chunks)
        bubble = self._answer
        self._finish()
        self._answer = None
        if bubble is not None:
            bubble.set_text(text + ("\n\n" if text else "") + tr("（已停止）"), error=not text)
            if text:
                self.history += [self._pending_user, {"role": "assistant", "text": text}]
                self._add_widget(AnswerActions(bubble, self))

    def clear(self) -> None:
        self.stop()
        self.history.clear()
        self.attached.clear()
        self._update_chips()
        while self.items.count() > 2:  # 留下 empty 與最後的 stretch
            w = self.items.takeAt(1).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._update_empty()

    def set_book(self, _book_id: str | None) -> None:
        """換書：清掉對話（上一本書的內容不帶到下一本）。"""
        self.clear()

    def shutdown(self) -> None:
        self.stop()
