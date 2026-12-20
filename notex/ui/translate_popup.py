"""翻譯小窗：選字工具放開滑鼠後浮在選取範圍旁邊。

顯示原文、譯文；單一個英文字另外顯示音標與詞性、其他譯法。按鈕：複製譯文、存成便利貼、
劍橋字典（英文單字，用瀏覽器開）。右上的選單是使用者排好的語言組合（設定 → 翻譯，translate.pairs），
自動挑一個（translate.pick_pair）；手動選了就用那個組合的來源語言翻。最後一項「編輯語言組合…」打開設定。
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
    editPairsRequested = Signal()      # 選單最後一項「編輯語言組合…」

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
        self._rotate = False                # 框是直的：辨識時另外轉 90 度試
        self._explicit: int | None = None   # 使用者在選單手動選的組合
        self._index = 0                     # 目前用的組合
        self.pairs: list[tuple[str, str]] = []

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        title = QLabel(tr("翻譯"))
        title.setFont(style.font(10, "bold"))
        self.pair_box = QComboBox()
        self.pair_box.setMinimumContentsLength(10)
        self.pair_box.activated.connect(self._pair_chosen)
        self._fill_pairs()
        close = QToolButton()
        close.setObjectName("close")
        close.setText("✕")
        close.setToolTip(tr("關閉（Esc）"))
        close.clicked.connect(self.dismiss)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.pair_box)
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
    def _fill_pairs(self) -> None:
        """從設定重新讀語言組合（設定視窗改了，下次翻譯就用新的）。"""
        items = translate.pairs()
        if items == self.pairs and self.pair_box.count():
            return
        self.pairs = items
        self.pair_box.clear()
        for i, pair in enumerate(items):
            self.pair_box.addItem(translate.pair_label(pair), i)
        self.pair_box.insertSeparator(self.pair_box.count())
        self.pair_box.addItem(tr("編輯語言組合…"), "edit")

    def _pair_chosen(self, row: int) -> None:
        data = self.pair_box.itemData(row)
        if data == "edit":
            self.pair_box.setCurrentIndex(max(0, self.pair_box.findData(self._index)))
            self.editPairsRequested.emit()
            return
        self._explicit = int(data)
        self.retry()

    def current_pair(self) -> tuple[str, str]:
        data = self.pair_box.currentData()
        return self.pairs[data] if isinstance(data, int) and data < len(self.pairs) else self.pairs[0]

    def run_image(self, png: bytes, rotate: bool = False) -> None:
        """框選圖片：先在背景辨識圖片裡的字，認出來再翻譯。rotate：框是直的，另外轉 90 度試。"""
        self._job += 1
        job = self._job
        self.image, self.source_text, self.result, self.error = png, "", None, ""
        self._rotate, self._explicit = rotate, None
        self._fill_pairs()
        codes = translate.pair_languages(self.pairs)
        self.source.setText(tr("正在認圖片裡的字…"))
        self.output.setText("")
        self.dict.hide()
        self.err.hide()
        self._set_buttons(busy=True)
        self.adjustSize()

        def work() -> None:
            try:
                text, msg = ocr.recognize_png(png, codes=codes, rotate=rotate), ""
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
        self._translate(text)

    def run(self, text: str) -> None:
        """開始翻譯 text（背景執行緒）。用哪個語言組合看原文是哪種文字（translate.pick_pair）。"""
        self.image, self._explicit = None, None
        self._translate(text)

    def _translate(self, text: str) -> None:
        """翻譯 text：手動選過組合就用那個（連來源語言一起告訴 Google），不然自動挑、讓 Google 偵測來源。"""
        self._fill_pairs()
        if self._explicit is not None and self._explicit < len(self.pairs):
            index, (src, target) = self._explicit, self.pairs[self._explicit]
            source = src
        else:
            self._explicit = None
            index = translate.pick_pair(translate.clean(text), self.pairs)
            source, target = "auto", self.pairs[index][1]
        self._index = index
        self.pair_box.setCurrentIndex(max(0, self.pair_box.findData(index)))
        self._job += 1
        job = self._job
        self.source_text = text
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
                result, msg = translate.translate(text, target, source=source), ""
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

    def retry(self) -> None:
        """再翻一次（換了組合或剛才失敗）；圖片還沒認出字的話重認。"""
        if self.source_text:
            self._translate(self.source_text)
        elif self.image is not None:
            explicit = self._explicit
            self.run_image(self.image, self._rotate)
            self._explicit = explicit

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
