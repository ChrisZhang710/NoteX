"""計算紙的一格：程式碼框＋輸出（文字、排版好的數學式、圖表、錯誤）。面板本身在 math_panel.py。

CellWidget 只管畫面與發 signal；執行、存檔、刪除都由 MathPanel 處理。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..core.cells import Cell, result_latex
from ..mathx.latex import LatexError, latex_to_svg, render_latex
from . import ink
from .code_edit import CodeEdit, code_font

MARGIN_X = 30                # 便條紙左側紅色邊線的位置；格子的內容從它右邊開始
MAX_OUTPUT_CHARS = 12_000    # 顯示時的上限（例如不小心印出一百萬行）；超過就截斷
MAX_OUTPUT_LINES = 300

_ERROR_TEXT = {
    "KeyboardInterrupt": "已中斷（變數都還在）",
    "KernelRestarted": "核心已重新啟動，這格沒有算完",
    "KernelDied": "計算核心意外結束（可能是記憶體不足），再執行一次會自動重開",
    "StdinNotImplementedError": "計算紙不支援 input()，請直接把數值寫進程式裡",
}

_CELL_STYLE = """
QPushButton { color: #5A4A1C; background: rgba(255,255,255,130); border: 1px solid rgba(120,100,40,90);
              border-radius: 9px; padding: 1px 9px; font-size: 9pt; }
QPushButton:hover { background: white; border-color: rgba(120,100,40,160); }
QPushButton:pressed { background: #F3E6B0; }
QPushButton:disabled { color: rgba(58,52,32,80); background: transparent; border-color: rgba(120,100,40,40); }
QPushButton#run { color: white; background: #4F8A4C; border-color: #356534; font-weight: bold; }
QPushButton#run:hover { background: #5FA05B; }
QPushButton#tag { color: #7A4B00; background: #FFE08A; border: 1px solid #D9B04A; border-radius: 3px;
                  padding: 1px 7px; font-weight: bold; }
