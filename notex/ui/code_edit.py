"""計算紙用的程式碼框：自動長高、Python 上色、自動縮排。

CodeEdit 不出現自己的捲軸（整張計算紙一起捲），所以滾輪事件一律讓給外層。
鍵盤：Shift+Enter 執行並跳下一格、Ctrl+Enter 執行、Tab／Shift+Tab 縮排（可選多行）、Esc 離開。
"""

from __future__ import annotations

import builtins
import keyword
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextOption
from PySide6.QtWidgets import QFrame, QPlainTextEdit, QSizePolicy

CODE_FONT_PT = 10.5
INDENT = "    "

_WORDS_SYMPY = ("laplace_transform inverse_laplace_transform fourier_transform integrate diff limit series solve "
                "dsolve simplify expand factor apart together Matrix Function Symbol symbols Eq Rational oo pi "
                "sin cos tan exp log sqrt Heaviside DiracDelta Sum Product").split()


def code_font(pt: float = CODE_FONT_PT) -> QFont:
    f = QFont(["Cascadia Mono", "Consolas", "Microsoft JhengHei UI", "DejaVu Sans Mono", "Noto Sans Mono CJK TC"])
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPointSizeF(pt)
    return f


class PythonHighlighter(QSyntaxHighlighter):
    """單行規則的簡單上色（三引號字串跨行時中間幾行不上色，計算紙裡很少用到）。"""

    _TOKEN = re.compile(
        r"(?P<comment>#.*)"
        r"|(?P<string>(?:\b[rbfuRBFU]{1,2})?(?:'(?:\\.|[^'\\])*'?|\"(?:\\.|[^\"\\])*\"?))"
        r"|(?P<number>\b\d+(?:\.\d*)?(?:[eE][+-]?\d+)?j?\b)"
        r"|(?P<word>[^\W\d]\w*)")
    _COLORS = {"comment": "#7A8A6A", "string": "#A5461D", "number": "#8A3FA0", "keyword": "#1D4FA3",
               "builtin": "#20706A"}

    def __init__(self, document):
        super().__init__(document)
        self._formats = {}
        for name, color in self._COLORS.items():
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            if name == "keyword":
                fmt.setFontWeight(QFont.Weight.Bold)
            if name == "comment":
                fmt.setFontItalic(True)
            self._formats[name] = fmt
        self._builtins = {n for n in dir(builtins) if not n.startswith("_")} | set(_WORDS_SYMPY)

    def highlightBlock(self, text: str) -> None:
        for m in self._TOKEN.finditer(text):
            kind = m.lastgroup
            if kind == "word":
                word = m.group()
                kind = "keyword" if keyword.iskeyword(word) else "builtin" if word in self._builtins else None
            if kind:
                # Qt 以 UTF-16 計長度；字串裡有表情符號等罕用字時要換算
                start = len(text[: m.start()].encode("utf-16-le", "surrogatepass")) // 2
                length = len(m.group().encode("utf-16-le", "surrogatepass")) // 2
                self.setFormat(start, length, self._formats[kind])


class CodeEdit(QPlainTextEdit):
    runRequested = Signal(bool)   # True = 執行後跳下一格
    escaped = Signal()

    def __init__(self, text: str = "", python: bool = True):
        super().__init__(text)
        self.setFont(code_font())
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().setDocumentMargin(5)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAnywhere if python
                             else QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setTabStopDistance(QFontMetricsF(self.font()).horizontalAdvance(" ") * len(INDENT))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.highlighter = PythonHighlighter(self.document()) if python else None
        self.document().documentLayout().documentSizeChanged.connect(lambda _s: self._fit_height())
        self._fit_height()

    def _fit_height(self) -> None:
        # QPlainTextEdit 的 document().size().height() 單位是「行」（含自動換行），不是像素
        lines = max(1.0, self.document().size().height())
        h = int(lines * self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin() + 4)
        if h != self.height():
            self.setFixedHeight(h)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._fit_height()

    def wheelEvent(self, ev) -> None:
        ev.ignore()

    def keyPressEvent(self, ev) -> None:
        key, mods = ev.key(), ev.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if mods & Qt.KeyboardModifier.ShiftModifier:
                self.runRequested.emit(True)
            elif mods & Qt.KeyboardModifier.ControlModifier:
                self.runRequested.emit(False)
            else:
                self._newline()
        elif key == Qt.Key.Key_Tab and not mods:
            if self.textCursor().hasSelection():
                self._indent_selection()
            else:
                self.insertPlainText(INDENT)
        elif key == Qt.Key.Key_Backtab:
            self._dedent_selection()
        elif key == Qt.Key.Key_Escape:
            self.escaped.emit()
        else:
            super().keyPressEvent(ev)

    def _newline(self) -> None:
        """換行並沿用縮排；游標前面是 : 就再縮一層。"""
        cur = self.textCursor()
        before = cur.block().text()[: cur.positionInBlock()] if not cur.hasSelection() else ""
        indent = before[: len(before) - len(before.lstrip(" "))]
        if before.rstrip().endswith(":"):
            indent += INDENT
        self.insertPlainText("\n" + indent)

    def _selected_blocks(self) -> list:
        cur = self.textCursor()
        doc = self.document()
        block, last = doc.findBlock(cur.selectionStart()), doc.findBlock(cur.selectionEnd())
        out = [block]
        while block != last and block.isValid():
            block = block.next()
            out.append(block)
        return out

    def _indent_selection(self) -> None:
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        for b in self._selected_blocks():
            edit.setPosition(b.position())
            edit.insertText(INDENT)
        edit.endEditBlock()

    def _dedent_selection(self) -> None:
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        for b in self._selected_blocks():
            n = min(len(INDENT), len(b.text()) - len(b.text().lstrip(" ")))
            edit.setPosition(b.position())
            edit.setPosition(b.position() + n, QTextCursor.MoveMode.KeepAnchor)
            edit.removeSelectedText()
        edit.endEditBlock()
