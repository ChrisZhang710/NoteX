"""手寫計算板：閱讀器右側一塊方格紙，用滑鼠或觸控筆寫算式，按「＝」或「解」就辨識並算出來。

給「快速大量計算」用：寫完一題按「解」，板子馬上清空可以寫下一題，結果一題一張卡片排在上面的紀錄裡。
（書頁上用套索圈手寫再辨識的功能仍然保留，見 reader.recognize_handwriting。）

流程：
1. 不會自動辨識（還在寫的時候跑出結果會害使用者分心、寫歪）：按「辨識」才在背景用離線模型辨識
   （mathx/formula_ocr），上面顯示排版好的式子與前 3 個候選，LaTeX 也可以直接改。直接按「＝」「解」「T/F」
   也行：辨識好了就直接算，否則辨識完自動接著算。
   書寫區上方的結果列是固定高度，辨識結果出現時方格紙不會跟著移動。
2. 計算借用計算紙的核心（cell id 以 "hw:" 開頭，計算紙會略過），算很久不會卡住介面；可以連續送很多題，
   核心依序算。計算紙按「中斷」或「重啟」時排隊中的題目會被取消，這裡用計時器偵測並標成「已取消」。
3. 卡片：「也可能是」的其他候選點一下就改用那個重算；「改」把筆跡與 LaTeX 放回板子；
   「貼到書頁」貼整條算式連答案（結果的 full），「只貼答案」貼 paste；「複製」複製整條。
   紀錄依書存在書庫設定 hw_history:<book_id>（最多 HISTORY_LIMIT 題；筆跡只留在記憶體）。

操作：左鍵寫、右鍵拖過去擦掉整筆；Enter＝自動（有等號右邊就解，結尾是「=」就求值，∀∃∈ 等命題判斷真假）；
「T/F」判斷命題真假（mathx/logic.py）；
Ctrl+Z 復原筆畫（清空後也能復原）；Delete 清空；Esc 回到書頁。
鍵盤：和計算紙一樣，面板吃掉自己收到的按鍵，不往上傳給閱讀器（否則方向鍵會翻頁）；
板子另外攔下 Ctrl+Z 與沒有 Ctrl／Alt 的按鍵（ShortcutOverride），不讓閱讀器的快捷鍵（復原劃記、P 換鋼筆、
N 新增便利貼…）搶走；Ctrl+K 等其他組合鍵照常給閱讀器。
"""

from __future__ import annotations

import re
import time
import uuid

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtWidgets import (QBoxLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QSplitter, QVBoxLayout, QWidget)

from ..core.annotations import Stroke
from ..i18n import tr
from ..core.library import Library
from ..mathx import formula_ocr, hw_compute, ocr_memory
from . import ink, skin
from . import style as themed  # _button 的參數也叫 style
from .ai_panel import image_png
from .formula_dialog import RichView
from .math_panel import FOREIGN_PREFIX, PaperArea, _Header, fit_to_header
from .tasks import run_in_background

PAD_PEN = "#1A2A4A"
PAD_PEN_PX = 2.6          # 板子上顯示的筆寬
PX_PER_PT = 3.0           # 板子像素 → point（字高約 60 px 的手寫 ≈ 書頁上 20 pt，和實測過的書頁辨識條件相同）
OCR_PEN_PT = 1.4          # 給辨識的圖用書頁鋼筆的筆寬（筆畫粗細與字高的比例和書頁一致）
ERASE_PX = 8
PREVIEW_H = 48            # 書寫區上方：排版預覽的固定高度（太高的式子會被裁掉，LaTeX 欄仍看得到全文）
CHIPS_H = 26              # 候選列的固定高度（沒有候選時也留著，方格紙才不會跳）
CANCEL_CHECK_MS = 700
HISTORY_LIMIT = 200

_BTN = """
    QPushButton { color: @text; font-weight: 600; padding: 6px 12px; border-radius: 8px;
                  border: 1px solid @line2; background: @surface; }
    QPushButton:hover { background: @hover; }
    QPushButton:pressed { background: @pressed; }
    QPushButton:disabled { color: @text3; }
"""
_BTN_GO = """
    QPushButton { color: @on_accent; font-weight: 600; font-size: 10.5pt; padding: 6px 16px; border-radius: 8px;
                  border: none; background: @accent; }
    QPushButton:hover { background: @accent_hover; }
    QPushButton:pressed { background: @accent; padding-top: 7px; }
    QPushButton[compact="true"] { padding: 6px 6px; }
"""
_CHIP = """
    QPushButton { color: #1D3A66; background: #EEF3FB; border: 1px solid #D2DEF2;
                  border-radius: 9px; padding: 1px 8px; font-family: Consolas; text-align: left; }
    QPushButton:hover { background: #FFFFFF; border-color: #0A6CF5; }
"""
_LINK = """
    QPushButton { color: #0A6CF5; background: transparent; border: none; border-radius: 5px; padding: 1px 6px; }
    QPushButton:hover { background: rgba(10,108,245,24); }
    QPushButton:disabled { color: #B0B4BA; }
"""


