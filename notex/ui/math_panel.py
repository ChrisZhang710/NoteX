"""計算紙（M4）：閱讀器右側可拖寬度的面板，一格一段 Python／SymPy 或一段筆記（文字＋LaTeX）。

外觀：皮革封頭的黃色橫線便條本（可切換淡綠方格紙）。每格左上角有「在哪一頁算的」頁碼籤，點了跳回那頁。
一格的畫面在 math_cells.py；這裡管格子的增刪、存檔、執行與核心狀態。

操作：
- Shift+Enter 執行並跳到下一格（最後一格就新增一格）；Ctrl+Enter 執行、留在原格；Ctrl+. 中斷。
- 筆記格邊打邊排版。「貼到書頁」把結果變成目前頁上的文字方塊（可復原）。
- 刪除的格子可以馬上「復原刪除」（只記最近一格）。

執行在 mathx/worker.py 的 KernelWorker（背景執行緒＋獨立核心行程），介面不會被無窮迴圈卡住。
整個程式共用一個核心；算到一半換書時，結果仍會寫回原本那本書的格子。

鍵盤：面板吃掉自己收到的所有按鍵（keyPressEvent），不能往上傳給閱讀器，否則在格子裡按 Esc 會關書、
按到底的方向鍵會翻頁。Esc 發 escaped，由閱讀器把焦點拿回書頁。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..core.cells import Cell, CellStore, save_result
from ..core.library import Library
from ..mathx.kernel import ExecResult
from ..i18n import tr
from ..mathx.worker import KernelWorker
from . import ink, skin, style
from .math_cells import MARGIN_X, CellWidget

LINE_STEP = 24
UNDO_DELETE_MS = 10_000


FOREIGN_PREFIX = "hw:"  # 別的功能（手寫算式）借用計算核心時的 cell id 開頭，計算紙不處理


class PaperArea(QWidget):
    """儲存格的容器，畫便條紙背景（橫線＋左側紅色邊線，或淡綠方格）。"""

    def __init__(self):
        super().__init__()
        self.paper = "ruled"

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        r = QRectF(ev.rect())
        if self.paper == "grid":
            ink.paint_grid_paper(p, QPointF(0, 0), (self.width() / 1.5, self.height() / 1.5), 1.5, r, style.grid_colors())
            return
        # 紙：淺色模式白紙，深色模式米黃紙（style 的 paper token），上面的字永遠是深色
        p.fillRect(r, style.c("paper"))
        p.setPen(QPen(style.c("paper_line"), 1))
        for y in range(int(r.top() // LINE_STEP) * LINE_STEP, int(r.bottom()) + LINE_STEP, LINE_STEP):
            p.drawLine(QPointF(r.left(), y + 0.5), QPointF(r.right(), y + 0.5))
        p.setPen(QPen(style.c("paper_margin"), 1))
        for x in (MARGIN_X - 3, MARGIN_X):
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))


PANEL_MIN_WIDTH = 300


def fit_to_header(panel: QWidget, *rows: QWidget) -> None:
    """右側面板最窄 300，但不能窄到標頭（與其他按鈕列）的按鈕被擠扁（英文字比較長）；說明文字（Ignored）不算。"""
    need = PANEL_MIN_WIDTH
    for row in rows:
        for w in [row] + row.findChildren(QWidget):
            w.ensurePolished()
        need = max(need, row.minimumSizeHint().width())
    panel.setMinimumWidth(need)


class _Header(QWidget):
    """右側面板的標頭（計算紙、手寫計算、問 AI 共用）：素色底＋下緣細線，按鈕是扁平的。"""

    STYLE = """
        QPushButton { color: @text; background: transparent; border: none;
                      border-radius: 7px; padding: 4px 9px; font-weight: 600; }
        QPushButton:hover { background: @hover; }
        QPushButton:pressed { background: @pressed; }
        QPushButton:disabled { color: @text3; }
        QLabel { color: @text2; background: transparent; }
    """

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        r = QRectF(self.rect())
        p.fillRect(r, style.c("surface2"))
        p.setPen(QPen(style.c("line"), 1))
        p.drawLine(QPointF(0, r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))


class MathPanel(QWidget):
    pageRequested = Signal(str)       # 跳到某頁（page_key）
    pasteRequested = Signal(str)      # 把文字／公式貼到目前頁
    imagePasteRequested = Signal(str)  # 把圖表（base64 PNG）貼到目前頁
    escaped = Signal()                # 在面板裡按 Esc
    closeRequested = Signal()

    def __init__(self, library: Library, worker: KernelWorker, page_label=None, current_page=None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.worker = worker
        self.page_label = page_label or (lambda key: key)     # page_key → 「p.237」
        self.current_page = current_page or (lambda: "")      # 目前正在看的 page_key
        self.store: CellStore | None = None
        self.widgets: dict[str, CellWidget] = {}
        self._dirty: set[str] = set()
        self._deleted: Cell | None = None
        self._closed = False
        self._save_timer = QTimer(self, singleShot=True, interval=500)
        self._save_timer.timeout.connect(self._flush_sources)
        self._undo_timer = QTimer(self, singleShot=True, interval=UNDO_DELETE_MS)
        self.setMinimumWidth(300)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

        self.paper = PaperArea()
        self.cells_layout = QVBoxLayout(self.paper)
        self.cells_layout.setContentsMargins(0, 8, 0, 60)
        self.cells_layout.setSpacing(8)
        self.empty = self._build_empty()
        self.cells_layout.addWidget(self.empty)
        self.cells_layout.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.paper)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.undo_bar = QPushButton(tr("↶ 復原刪除的格子"))
        self.undo_bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        style.sheet(self.undo_bar, "QPushButton { color: @accent; background: @accent_soft; border: none;"
                                   " border-bottom: 1px solid @line; padding: 6px; font-weight: 600; }"
                                   "QPushButton:hover { background: @hover; }")
        self.undo_bar.clicked.connect(self.undo_delete)
        self.undo_bar.hide()
        self._undo_timer.timeout.connect(self.undo_bar.hide)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = self._build_header()
        lay.addWidget(head)
        fit_to_header(self, head)
        lay.addWidget(self.undo_bar)
        lay.addWidget(self.scroll, 1)
        add = QShortcut(QKeySequence("Ctrl+Shift+Return"), self)
        add.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        add.activated.connect(lambda: self.add_cell("python", after=self._focused()))
        if library.setting("math_paper") == "grid":
            self.toggle_paper()

        worker.starting.connect(self._on_starting)
        worker.ready.connect(self._on_ready)
        worker.started.connect(self._on_started)
        worker.finished.connect(self._on_finished)
        worker.failed.connect(self._on_failed)
        worker.restarted.connect(self._on_restarted)
        self._update_buttons()

    def _build_header(self) -> QWidget:
        head = _Header()
        style.sheet(head, _Header.STYLE)
        title = QLabel(tr("計算紙"))
        title.setFont(style.font(11.5, "bold"))
        style.sheet(title, "color: @text;")
        self.status = QLabel(tr("第一次執行時會啟動計算核心"))
        self.status.setFont(skin.ui_font(9))
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # 長訊息不撐寬面板
        btn_close = self._head_button("✕", tr("收起計算紙（Ctrl+M）"), self.closeRequested.emit)
        self.btn_add = self._head_button(tr("＋ 計算"), tr("新增一格 Python／SymPy（Ctrl+Shift+Enter）"),
                                         lambda: self.add_cell("python"))
        self.btn_note = self._head_button(tr("＋ 筆記"), tr("新增一格筆記（文字＋LaTeX 公式）"), lambda: self.add_cell("latex"))
        self.btn_stop = self._head_button(tr("■ 中斷"), tr("中斷正在執行的程式，變數保留（Ctrl+.）"), self.interrupt)
        self.btn_restart = self._head_button(tr("↻ 重啟"), tr("重新啟動計算核心（變數全部清空）"), self.restart)
        self.btn_paper = self._head_button(tr("方格"), tr("切換橫線便條紙／方格紙"), self.toggle_paper)
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(title)
        row1.addWidget(self.status, 1)
        row1.addWidget(btn_close)
        row2.setSpacing(5)
        row2.addWidget(self.btn_add)
        row2.addWidget(self.btn_note)
        row2.addStretch(1)
        for b in (self.btn_stop, self.btn_restart, self.btn_paper):
            row2.addWidget(b)
        lay = QVBoxLayout(head)
        lay.setContentsMargins(12, 7, 8, 11)
        lay.setSpacing(6)
        lay.addLayout(row1)
        lay.addLayout(row2)
        return head

    @staticmethod
    def _build_empty() -> QLabel:
        lab = QLabel(tr("這本書還沒有計算。按「＋ 計算」新增一格，輸入例如\n\n"
                        "　　laplace_transform(t*exp(-2*t), t, s)\n\n再按 Shift+Enter 執行。\n\n"
                        "已經準備好：SymPy 全部函式、np（NumPy）、plt（畫圖）、ureg（單位）；"
                        "x y z t s n k 已經是符號，可以直接用。"))
        lab.setWordWrap(True)
        lab.setFont(skin.ui_font(10.5))
        lab.setStyleSheet("color: #6E6E73;")   # 在白紙上
        lab.setContentsMargins(MARGIN_X + 14, 14, 16, 0)
        return lab

    @staticmethod
    def _head_button(text: str, tip: str, fn) -> QPushButton:
        b = QPushButton(text)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda _=False: fn())
        return b

    def sizeHint(self) -> QSize:
        return QSize(420, 600)

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape:
            self.escaped.emit()
        ev.accept()  # 見模組說明：不能傳給閱讀器

    # ---- 書本 -----------------------------------------------------------
    def set_book(self, book_id: str | None) -> None:
        self._flush_sources()
        for w in self.widgets.values():
            w.setParent(None)
            w.deleteLater()
        self.widgets.clear()
        self._deleted = None
        self.undo_bar.hide()
        self.store = CellStore(self.library, book_id) if book_id else None
        if self.store is not None:
            for c in self.store.cells():
                w = self._insert_widget(c)
                if self.worker.running_id() == c.id:  # 上次離開時還在算
                    w.set_state("running")
                elif self.worker.is_queued(c.id):
                    w.set_state("queued")
        self._update_empty()

    def refresh_labels(self) -> None:
        for w in self.widgets.values():
            w.tag.setText(self.page_label(w.cell.page_key))

    def _insert_widget(self, cell: Cell, index: int | None = None) -> CellWidget:
        w = CellWidget(cell, self.page_label(cell.page_key))
        w.runRequested.connect(self.run_cell)
        w.deleteRequested.connect(self.delete_cell)
        w.pasteRequested.connect(self._paste)
        w.pageRequested.connect(self.pageRequested)
        w.sourceChanged.connect(self._source_changed)
        w.editor.escaped.connect(self.escaped)
        if index is None:
            index = self.cells_layout.count() - 1  # stretch 之前
        self.cells_layout.insertWidget(index, w)
        self.widgets[cell.id] = w
        return w

    def ordered(self) -> list[CellWidget]:
        items = (self.cells_layout.itemAt(i).widget() for i in range(self.cells_layout.count()))
        return [w for w in items if isinstance(w, CellWidget)]

    def _focused(self) -> CellWidget | None:
        return next((w for w in self.widgets.values() if w.editor.hasFocus()), None)

    def _update_empty(self) -> None:
        self.empty.setVisible(not self.widgets)

    # ---- 儲存格操作 --------------------------------------------------------
    def add_cell(self, kind: str = "python", after: CellWidget | None = None, source: str = "") -> CellWidget | None:
        if self.store is None:
            return None
        cell = self.store.add(self.current_page(), kind, source, after.cell if after else None)
        w = self._insert_widget(cell, self.cells_layout.indexOf(after) + 1 if after is not None else None)
        self._update_empty()
        self._focus_cell(w)
        return w

    def _focus_cell(self, w: CellWidget) -> None:
        w.editor.setFocus()
        # 版面排好之後才知道新格子在哪裡；以 w 為 context，格子先被刪掉時自動作廢
        QTimer.singleShot(0, w, lambda: self.scroll.ensureWidgetVisible(w, 0, 40))

    def delete_cell(self, w: CellWidget) -> None:
        if self.store is None:
            return
        w.cell.source = w.editor.toPlainText()
        if self.worker.running_id() == w.cell.id:
            self.interrupt()
        self.store.delete(w.cell)
        self.widgets.pop(w.cell.id, None)
        self._dirty.discard(w.cell.id)
        w.setParent(None)
        w.deleteLater()
        if w.cell.source.strip():
            self._deleted = w.cell
            self.undo_bar.show()
            self._undo_timer.start()
        self._update_empty()

    def undo_delete(self) -> None:
        cell, self._deleted = self._deleted, None
        self.undo_bar.hide()
        if cell is None or self.store is None:
            return
        self.store.save(cell)
        position = [c.id for c in self.store.cells()].index(cell.id)
        others = self.ordered()
        at = self.cells_layout.indexOf(others[position]) if position < len(others) else None
        self._focus_cell(self._insert_widget(cell, at))
        self._update_empty()

    def _source_changed(self, w: CellWidget) -> None:
        self._dirty.add(w.cell.id)
        self._save_timer.start()

    def _flush_sources(self) -> None:
        self._save_timer.stop()
        dirty, self._dirty = self._dirty, set()
        if self.store is None:
            return
        for cid in dirty:
            w = self.widgets.get(cid)
            if w is not None:
                w.cell.source = w.editor.toPlainText()
                self.store.save(w.cell)

    def run_cell(self, w: CellWidget, go_next: bool = False) -> None:
        if self.store is None:
            return
        w.cell.source = w.editor.toPlainText()
        self._dirty.discard(w.cell.id)
        self.store.save(w.cell)
        if w.cell.kind == "python" and w.cell.source.strip():
            w.set_state("queued" if self.worker.is_busy() else "running")
            self.worker.execute(w.cell.id, w.cell.source)
            self._update_buttons()
        if go_next:
            order = self.ordered()
            i = order.index(w)
            if i + 1 < len(order):
                self._focus_cell(order[i + 1])
            else:
                self.add_cell(w.cell.kind)

    def interrupt(self) -> None:
        self._drop(self.worker.interrupt())

    def restart(self) -> None:
        self.status.setText(tr("重新啟動中…"))
        self._drop(self.worker.restart())

    def _drop(self, cell_ids: list[str]) -> None:
        for cid in cell_ids:
            w = self.widgets.get(cid)
            if w is not None and self.worker.running_id() != cid:
                w.set_state("")
        self._update_buttons()

    def toggle_paper(self) -> None:
        grid = self.paper.paper == "ruled"
        self.paper.paper = "grid" if grid else "ruled"
        self.btn_paper.setText(tr("橫線") if grid else tr("方格"))
        self.library.set_setting("math_paper", self.paper.paper)
        self.paper.update()

    def _paste(self, w: CellWidget) -> None:
        image, text = w.paste_image(), w.paste_text()
        if image:  # 有圖表時只貼圖：旁邊的文字通常是 <Figure …> 或 plot 的回傳值
            self.imagePasteRequested.emit(image)
        elif text:
            self.pasteRequested.emit(text)

    # ---- 核心回報 ---------------------------------------------------------
    def _update_buttons(self) -> None:
        self.btn_stop.setEnabled(self.worker.is_busy())

    def _on_starting(self) -> None:
        self.status.setText(tr("核心啟動中…（約 3 秒）"))

    def _on_ready(self, seconds: float) -> None:
        self.status.setText(tr("核心就緒（{seconds:.1f} 秒）", seconds=seconds))

    def _on_failed(self, message: str) -> None:
        self.status.setText(message)
        self.status.setToolTip(message)

    def _on_restarted(self) -> None:
        self.status.setText(tr("核心已重啟，變數已清空"))

    def _on_started(self, cell_id: str) -> None:
        if cell_id.startswith(FOREIGN_PREFIX):
            return
        w = self.widgets.get(cell_id)
        if w is not None:
            w.set_state("running")
        self.status.setText(tr("執行中…"))
        self._update_buttons()

    def _on_finished(self, cell_id: str, result: ExecResult) -> None:
        if cell_id.startswith(FOREIGN_PREFIX):
            self._update_buttons()
            return  # 手寫辨識借用核心算的，不是計算紙的格子
        if self._closed:
            return  # 書庫已經關了
        interrupted = result.status == "aborted" or any(o.get("ename") == "KeyboardInterrupt" for o in result.outputs)
        failed_to_start = any(o.get("ename") == "KernelError" for o in result.outputs)  # 狀態列已經有原因
        if not self.worker.is_busy() and not failed_to_start:
            self.status.setText(tr("已中斷") if interrupted else
                                tr("完成（{elapsed:.2f} 秒）", elapsed=result.elapsed) if result.status == "ok"
                                else tr("發生錯誤"))
        self._update_buttons()
        outputs = list(result.outputs)
        if result.execution_count:
            outputs.append({"type": "count", "count": result.execution_count})
        w = self.widgets.get(cell_id)
        if w is None:
            save_result(self.library, cell_id, outputs, result.status)  # 換書了（或格子刪掉了）
            return
        w.cell.outputs = outputs
        w.cell.status = result.status
        self.store.save(w.cell)
        w.set_state("queued" if self.worker.is_queued(cell_id) else "")

    def shutdown(self) -> None:
        """關程式前呼叫：存檔，之後不再碰書庫。"""
        self.set_book(None)
        self._closed = True