QPushButton#tag:hover { background: #FFEBB0; }
QPlainTextEdit { background: rgba(255,255,255,165); color: #1E1E1E; border: 1px solid rgba(120,110,60,80);
                 border-radius: 5px; selection-background-color: #9CC2F0; selection-color: #101010; }
QPlainTextEdit:focus { background: rgba(255,255,255,235); border: 1px solid #5B8BD0; }
QLabel { color: rgba(74,60,20,170); font-size: 9pt; background: transparent; }
"""


def clip_text(text: str) -> str:
    """太長的文字輸出只顯示前面一段（資料庫裡留到 kernel.MAX_STREAM_CHARS 為止）。"""
    lines = text.splitlines()
    cut = "\n".join(lines[:MAX_OUTPUT_LINES])[:MAX_OUTPUT_CHARS]
    if len(lines) > MAX_OUTPUT_LINES or len(text) > MAX_OUTPUT_CHARS:
        cut += f"\n…（太長，只顯示前面一部分；共 {len(lines)} 行）"
    return cut


@dataclass
class _Block:
    kind: str            # text / stderr / error / math / image / rich
    value: object
    height: float = 0.0  # _relayout 算好，畫的時候直接用


class OutputView(QWidget):
    """一格的輸出，依序往下排。"""

    PAD = 8.0

    def __init__(self):
        super().__init__()
        self.blocks: list[_Block] = []
        self._rich_body: str | None = None  # 筆記格的原文；寬度改變時要重新斷行
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(0)

    def set_outputs(self, outputs: list[dict], status: str) -> None:
        blocks = []
        for o in outputs:
            kind = o.get("type")
            if kind == "stream":
                text = clip_text(o.get("text", "").rstrip("\n"))
                if text:
                    blocks.append(_Block("stderr" if o.get("name") == "stderr" else "text", text))
            elif kind in ("result", "display"):
                block = self._data_block(o)
                if block is not None:
                    blocks.append(block)
            elif kind == "error":
                ename, evalue = o.get("ename", ""), o.get("evalue", "")
                blocks.append(_Block("error", _ERROR_TEXT.get(ename) or clip_text(f"{ename}: {evalue}".strip(": "))))
        if status == "timeout":
            blocks.append(_Block("error", "逾時"))
        self._rich_body = None
        self.blocks = blocks
        self._relayout()

    def _data_block(self, o: dict) -> _Block | None:
        data = o.get("data", {})
        if "image/png" in data:
            img = QImage.fromData(base64.b64decode(data["image/png"]))
            if not img.isNull():
                return _Block("image", img)
        tex = result_latex([o])
        if tex:
            try:
                return _Block("math", render_latex(tex, size=17, inline=False, scale=self.devicePixelRatioF()))
            except LatexError:
                pass  # 排不出來就退回純文字
        plain = data.get("text/plain")
        return _Block("text", clip_text(plain)) if plain else None

    def set_rich(self, body: str) -> None:
        """筆記格：文字＋LaTeX。"""
        self._rich_body = body if body.strip() else None
        self.blocks = []
        self._relayout()

    def _content_width(self) -> float:
        return max(50.0, self.width() - 2 * self.PAD)

    def _block_height(self, b: _Block, width: float) -> float:
        if b.kind in ("text", "stderr", "error"):
            rect = QFontMetricsF(code_font()).boundingRect(QRectF(0, 0, width, 1e6),
                                                           int(Qt.TextFlag.TextWrapAnywhere), b.value)
            return rect.height() + 6
        if b.kind == "rich":
            return b.value.height + 6
        dpr = self.devicePixelRatioF()
        w, h = b.value.width() / dpr, b.value.height() / dpr
        return h * min(1.0, width / w) + 10

    def _relayout(self) -> None:
        width = self._content_width()
        if self._rich_body is not None:
            self.blocks = [_Block("rich", ink.layout_rich(self._rich_body, 15, width, "#202020",
                                                          self.devicePixelRatioF()))]
        for b in self.blocks:
            b.height = self._block_height(b, width)
        self.setFixedHeight(int(sum(b.height for b in self.blocks) + 8) if self.blocks else 0)
        self.update()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if ev.oldSize().width() != ev.size().width():
            self._relayout()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        width, dpr = self._content_width(), self.devicePixelRatioF()
        x, y = self.PAD, 4.0
        for b in self.blocks:
            if b.kind in ("text", "stderr", "error"):
                if b.kind == "error":
                    p.fillRect(QRectF(0, y, self.width(), b.height - 2), QColor(198, 40, 40, 22))
                    p.fillRect(QRectF(0, y, 3, b.height - 2), QColor("#C62828"))
                p.setFont(code_font())
                p.setPen(QColor("#2A3F5C") if b.kind == "text" else QColor("#A3261E"))
                p.drawText(QRectF(x, y + 1, width, b.height), int(Qt.TextFlag.TextWrapAnywhere), b.value)
            elif b.kind == "rich":
                b.value.paint(p, QPointF(x, y + 2))
            else:
                w, h = b.value.width() / dpr, b.value.height() / dpr
                s = min(1.0, width / w)
                target = QRectF(x, y + 4, w * s, h * s)
                if b.kind == "image":  # 圖表像一張貼上去的小照片
                    p.fillRect(target.translated(1.5, 2), QColor(0, 0, 0, 45))
                    p.fillRect(target, QColor("white"))
                p.drawImage(target, b.value)
            y += b.height


class CellWidget(QFrame):
    runRequested = Signal(object, bool)   # (CellWidget, 跳下一格)
    deleteRequested = Signal(object)
    pasteRequested = Signal(object)
    pageRequested = Signal(str)
    sourceChanged = Signal(object)

    def __init__(self, cell: Cell, page_label: str):
        super().__init__()
        self.cell = cell
        self.state_ = ""  # "" / queued / running
        python = cell.kind == "python"
        self.setStyleSheet(_CELL_STYLE)
        self.tag = self._button(page_label, "在這一頁算的；點一下跳回那頁", "tag")
        self.tag.clicked.connect(lambda: self.pageRequested.emit(self.cell.page_key))
        self.state = QLabel("")
        self.btn_run = self._button("▶ 執行", "執行（Ctrl+Enter；Shift+Enter 執行並到下一格）", "run")
        self.btn_run.clicked.connect(lambda: self.runRequested.emit(self, False))
        if not python:
            self.btn_run.hide()  # 不能寫 setVisible(True)：還沒有父元件時會變成獨立視窗閃一下並搶走焦點
        self.btn_paste = self._button("貼到書頁", "把結果（算式、文字、圖表）貼到目前頁")
        self.btn_paste.clicked.connect(lambda: self.pasteRequested.emit(self))
        self.btn_del = self._button("✕", "刪除這格（可以馬上復原）")
        self.btn_del.clicked.connect(lambda: self.deleteRequested.emit(self))
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self.tag)
        top.addWidget(self.state, 1)
        for b in (self.btn_paste, self.btn_del, self.btn_run):
            top.addWidget(b)
        self.editor = CodeEdit(cell.source, python)
        self.editor.setPlaceholderText("例如：laplace_transform(t*exp(-2*t), t, s)" if python
                                       else "筆記：可用 $…$ 與 $$…$$ 寫公式，下面會即時排版")
        self.editor.runRequested.connect(lambda nxt: self.runRequested.emit(self, nxt))
        self.output = OutputView()
        self._preview = QTimer(self, singleShot=True, interval=200)
        self._preview.timeout.connect(self.show_result)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(MARGIN_X + 8, 4, 10, 6)
        lay.setSpacing(4)
        lay.addLayout(top)
        lay.addWidget(self.editor)
        lay.addWidget(self.output)
        self.show_result()
        self.editor.textChanged.connect(self._text_changed)

    @staticmethod
    def _button(text: str, tip: str, name: str = "") -> QPushButton:
        b = QPushButton(text)
        b.setObjectName(name)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # 按了按鈕後焦點還在格子裡，可以接著打字
        return b

    def _text_changed(self) -> None:
        self.sourceChanged.emit(self)
        if self.cell.kind == "latex":
            self._preview.start()

    def show_result(self) -> None:
        c = self.cell
        if c.kind == "latex":
            self.output.set_rich(self.editor.toPlainText())
        else:
            self.output.set_outputs(c.outputs, c.status)
        self.btn_paste.setEnabled(self.paste_text() is not None or self.paste_image() is not None)
        self.state.setText(self._state_text())

    def _state_text(self) -> str:
        if self.state_:
            return {"queued": "排隊中…", "running": "執行中…"}[self.state_]
        if self.cell.kind == "latex":
            return "筆記"
        n = next((o.get("count") for o in self.cell.outputs if o.get("type") == "count"), None)
        return f"[{n}]" if n else ""

    def paste_text(self) -> str | None:
        """貼到書頁的內容：數學結果 → $…$；筆記格 → 原文；純文字結果 → 文字。"""
        c = self.cell
        if c.kind == "latex":
            return self.editor.toPlainText().strip() or None
        tex = result_latex(c.outputs)
        if tex:
            try:
                latex_to_svg(tex)
                return f"${tex}$"
            except LatexError:
                pass  # 排不出來的公式貼上去只會是紅字，改貼純文字
        for o in c.outputs:
            if o.get("type") == "result":
                plain = o.get("data", {}).get("text/plain", "").strip()
                if plain:
                    return clip_text(plain).replace("$", r"\$")
        return None

    def paste_image(self) -> str | None:
        """最後一張圖表（base64 PNG）；沒有就 None。"""
        for o in reversed(self.cell.outputs):
            png = o.get("data", {}).get("image/png") if o.get("type") in ("result", "display") else None
            if png:
                return png
        return None

    def set_state(self, state: str) -> None:
        self.state_ = state
        self.show_result()
        self.update()

    def paintEvent(self, ev) -> None:
        if self.state_:
            p = QPainter(self)
            color = QColor("#2D6AD6") if self.state_ == "running" else QColor(45, 106, 214, 90)
            p.fillRect(QRectF(MARGIN_X + 1, 6, 3, self.height() - 12), color)