def _idle_hint() -> str:
    return tr("寫完按「辨識」先看結果，或直接按「＝」「解」")


def _mode_name(mode: str) -> str:
    return {"auto": tr("自動"), "eval": tr("求值"), "solve": tr("解方程"), "truth": tr("真假")}.get(mode, mode)


def full_text(res: dict) -> str:
    """整條算式連答案（舊紀錄沒有 full 就退回只有答案）。"""
    return res.get("full") or res.get("paste", "")


class _ButtonBar(QWidget):
    """板子下面的按鈕：放得下就一列（↶ 清除 … 辨識 ＝求值 解 T/F），放不下（窄面板、英文字比較長）就分兩列。"""

    def __init__(self, left: list[QPushButton], right: list[QPushButton]):
        super().__init__()
        self.left_box = QWidget()
        lh = QHBoxLayout(self.left_box)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(6)
        for b in left[:-1]:
            lh.addWidget(b)
        lh.addStretch(1)
        lh.addWidget(left[-1])
        self.right_box = QWidget()
        rh = QHBoxLayout(self.right_box)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.setSpacing(6)
        for b in right:
            rh.addWidget(b)
        self.right = right
        self.lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.lay.setContentsMargins(8, 6, 8, 8)
        self.lay.setSpacing(6)
        self.lay.addWidget(self.left_box, 1)
        self.lay.addWidget(self.right_box)
        self.two_rows = False

    def _arrange(self) -> None:
        m = self.lay.contentsMargins()
        need = self.left_box.sizeHint().width() + self.right_box.sizeHint().width() + 6 + m.left() + m.right()
        if self.two_rows:  # 兩列時內距縮小了：換回一列要用原本的內距算
            need += len(self.right) * 2 * 10
        two = self.width() < need
        if two == self.two_rows:
            return
        self.two_rows = two
        self.lay.setDirection(QBoxLayout.Direction.TopToBottom if two else QBoxLayout.Direction.LeftToRight)
        grow = QSizePolicy.Policy.Expanding if two else QSizePolicy.Policy.Minimum
        for b in self.right:  # 兩列時下面那列的按鈕平分寬度、左右內距縮小（很窄時英文字才放得下）
            b.setSizePolicy(grow, QSizePolicy.Policy.Fixed)
            b.setProperty("compact", two)
            b.style().unpolish(b)
            b.style().polish(b)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._arrange()


def _button(text: str, tip: str, style: str, fn) -> QPushButton:
    b = QPushButton(text.replace("&", "&&"))  # 候選 LaTeX 裡的 & 不能被 Qt 當成快捷鍵記號
    b.setToolTip(tip)
    themed.sheet(b, style)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.clicked.connect(lambda _=False: fn())
    return b


def _distinct(cands: list[str]) -> list[str]:
    """去掉只差粗體或多一層大括號的候選（「5+」「{5+}」「{\\bf 5+}」只留第一個）。"""
    seen, out = set(), []
    for c in cands:
        key = re.sub(r"\\(bf|mathbf|boldsymbol|rm)\b|[{}\s]", "", c)
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _drop(w: QWidget | None) -> None:
    """從版面拿掉的元件：先脫離父元件再刪（只 deleteLater 的話，刪掉之前還會畫在原來的位置）。"""
    if w is not None:
        w.setParent(None)
        w.deleteLater()


