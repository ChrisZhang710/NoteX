"""翻譯小窗：選字工具放開滑鼠後浮在選取範圍旁邊。

顯示原文、譯文；單一個英文字另外顯示音標與詞性、其他譯法。按鈕：複製譯文、存成便利貼、
劍橋字典（英文單字，用瀏覽器開）、換目標語言（目前繁中／English，translate.TARGETS 加語言就會多選項）。
翻譯在背景執行緒做（要等網路），結果經訊號回主執行緒；_job 用來丟掉舊的結果。
框選圖片時先 run_image：背景辨識圖片裡的字（notex/ocr.py），認出來再照一般文字翻譯；多一顆「複製原文」。
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QPoint, QRect, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QComboBox, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QToolButton,
                               QVBoxLayout, QWidget)

from .. import ocr, translate
from ..i18n import tr
from . import style

WIDTH = 360

_SHEET = ("TranslatePopup { background: @surface; border: 1px solid @line2; border-radius: 12px; }"
          "QLabel { color: @text; background: transparent; border: none; }"
          "QLabel#source { color: @text2; }"
          "QLabel#dict { color: @text2; }"
          "QLabel#error { color: @danger; }"
          "QToolButton { color: @accent; background: transparent; border: none; border-radius: 6px; padding: 3px 7px; }"
          "QToolButton:hover { background: @hover; }"
          "QToolButton#close { color: @text2; }")


class TranslatePopup(QFrame):
    _done = Signal(int, object, str)   # job, Result | None, 錯誤訊息
    _read = Signal(int, str, str)      # job, 認出來的字, 錯誤訊息
    stickyRequested = Signal(str)
    recognized = Signal(str)           # 框選圖片認出來的字（閱讀器存起來給 Ctrl+C）

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("TranslatePopup")
        style.sheet(self, _SHEET)
        self.setFixedWidth(WIDTH)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 4)
        shadow.setColor(style.c("shadow"))
        self.setGraphicsEffect(shadow)
        self._job = 0
        self.source_text = ""
        self.result: translate.Result | None = None
        self.error = ""
        self.image: bytes | None = None    # 框選圖片的 PNG；None＝選的是文字
        self._target: str | None = None

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        title = QLabel(tr("翻譯"))
        title.setFont(style.font(10, "bold"))
        self.target_box = QComboBox()
        for code, name in translate.TARGETS.items():
            self.target_box.addItem(tr("翻成{lang}", lang=name), code)
        self.target_box.activated.connect(lambda _i: self._retarget())
        close = QToolButton()
        close.setObjectName("close")
        close.setText("✕")
        close.setToolTip(tr("關閉（Esc）"))
        close.clicked.connect(self.dismiss)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.target_box)
        head.addWidget(close)

        self.source = QLabel()
        self.source.setObjectName("source")
        self.source.setWordWrap(True)
        self.output = QLabel()
        self.output.setWordWrap(True)
        self.output.setFont(style.font(11.5))
        self.output.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.dict = QLabel()
        self.dict.setObjectName("dict")
        self.dict.setWordWrap(True)
        self.dict.setTextFormat(Qt.TextFormat.PlainText)
        self.err = QLabel()
        self.err.setObjectName("error")
        self.err.setWordWrap(True)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(0)
        self.btn_copy = self._button(tr("複製譯文"), self.copy)
        self.btn_sticky = self._button(tr("存成便利貼"), self.to_sticky)
        self.btn_cambridge = self._button(tr("劍橋字典"), self.open_cambridge)
        self.btn_cambridge.setToolTip(tr("用瀏覽器在劍橋英漢字典查這個字"))
        self.btn_source = self._button(tr("複製原文"), self.copy_source)
        self.btn_source.setToolTip(tr("複製從圖片認出來的字"))
        self.btn_retry = self._button(tr("再試一次"), self.retry)
        for b in (self.btn_copy, self.btn_source, self.btn_sticky, self.btn_cambridge, self.btn_retry):
            buttons.addWidget(b)
        buttons.addStretch(1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(6)
        lay.addLayout(head)
        lay.addWidget(self.source)
        lay.addWidget(self.output)
        lay.addWidget(self.dict)
        lay.addWidget(self.err)
        lay.addLayout(buttons)
        self._done.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self._read.connect(self._image_read, Qt.ConnectionType.QueuedConnection)
        self.hide()

    def _button(self, text: str, fn) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False: fn())
        return b

    # ---- 翻譯 -----------------------------------------------------------
    def run_image(self, png: bytes, target: str | None = None) -> None:
        """框選圖片：先在背景辨識圖片裡的字，認出來再翻譯。"""
        self._job += 1
        job = self._job
        self.image, self.source_text, self.result, self.error = png, "", None, ""
        self._target = target
        self.source.setText(tr("正在認圖片裡的字…"))
        self.output.setText("")
        self.dict.hide()
        self.err.hide()
        self._set_buttons(busy=True)
        self.adjustSize()

        def work() -> None:
            try:
                text, msg = ocr.recognize_png(png), ""
            except ocr.OcrError as exc:
                text, msg = "", str(exc)
            try:
                self._read.emit(job, text, msg)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _image_read(self, job: int, text: str, msg: str) -> None:
        if job != self._job:
            return
        if not text:
            self.error = msg
            self.source.setText(tr("框選的圖片"))
            self.err.setText(msg)
            self.err.show()
            self._set_buttons(busy=False)
            self.adjustSize()
            self._keep_inside()
            return
        self.recognized.emit(text)
        self._translate(text, self._target)

    def run(self, text: str, target: str | None = None) -> None:
        """開始翻譯 text（背景執行緒）。target 沒給就看原文：有中文翻英文，否則翻繁中。"""
        self.image = None
        self._translate(text, target)

    def _translate(self, text: str, target: str | None) -> None:
        self._job += 1
        job = self._job
        self.source_text = text
        target = target or translate.default_target(text)
        self.target_box.setCurrentIndex(max(0, self.target_box.findData(target)))
        shown = translate.clean(text)
        self.source.setText(shown if len(shown) <= 160 else shown[:157] + "…")
        self.result, self.error = None, ""
        self.output.setText(tr("翻譯中…"))
        self.dict.hide()
        self.err.hide()
        self._set_buttons(busy=True)
        self.adjustSize()

        def work() -> None:
            try:
                result, msg = translate.translate(text, target), ""
            except translate.TranslateError as exc:
                result, msg = None, str(exc)
            try:
                self._done.emit(job, result, msg)
            except RuntimeError:
                pass  # 視窗已經關掉
        threading.Thread(target=work, daemon=True).start()

    def _finished(self, job: int, result, msg: str) -> None:
        if job != self._job:
            return
        self.result, self.error = result, msg
        if result is None:
            self.output.setText("")
            self.err.setText(msg)
            self.err.show()
        else:
            self.output.setText(result.text)
            lines = []
            if result.phonetic:
                lines.append(f"/{result.phonetic}/")
            for pos, terms in result.senses:
                lines.append(f"{pos}  {'、'.join(terms) if result.target.startswith('zh') else ', '.join(terms)}")
            self.dict.setText("\n".join(lines))
            self.dict.setVisible(bool(lines))
        self._set_buttons(busy=False)
        self.adjustSize()
        self._keep_inside()

    def _set_buttons(self, busy: bool) -> None:
        ok = not busy and self.result is not None
        self.btn_copy.setVisible(ok)
        self.btn_sticky.setVisible(ok)
        self.btn_source.setVisible(not busy and self.image is not None and bool(self.source_text))
        self.btn_retry.setVisible(not busy and self.result is None)
        word = translate.clean(self.source_text)
        self.btn_cambridge.setVisible(bool(word) and translate.is_single_word(word))

    def _retarget(self) -> None:
        """換目標語言：重翻（圖片還沒認出字的話重認）。"""
        target = self.target_box.currentData()
        if self.source_text:
            self._translate(self.source_text, target)
        elif self.image is not None:
            self.run_image(self.image, target)

    def retry(self) -> None:
        target = self.target_box.currentData()
        if self.source_text:
            self._translate(self.source_text, target)
        elif self.image is not None:
            self.run_image(self.image, target)

    # ---- 按鈕 -----------------------------------------------------------
    def copy(self) -> None:
        if self.result is not None:
            QGuiApplication.clipboard().setText(self.result.text)

    def copy_source(self) -> None:
        if self.source_text:
            QGuiApplication.clipboard().setText(translate.clean(self.source_text))

    def to_sticky(self) -> None:
        if self.result is not None:
            self.stickyRequested.emit(f"{translate.clean(self.source_text)}\n{self.result.text}")

    def open_cambridge(self) -> None:
        QDesktopServices.openUrl(QUrl(translate.cambridge_url(translate.clean(self.source_text))))

    def dismiss(self) -> None:
        self._job += 1
        self.hide()

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape:
            self.dismiss()
            return
        super().keyPressEvent(ev)

    # ---- 位置 -----------------------------------------------------------
    def show_near(self, area: QRect) -> None:
        """area：選取範圍在 parent 座標的外框。優先放在下面，放不下就放上面。"""
        self.adjustSize()
        host = self.parentWidget().rect()
        x = min(max(8, area.left()), host.right() - self.width() - 8)
        y = area.bottom() + 10
        if y + self.height() > host.bottom() - 8:
            y = max(8, area.top() - self.height() - 10)
        self.move(QPoint(x, y))
        self.show()
        self.raise_()

    def _keep_inside(self) -> None:
        if not self.isVisible():
            return
        host = self.parentWidget().rect()
        y = min(self.y(), host.bottom() - self.height() - 8)
        self.move(self.x(), max(8, y))