class WritingPad(QWidget):
    """方格紙畫布。筆跡以板子像素存（list of (x, y)），辨識時才換成 point 畫成白底黑字的圖。"""

    changed = Signal()
    submitted = Signal(str)   # Enter：mode="auto"
    escaped = Signal()

    def __init__(self):
        super().__init__()
        self.strokes: list[list[tuple[float, float]]] = []
        self.version = 0                         # 每次筆跡改變 +1，用來判斷辨識結果是否過期
        self._current: list[tuple[float, float]] | None = None
        self._undo: list[list[list[tuple[float, float]]]] = []
        self._erasing = False
        self._erased_any = False
        self._erase_last = (0.0, 0.0)
        self.setMinimumHeight(140)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(360, 230)

    # ---- 筆跡 -----------------------------------------------------------------
    def is_empty(self) -> bool:
        return not self.strokes

    def _snapshot(self) -> None:
        self._undo.append([list(s) for s in self.strokes])
        del self._undo[:-100]

    def _bump(self) -> None:
        self.version += 1
        self.update()
        self.changed.emit()

    def clear(self) -> None:
        if self.strokes:
            self._snapshot()
            self.strokes = []
            self._bump()

    def set_strokes(self, strokes: list[list[tuple[float, float]]]) -> None:
        self._snapshot()
        self.strokes = [list(s) for s in strokes]
        self._bump()

    def undo(self) -> None:
        if self._undo:
            self.strokes = self._undo.pop()
            self._bump()

    def _erase_to(self, x: float, y: float) -> None:
        """從上一個擦除點到 (x, y) 沿路都擦（滑鼠移動快時取樣點之間會跳過筆跡）。"""
        lx, ly = self._erase_last
        n = max(1, int(max(abs(x - lx), abs(y - ly)) / (ERASE_PX / 2)))
        for i in range(1, n + 1):
            self._erase_at(lx + (x - lx) * i / n, ly + (y - ly) * i / n)
        self._erase_last = (x, y)

    def _erase_at(self, x: float, y: float) -> None:
        keep = [s for s in self.strokes if not Stroke.new("", "pen", PAD_PEN, PAD_PEN_PX, s).hit(x, y, ERASE_PX)]
        if len(keep) != len(self.strokes):
            self.strokes = keep
            self._erased_any = True
            self.update()

    def image(self) -> QImage | None:
        """辨識用的圖（白底黑字），沒有筆跡時 None。"""
        if not self.strokes:
            return None
        strokes = [Stroke.new("", "pen", "#000000", OCR_PEN_PT, [(x / PX_PER_PT, y / PX_PER_PT) for x, y in s])
                   for s in self.strokes]
        return ink.strokes_image(strokes)

    # ---- 滑鼠／觸控筆（觸控筆事件沒接的話 Qt 會轉成滑鼠事件）-------------------------
    def mousePressEvent(self, ev) -> None:
        self.setFocus()
        pos = ev.position()
        if ev.button() == Qt.MouseButton.LeftButton:
            self._current = [(pos.x(), pos.y())]
        elif ev.button() == Qt.MouseButton.RightButton:
            self._snapshot()
            self._erasing, self._erased_any = True, False
            self._erase_last = (pos.x(), pos.y())
            self._erase_at(pos.x(), pos.y())

    def mouseMoveEvent(self, ev) -> None:
        pos = ev.position()
        if self._current is not None:
            lx, ly = self._current[-1]
            if abs(pos.x() - lx) + abs(pos.y() - ly) >= 0.8:
                self._current.append((pos.x(), pos.y()))
                self.update()
        elif self._erasing:
            self._erase_to(pos.x(), pos.y())

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self._current is not None:
            self._snapshot()
            self.strokes.append(self._current)
            self._current = None
            self._bump()
        elif ev.button() == Qt.MouseButton.RightButton and self._erasing:
            self._erasing = False
            if self._erased_any:
                self._bump()
            elif self._undo:
                self._undo.pop()  # 什麼都沒擦到：不留復原紀錄

    # ---- 鍵盤 -----------------------------------------------------------------
    def event(self, ev) -> bool:
        if ev.type() == QEvent.Type.ShortcutOverride and self._own_key(ev):
            ev.accept()  # 見模組說明：不讓閱讀器的 Ctrl+Z（復原劃記）等快捷鍵搶走
            return True
        return super().event(ev)

    @staticmethod
    def _own_key(ev) -> bool:
        """Ctrl+Z 與所有沒按 Ctrl／Alt 的鍵（閱讀器的單鍵快捷鍵 P、N… 在板子上不該觸發）。"""
        mods = ev.modifiers()
        if ev.key() == Qt.Key.Key_Z and mods == Qt.KeyboardModifier.ControlModifier:
            return True
        return not mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
                           | Qt.KeyboardModifier.MetaModifier)

    def keyPressEvent(self, ev) -> None:
        key = ev.key()
        if key == Qt.Key.Key_Z and ev.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.undo()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submitted.emit("auto")
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.clear()
        elif key == Qt.Key.Key_Escape:
            self.escaped.emit()
        ev.accept()

    # ---- 畫 -------------------------------------------------------------------
    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        ink.paint_grid_paper(p, QPointF(0, 0), (self.width() / 1.5, self.height() / 1.5), 1.5, QRectF(ev.rect()),
                             themed.grid_colors())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.strokes and self._current is None:
            p.setPen(QColor(60, 110, 60, 150))
            p.setFont(skin.ui_font(10.5))
            p.drawText(QRectF(self.rect()).adjusted(12, 10, -12, -10),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       tr("在這裡寫算式（例如 x²−5x+6=0）\n寫完按「解」或「＝」，Enter＝自動\n右鍵拖過去可以擦掉一筆"))
        pen = QPen(QColor(PAD_PEN), PAD_PEN_PX)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        for s in self.strokes + ([self._current] if self._current else []):
            p.drawPath(ink.stroke_path(s, QPointF(0, 0), 1.0))
        p.setPen(QPen(QColor(0, 0, 0, 60), 1))
        p.drawLine(QPointF(0, 0.5), QPointF(self.width(), 0.5))


class ResultCard(QFrame):
    """紀錄裡的一題：式子、結果、其他候選、動作按鈕。"""

    def __init__(self, entry: dict, panel: "HandwritingPanel"):
        super().__init__()
        self.entry, self.panel = entry, panel
        self.setObjectName("card")
        themed.sheet(self, "#card { background: @card; border: 1px solid @card_line; border-radius: 7px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 6)
        lay.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.tag = QPushButton()
        self.tag.setFlat(True)
        self.tag.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tag.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tag.setStyleSheet("QPushButton { color: #6E6E73; background: transparent; border: none; padding: 0; font-size: 9pt; }"
                               "QPushButton:hover { color: #0A6CF5; text-decoration: underline; }")
        self.tag.setToolTip(tr("跳到在這頁算的地方"))
        self.tag.clicked.connect(lambda: panel.pageRequested.emit(entry.get("page", "")))
        self.mode_label = QLabel()
        self.mode_label.setStyleSheet("color: rgba(0,0,0,110); font-size: 9pt;")
        top.addWidget(self.tag)
        top.addWidget(self.mode_label)
        top.addStretch(1)
        self.btn_stop = _button(tr("■ 停止"), tr("停止這題的計算"), _LINK, lambda: panel.stop_entry(entry))
        top.addWidget(self.btn_stop)
        top.addWidget(_button("✕", tr("從紀錄刪除"), _LINK, lambda: panel.remove_entry(entry)))
        lay.addLayout(top)
        self.view = RichView(17)
        lay.addWidget(self.view)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #D93025;")
        lay.addWidget(self.error)
        self.alts = QHBoxLayout()
        self.alts.setSpacing(4)
        lay.addLayout(self.alts)
        actions = QHBoxLayout()
        actions.setSpacing(5)
        self.btn_edit = _button(tr("改"), tr("把筆跡與 LaTeX 放回板子修改"), _LINK, lambda: panel.edit_entry(entry))
        self.btn_paste = _button(tr("貼到書頁"), tr("把整條算式連答案貼到目前這頁"), _LINK, lambda: panel.paste_entry(entry))
        self.btn_answer = _button(tr("只貼答案"), tr("只把答案貼到目前這頁"), _LINK,
                                  lambda: panel.paste_entry(entry, answer_only=True))
        self.btn_copy = _button(tr("複製"), tr("複製算式與結果（LaTeX）"), _LINK, lambda: panel.copy_entry(entry))
        for b in (self.btn_edit, self.btn_paste, self.btn_answer, self.btn_copy):
            actions.addWidget(b)
        actions.addStretch(1)
        lay.addLayout(actions)
        self.refresh()

    def refresh(self) -> None:
        e = self.entry
        self.tag.setText(self.panel.page_label(e["page"]) if e.get("page") else "")
        self.tag.setVisible(bool(e.get("page")))
        self.mode_label.setText(_mode_name(e["mode"]))
        res = e.get("result")
        tex = e["tex"]
        if e.get("job"):
            self.view.set_body(f"${tex}$　" + tr("計算中…"), "#555A60")
            self.error.hide()
        elif res and res.get("ok"):
            self.view.set_body(res["display"], "#1B4F9C")
            self.error.hide()
        else:
            self.view.set_body(f"${tex}$", "#1E1E1E")
            self.error.setText(tr("{error}　可以點其他候選，或按「改」修正。",
                                  error=(res or {}).get("error", tr("沒有算出結果"))))
            self.error.show()
        ok = bool(res and res.get("ok")) and not e.get("job")
        self.btn_stop.setVisible(bool(e.get("job")))
        self.btn_paste.setEnabled(ok)
        self.btn_answer.setEnabled(ok)
        self.btn_copy.setEnabled(ok)
        while self.alts.count():
            _drop(self.alts.takeAt(0).widget())
        others = [c for c in e.get("cands", []) if c != tex][:2]
        if others:
            lab = QLabel(tr("也可能是："))
            lab.setStyleSheet("color: rgba(0,0,0,120); font-size: 9pt;")
            self.alts.addWidget(lab)
            for c in others:
                chip = _button(c, tr("改用「{tex}」重算", tex=c), _CHIP, lambda t=c: self.panel.recompute(self.entry, t))
                chip.setMaximumWidth(150)
                self.alts.addWidget(chip)
            self.alts.addStretch(1)


class HandwritingPanel(QWidget):
    pageRequested = Signal(str)   # 跳到某頁（page_key）
    pasteRequested = Signal(str)  # 結果貼到目前頁
    escaped = Signal()
    closeRequested = Signal()

    def __init__(self, library: Library, kernel, page_label=None, current_page=None, parent: QWidget | None = None):
        super().__init__(parent)
        self.library, self.kernel = library, kernel
        self._ocr_png = b""         # 最近送去辨識的圖（送出計算時拿來學）
        self.page_label = page_label or (lambda key: key)
        self.current_page = current_page or (lambda: "")
        self.book_id: str | None = None
        self.entries: list[dict] = []
        self.cards: dict[str, ResultCard] = {}
        self._closed = False
        self._task = None
        self._task_version = -1     # 正在辨識的是哪一版筆跡
        self._shown_version = -1    # 候選與 LaTeX 對應哪一版筆跡
        self._pending_mode: str | None = None
        self._user_edited = False   # 使用者自己改過 LaTeX 欄（辨識結果回來時不要蓋掉）
        self._cands: list[str] = []
        self._stick_until = 0.0     # 剛加了卡片：這段時間內內容長高就捲到最下面
        self._missing: dict[str, int] = {}  # job id → 連續幾次在核心佇列裡找不到（偵測被取消）
        self.setMinimumWidth(300)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

        self._latex_timer = QTimer(self, singleShot=True, interval=250)
        self._latex_timer.timeout.connect(self._update_latex_preview)
        self._save_timer = QTimer(self, singleShot=True, interval=500)
        self._save_timer.timeout.connect(self._save)
        self._cancel_timer = QTimer(self, interval=CANCEL_CHECK_MS)
        self._cancel_timer.timeout.connect(self._check_cancelled)

        # 紀錄（上）
        self.paper = PaperArea()
        self.list_layout = QVBoxLayout(self.paper)
        self.list_layout.setContentsMargins(10, 8, 10, 10)
        self.list_layout.setSpacing(6)
        self.empty = QLabel(tr("寫在下面的方格紙上，按「解」或「＝」。\n算過的題目會一題一張排在這裡，"
                               "點頁碼可以跳回當時那頁。"))
        self.empty.setWordWrap(True)
        self.empty.setFont(skin.ui_font(10))
        self.empty.setStyleSheet("color: #8A8A8F;")
        self.empty.setContentsMargins(40, 8, 8, 0)
        self.list_layout.addStretch(1)
        self.list_layout.addWidget(self.empty)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.paper)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.verticalScrollBar().rangeChanged.connect(self._scroll_to_end)

        # 書寫區（下）
        self.pad = WritingPad()
        self.pad.changed.connect(self._pad_changed)
        self.pad.submitted.connect(self.submit)
        self.pad.escaped.connect(self.escaped.emit)
        bottom = QWidget()
        bottom.setObjectName("bottom")
        themed.sheet(bottom, "#bottom { background: @surface2; }")
        b = QVBoxLayout(bottom)
        b.setContentsMargins(0, 0, 0, 0)
        b.setSpacing(0)
        strip = QWidget()
        s = QVBoxLayout(strip)
        s.setContentsMargins(8, 5, 8, 5)
        s.setSpacing(3)
        self.status = QLabel(_idle_hint())
        themed.sheet(self.status, "color: @text2; font-size: 9pt;")
        self.status.setFixedHeight(self.status.fontMetrics().height() + 4)  # 一行不折行（折行會讓方格紙跳動）
        self.preview = RichView(18)
        preview_box = QWidget()                        # 預覽固定高度：RichView 自己會依內容改高度
        preview_box.setFixedHeight(PREVIEW_H)
        self.preview.setParent(preview_box)
        preview_box.installEventFilter(self)
        self._preview_box = preview_box
        chips = QWidget()
        chips.setFixedHeight(CHIPS_H)
        cand_row = QHBoxLayout(chips)
        cand_row.setContentsMargins(0, 0, 0, 0)
        cand_row.setSpacing(4)
        self.cand_box = QHBoxLayout()
        self.cand_box.setSpacing(4)
        cand_row.addLayout(self.cand_box)
        cand_row.addStretch(1)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(tr("LaTeX（辨識結果會出現在這裡，可以直接改或打字）"))
        self.edit.setStyleSheet("font-family: Consolas; font-size: 10.5pt; padding: 2px 4px;")
        self.edit.textChanged.connect(lambda _t: self._latex_timer.start())
        self.edit.textEdited.connect(self._latex_edited)
        self.edit.returnPressed.connect(lambda: self.submit("auto"))
        s.addWidget(self.status)
        s.addWidget(preview_box)
        s.addWidget(chips)
        s.addWidget(self.edit)
        self.btn_undo = _button("↶", tr("復原筆畫（Ctrl+Z）"), _BTN, self.pad.undo)
        self.btn_clear = _button(tr("清除"), tr("清空板子（Delete）；清錯了可以按 ↶"), _BTN, self.clear_pad)
        self.btn_recognize = _button(tr("辨識"), tr("寫完了：辨識成 LaTeX 先看看對不對（不會計算）"), _BTN,
                                     self.recognize_now)
        self.btn_eval = _button(tr("＝ 求值"), tr("算出值：5×4= → 20、∫…dx → 結果"), _BTN_GO, lambda: self.submit("eval"))
        self.btn_solve = _button(tr("解"), tr("解出未知數（x 優先；沒有等號就當作 = 0；兩行就是聯立；不等式解出範圍）"), _BTN_GO,
                                 lambda: self.submit("solve"))
        self.btn_truth = _button("T/F", tr("判斷命題真假：∀x∈ℝ, x²≥0 → T；∃x∈ℤ, x²=2 → F（附反例或例子）。"
                                    "沒被 ∀∃ 綁住的變數當作任意實數"), _BTN_GO, lambda: self.submit("truth"))
        self.buttons = _ButtonBar([self.btn_undo, self.btn_clear, self.btn_recognize],
                                  [self.btn_eval, self.btn_solve, self.btn_truth])
        b.addWidget(strip)
        b.addWidget(self.pad, 1)
        b.addWidget(self.buttons)

        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setHandleWidth(5)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.scroll)
        self.split.addWidget(bottom)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setSizes([260, 420])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = self._build_header()
        lay.addWidget(head)
        fit_to_header(self, head)
        lay.addWidget(self.split, 1)

        kernel.finished.connect(self._on_kernel)
        if hasattr(kernel, "failed"):
            kernel.failed.connect(self._kernel_failed)

    def _build_header(self) -> QWidget:
        head = _Header()
        themed.sheet(head, _Header.STYLE)
        title = QLabel(tr("手寫計算"))
        title.setFont(skin.ui_font(12, bold=True))
        themed.sheet(title, "color: @text;")
        hint = QLabel(tr("寫完按「解」"))
        hint.setFont(skin.ui_font(9))
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        btn_clear_all = _button(tr("清空紀錄"), tr("刪除這本書的全部手寫計算紀錄"), _Header.STYLE, self.clear_history)
        btn_close = _button("✕", tr("收起手寫計算（Ctrl+K）"), _Header.STYLE, self.closeRequested.emit)
        self.btn_learn = _button(tr("學習"), tr("辨識會記住你的修正，越用越準（只存在這台電腦）"), _Header.STYLE, lambda: None)
        self.learn_menu = QMenu(self.btn_learn)
        self.learn_menu.aboutToShow.connect(self._fill_learn_menu)
        self.btn_learn.setMenu(self.learn_menu)
        row = QHBoxLayout(head)
        row.setContentsMargins(12, 7, 8, 11)
        row.setSpacing(8)
        row.addWidget(title)
        row.addWidget(hint, 1)
        row.addWidget(self.btn_learn)
        row.addWidget(btn_clear_all)
        row.addWidget(btn_close)
        return head

    def sizeHint(self) -> QSize:
        return QSize(380, 600)

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape:
            self.escaped.emit()
        ev.accept()  # 見模組說明：不能傳給閱讀器

    def focus_pad(self) -> None:
        self.pad.setFocus()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self._preview_box and ev.type() == QEvent.Type.Resize:
            self.preview.setFixedWidth(obj.width())
        return super().eventFilter(obj, ev)

    # ---- 辨識 -----------------------------------------------------------------
    def _pad_changed(self) -> None:
        typed = self._user_edited
        self._shown_version = -1
        self._user_edited = False
        if self._task is not None and self._task_version != self.pad.version:
            self._task.cancel()
            self._task = None
        if self.pad.is_empty():
            self._pending_mode = None
        if not typed and (self.edit.text() or self._cands):
            self.edit.clear()          # 筆跡改了，舊的辨識結果不再對應（使用者自己打的字留著）
            self._show_candidates([])
        self.status.setText(_idle_hint())

    def recognize_now(self) -> None:
        """「辨識」按鈕：只辨識，不計算。"""
        self._pending_mode = None
        if self.pad.is_empty():
            self.status.setText(tr("先在方格紙上寫算式。"))
            return
        if self._shown_version == self.pad.version and self.edit.text().strip():
            return
        self._recognize()

    def _recognize(self) -> None:
        image = self.pad.image()
        if image is None or (self._task is not None and self._task_version == self.pad.version):
            return
        version = self.pad.version
        self._task_version = version
        self.status.setText(tr("辨識中…"))
        self._ocr_png = image_png(image)
        self._task = run_in_background(formula_ocr.recognize_png, self._ocr_png, True,
                                       memory=ocr_memory.for_library(self.library))
        self._task.finished.connect(lambda cands, v=version: self._got_candidates(cands, v))
        self._task.failed.connect(lambda msg, v=version: self._ocr_failed(msg, v))

    def _got_candidates(self, cands: list[str], version: int) -> None:
        if self._closed or version != self.pad.version:
            return  # 筆跡已經改了，等下一次辨識
        self._task = None
        cands = _distinct(cands)
        self._show_candidates(cands[:3])
        if self._user_edited:
            return  # 使用者已經自己打了：只更新候選
        self._shown_version = version
        self.edit.setText(cands[0] if cands else "")
        if not cands:
            self.status.setText(tr("認不出來：再寫清楚一點，或直接在 LaTeX 欄打字。"))
            self._pending_mode = None
            return
        self.status.setText(tr("辨識結果（不對就點其他候選或直接改），再按「解」或「＝」。"))
        if self._pending_mode is not None:
            mode, self._pending_mode = self._pending_mode, None
            self._compute(mode)

    def _ocr_failed(self, msg: str, version: int) -> None:
        if self._closed or version != self.pad.version:
            return
        self._task = None
        self._pending_mode = None
        self.status.setText(tr("辨識失敗：{msg}（可以直接在 LaTeX 欄打字）", msg=msg))

    def _show_candidates(self, cands: list[str]) -> None:
        self._cands = list(cands)
        while self.cand_box.count():
            _drop(self.cand_box.takeAt(0).widget())
        for i, tex in enumerate(cands):
            chip = _button(f"{i + 1}. {tex}", tex, _CHIP, lambda t=tex: self.edit.setText(t))
            chip.setMaximumWidth(150)
            self.cand_box.addWidget(chip)

    def _latex_edited(self, _text: str) -> None:
        """使用者自己改 LaTeX：之後按鈕就用這個，不再等辨識。"""
        self._shown_version = self.pad.version
        self._user_edited = True
        self._pending_mode = None

    def _update_latex_preview(self) -> None:
        tex = self.edit.text().strip()
        self.preview.set_body(f"${tex}$" if tex else "")

    def clear_pad(self) -> None:
        self.pad.clear()
        self.pad.setFocus()

    # ---- 計算 -----------------------------------------------------------------
    def submit(self, mode: str) -> None:
        """「＝」「解」或 Enter。辨識好了就直接算；還沒好就辨識完自動算。"""
        if self.pad.is_empty() or self._shown_version == self.pad.version:
            if self.edit.text().strip():
                self._compute(mode)
            elif self.pad.is_empty():
                self.status.setText(tr("先在方格紙上寫算式（或在 LaTeX 欄打字）。"))
            return
        self._pending_mode = mode
        self.status.setText(tr("辨識中…，好了會自動計算"))
        self._recognize()

    def _compute(self, mode: str) -> None:
        tex = self.edit.text().strip()
        if not tex or self._closed:
            return
        if self._ocr_png and self._shown_version == self.pad.version:   # 記住這次用了什麼（D36）
            ocr_memory.learn(self.library, self._ocr_png, tex, self.pad.strokes)
        entry = {"id": uuid.uuid4().hex[:10], "tex": tex, "mode": mode, "cands": list(self._cands),
                 "page": self.current_page(), "t": time.time(), "result": None,
                 "strokes": [list(s) for s in self.pad.strokes]}
        self.entries.append(entry)
        self._add_card(entry)
        self._run_entry(entry)
        self._pending_mode = None
        self.pad.clear()          # 馬上可以寫下一題；寫錯了 Ctrl+Z 還拿得回來
        self.edit.clear()
        self._show_candidates([])
        self.status.setText(tr("已送出計算；可以接著寫下一題。"))
        self.pad.setFocus()

    def _run_entry(self, entry: dict) -> None:
        job = f"{FOREIGN_PREFIX}{uuid.uuid4().hex[:8]}"
        entry["job"], entry["result"] = job, None
        self._missing.pop(job, None)
        self.kernel.execute(job, hw_compute.kernel_code(entry["tex"], entry["mode"]))
        self._cancel_timer.start()
        self._refresh(entry)

    def recompute(self, entry: dict, tex: str) -> None:
        """卡片上點「也可能是」的候選：同一張卡改用那個式子重算。"""
        if entry.get("job"):
            return
        entry["tex"] = tex
        self._run_entry(entry)

    def stop_entry(self, entry: dict) -> None:
        """正在算就中斷核心（排隊中的其他題目也會取消，由取消偵測標記）；只是排隊就不再等它的結果。"""
        job = entry.get("job")
        if not job:
            return
        if self.kernel.running_id() == job:
            self.kernel.interrupt()
        entry["job"], entry["result"] = None, {"ok": False, "error": tr("已停止")}
        self._refresh(entry)

    def _job_entry(self, job: str) -> dict | None:
        return next((e for e in self.entries if e.get("job") == job), None)

    def _on_kernel(self, cell_id: str, result) -> None:
        if self._closed or not cell_id.startswith(FOREIGN_PREFIX):
            return
        entry = self._job_entry(cell_id)
        if entry is None:
            return  # 別的功能（確認小窗）的計算，或已經刪掉的題目
        entry["job"] = None
        self._missing.pop(cell_id, None)
        entry["result"] = hw_compute.parse_output(result.outputs) or {"ok": False, "error": tr("計算核心沒有回傳結果")}
        self._refresh(entry)
        self._save_timer.start()

    def _kernel_failed(self, message: str) -> None:
        for e in self.entries:
            if e.get("job"):
                e["job"], e["result"] = None, {"ok": False, "error": message}
                self._refresh(e)

    def _check_cancelled(self) -> None:
        """計算紙按了中斷／重啟會清掉排隊中的題目而不通知：連續兩次查不到就標成已取消。"""
        pending = [e for e in self.entries if e.get("job")]
        if not pending:
            self._cancel_timer.stop()
            return
        running = self.kernel.running_id()
        for e in pending:
            job = e["job"]
            if job == running or self.kernel.is_queued(job):
                self._missing.pop(job, None)
                continue
            self._missing[job] = self._missing.get(job, 0) + 1
            if self._missing[job] >= 2:
                self._missing.pop(job, None)
                e["job"], e["result"] = None, {"ok": False, "error": tr("已取消（計算核心被中斷或重啟）")}
                self._refresh(e)

    # ---- 紀錄 -----------------------------------------------------------------
    def _add_card(self, entry: dict) -> None:
        card = ResultCard(entry, self)
        self.cards[entry["id"]] = card
        self.list_layout.insertWidget(self.list_layout.count() - 1, card)
        self.empty.hide()
        self._stick_until = time.monotonic() + 0.6

    def _refresh(self, entry: dict) -> None:
        card = self.cards.get(entry["id"])
        if card is not None:
            card.refresh()

    def _scroll_to_end(self, _lo: int, hi: int) -> None:
        """新題目出現時捲到最下面；重算舊題目（卡片變高）時不要把使用者正在看的地方捲走。"""
        if time.monotonic() < self._stick_until:
            self.scroll.verticalScrollBar().setValue(hi)

    def remove_entry(self, entry: dict) -> None:
        if entry.get("job") and self.kernel.running_id() == entry["job"]:
            self.kernel.interrupt()
        if entry in self.entries:
            self.entries.remove(entry)
        _drop(self.cards.pop(entry["id"], None))
        self.empty.setVisible(not self.entries)
        self._save_timer.start()

    def _fill_learn_menu(self) -> None:
        """「學習」選單：開關、目前會自動改的認錯、清除（D36）。"""
        menu, mem = self.learn_menu, ocr_memory.for_library(self.library)
        menu.clear()
        on = self.library.setting("ocr_learn", True) is not False
        toggle = menu.addAction(tr("記住我的修正（只存在這台電腦）"))
        toggle.setCheckable(True)
        toggle.setChecked(on)
        toggle.toggled.connect(lambda v: self.library.set_setting("ocr_learn", bool(v)))
        menu.addSeparator()
        rules = mem.rules()
        head = menu.addAction(tr("已經學會自動改 {n} 種認錯", n=len(rules)) if rules
                              else tr("還沒有學會的認錯（同一種錯改兩次就會記住）"))
        head.setEnabled(False)
        for wrong, right, n in rules[:8]:
            fixed = right.replace(' ', '') or tr("（刪掉）")
            a = menu.addAction(f"    {wrong.replace(' ', '')}  →  {fixed}" + tr("　（改過 {n} 次）", n=n))
            a.setEnabled(False)
        menu.addSeparator()
        clear = menu.addAction(tr("清除記住的修正…"))
        clear.setEnabled(mem.size() > 0)
        clear.triggered.connect(self._clear_learned)

    def _clear_learned(self) -> None:
        ans = QMessageBox.question(self, tr("清除記住的修正"), tr("刪除辨識記住的所有修正？之後要重新學。（無法復原）"))
        if ans == QMessageBox.StandardButton.Yes:
            ocr_memory.for_library(self.library).clear()

    def clear_history(self) -> None:
        if not self.entries:
            return
        ans = QMessageBox.question(self, tr("清空紀錄"),
                                   tr("刪除這本書的 {n} 題手寫計算紀錄？（無法復原）", n=len(self.entries)))
        if ans != QMessageBox.StandardButton.Yes:
            return
        for e in list(self.entries):
            self.remove_entry(e)

    def edit_entry(self, entry: dict) -> None:
        if entry.get("strokes"):
            self.pad.set_strokes(entry["strokes"])
        else:
            self.pad.clear()
        self._show_candidates(entry.get("cands", []))
        self.edit.setText(entry["tex"])
        self._shown_version = self.pad.version   # 放回來的 LaTeX 就是這份筆跡的結果
        self.status.setText(tr("改好後按「解」或「＝」（會新增一題）。"))
        self.edit.setFocus()

    def paste_entry(self, entry: dict, answer_only: bool = False) -> None:
        """貼到書頁：預設整條算式連答案（5×4 = 20、x²−4=0 ⇒ x = −2, 2）；answer_only 只貼答案。"""
        res = entry.get("result") or {}
        if res.get("ok"):
            self.pasteRequested.emit(res["paste"] if answer_only else full_text(res))

    def copy_entry(self, entry: dict) -> None:
        res = entry.get("result") or {}
        if res.get("ok"):
            QGuiApplication.clipboard().setText(full_text(res))
            self.status.setText(tr("已複製算式與結果。"))

    # ---- 換書與存檔 -------------------------------------------------------------
    def _key(self) -> str:
        return f"hw_history:{self.book_id}"

    def _save(self) -> None:
        if self.book_id is None or self._closed:
            return
        keep = [{k: e[k] for k in ("id", "tex", "mode", "cands", "page", "t", "result")}
                for e in self.entries if not e.get("job")][-HISTORY_LIMIT:]
        self.library.set_setting(self._key(), keep)

    def set_book(self, book_id: str | None) -> None:
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._save()
        for card in self.cards.values():
            _drop(card)
        self.cards, self.entries = {}, []
        self.book_id = book_id
        self.pad.clear()
        self.pad._undo.clear()
        if book_id is not None:
            for e in self.library.setting(self._key(), []) or []:
                if isinstance(e, dict) and e.get("tex"):
                    e.setdefault("cands", [])
                    e.setdefault("mode", "auto")
                    e["job"], e["strokes"] = None, []
                    self.entries.append(e)
                    self._add_card(e)
        self.empty.setVisible(not self.entries)

    def refresh_labels(self) -> None:
        for card in self.cards.values():
            card.refresh()

    def shutdown(self) -> None:
        """關程式前呼叫：存檔，之後不再碰書庫。"""
        if self._task is not None:
            self._task.cancel()
        self._cancel_timer.stop()
        self.set_book(None)
        self._closed = True
        try:
            self.kernel.finished.disconnect(self._on_kernel)
        except (RuntimeError, TypeError):
            pass

