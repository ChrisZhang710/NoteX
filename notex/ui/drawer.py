"""閱讀器左側的側欄（擬物化時代是皮革抽屜）：目錄、書籤、筆記（便利貼與文字方塊）、錯題本、搜尋五個分頁。

只負責顯示與發訊號，不碰書庫也不碰渲染行程：內容由 ReaderWindow 塞進來（set_toc／set_bookmarks／set_notes／
add_hit），點了項目發 pageChosen(page_key)。搜尋的執行在 ui/book_search.py。

按鍵：抽屜裡的按鍵不會漏給閱讀器（否則在搜尋框按 Esc 會關書、按方向鍵會翻頁）；Esc 發 escaped。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.pagenum import PageNumbers
from ..i18n import tr
from . import style

TOC, MARKS, NOTES, SNIPS, SEARCH = range(5)
SEARCH_DELAY_MS = 350
MIN_AUTO_CHARS = 2  # 打字時自動搜尋至少要幾個字；按 Enter 不受限
_KEY = Qt.ItemDataRole.UserRole
_KIND = Qt.ItemDataRole.UserRole + 1   # 搜尋結果的種類（"ink"＝手寫）
_SNIP = Qt.ItemDataRole.UserRole + 1


class Drawer(QFrame):
    pageChosen = Signal(str)        # page_key
    searchRequested = Signal(str)   # 空字串 = 清掉搜尋
    tabChanged = Signal(int)
    escaped = Signal()
    snipAction = Signal(str, str)   # copy / done / delete, 截圖 id

    STYLE = """
        QTreeWidget, QListWidget { background: transparent; border: none; color: @text; font-size: 10pt;
                                   outline: none; }
        QTreeWidget::item, QListWidget::item { padding: 5px 4px; border-radius: 6px; }
        QTreeWidget::item:selected, QListWidget::item:selected { background: @accent_soft; color: @text; }
        QTreeWidget::item:hover, QListWidget::item:hover { background: @hover; }
        QHeaderView::section { background: transparent; }
        QPushButton { color: @text2; background: transparent; border: none; border-radius: 6px;
                      padding: 5px 4px; font-weight: 600; }
        QPushButton:hover { color: @text; }
        QPushButton:checked { background: @surface; color: @text; border: 1px solid @line; }
        QLabel { color: @text2; padding: 12px; }
        QLineEdit { background: @field; color: @text; border: 1px solid @line2;
                    border-radius: 8px; padding: 6px 9px; font-size: 10pt; }
        QLineEdit:focus { border: 1px solid @accent; }
        #segments { background: @hover; border-radius: 8px; }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(300)
        style.sheet(self, self.STYLE)
        segments = QWidget()                     # 分頁做成「分段控制」：灰底膠囊，選中的那段是白色
        segments.setObjectName("segments")
        tabs = QHBoxLayout(segments)
        tabs.setContentsMargins(3, 3, 3, 3)
        tabs.setSpacing(2)
        self.segments = segments
        self.tabs: list[QPushButton] = []
        for i, name in enumerate((tr("目錄"), tr("書籤"), tr("筆記"), tr("錯題"), tr("搜尋"))):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=i: self.show_tab(i))
            tabs.addWidget(b)
            self.tabs.append(b)

        self.toc = QTreeWidget()
        self.toc.setHeaderHidden(True)
        self.toc.setColumnCount(2)
        self.toc.setIndentation(14)
        header = self.toc.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)        # 標題吃掉剩下的寬度
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)  # 頁碼靠右
        self.toc.itemActivated.connect(self._toc_activated)
        self.toc.itemClicked.connect(self._toc_activated)
        self.marks = self._list()
        self.notes = self._list()
        self.snips = self._list()
        self.snips.setIconSize(QSize(250, 110))
        self.snips.setSpacing(4)
        self.snips.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.snips.customContextMenuRequested.connect(self._snip_menu)
        self.empty_snips = self._hint(tr("錯題本是空的。用 Ctrl+Shift+S 截圖題目，會自動收進這裡，點一下就回到那一頁。"))
        self.hits = self._list()
        self.hits.setWordWrap(True)
        self.empty_toc = self._hint(tr("這本書沒有內建目錄。"))
        self.empty_marks = self._hint(tr("還沒有書籤。按工具列的 ☆ 或 Ctrl+D 把目前頁加入書籤。"))
        self.empty_notes = self._hint(tr("還沒有便利貼或文字方塊。按 N 在滑鼠的位置新增便利貼。"))

        self.query = QLineEdit()
        self.query.setPlaceholderText(tr("搜尋內文與自己的筆記"))
        self.query.setClearButtonEnabled(True)
        self.status = self._hint("")
        self.status.setStyleSheet("padding: 4px 2px;")
        self.search_page = QWidget()
        sl = QVBoxLayout(self.search_page)
        sl.setContentsMargins(0, 10, 8, 0)
        sl.setSpacing(4)
        sl.addWidget(self.query)
        sl.addWidget(self.status)
        sl.addWidget(self.hits, 1)
        self._search_timer = QTimer(self, singleShot=True, interval=SEARCH_DELAY_MS)
        self._search_timer.timeout.connect(self._auto_search)
        self.query.textChanged.connect(self._query_changed)
        self.query.returnPressed.connect(self._search_now)

        self.stack = QStackedWidget()
        for w in (self.toc, self.empty_toc, self.marks, self.empty_marks, self.notes, self.empty_notes,
                  self.snips, self.empty_snips,
                  self.search_page):
            self.stack.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 12, 10, 10)
        lay.addWidget(segments)
        lay.addWidget(self.stack, 1)
        self.tab = TOC
        self.show_tab(TOC)

    def _list(self) -> QListWidget:
        w = QListWidget()
        w.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        w.itemClicked.connect(lambda it: self.pageChosen.emit(it.data(_KEY)))
        return w

    @staticmethod
    def _hint(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setAlignment(Qt.AlignmentFlag.AlignTop)
        return lab

    # ---- 分頁 -----------------------------------------------------------
    def show_tab(self, i: int) -> None:
        changed, self.tab = i != self.tab, i
        for k, b in enumerate(self.tabs):
            b.setChecked(k == i)
        if changed:
            self.tabChanged.emit(i)
        self._show_content()

    def _show_content(self) -> None:
        self.stack.setCurrentWidget({
            TOC: self.toc if self.toc.topLevelItemCount() else self.empty_toc,
            MARKS: self.marks if self.marks.count() else self.empty_marks,
            NOTES: self.notes if self.notes.count() else self.empty_notes,
            SNIPS: self.snips if self.snips.count() else self.empty_snips,
            SEARCH: self.search_page}[self.tab])

    def set_toc(self, toc: list, nums: PageNumbers) -> None:
        """toc：[[層級, 標題, 第幾頁(1 起算，可能是 -1)], ...]"""
        self.toc.clear()
        parents: list[QTreeWidgetItem] = []
        for entry in toc:
            level, title, page = entry[0], entry[1], entry[2]
            index = page - 1 if page and page > 0 else -1
            item = QTreeWidgetItem([title, nums.label(index) if index >= 0 else ""])
            item.setData(0, _KEY, f"p{index}" if index >= 0 else None)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setToolTip(0, title)
            parents = parents[: max(0, level - 1)]
            if parents:
                parents[-1].addChild(item)
            else:
                self.toc.addTopLevelItem(item)
            parents.append(item)
        self.toc.expandToDepth(0)
        self._show_content()

    @staticmethod
    def _fill(widget: QListWidget, rows: list[tuple[str, str]]) -> None:
        """整個換掉內容，但保留捲動位置（加一張便利貼時清單不會跳回最上面）。"""
        bar = widget.verticalScrollBar()
        pos = bar.value()
        widget.clear()
        for key, text in rows:
            it = QListWidgetItem(text)
            it.setData(_KEY, key)
            it.setToolTip(text)
            widget.addItem(it)
        bar.setValue(pos)

    def set_bookmarks(self, marks: list[tuple[str, str]]) -> None:
        self._fill(self.marks, [(key, f"🔖  {title}") for key, title in marks])
        self._show_content()

    def set_notes(self, notes: list[tuple[str, str]]) -> None:
        """[(page_key, 顯示文字)]，依頁序。"""
        self._fill(self.notes, notes)
        self._show_content()

    def set_snips(self, rows: list[tuple[str, str, str, QIcon]]) -> None:
        """[(截圖 id, page_key, 文字, 縮圖)]"""
        bar = self.snips.verticalScrollBar()
        pos = bar.value()
        self.snips.clear()
        for snip_id, key, text, icon in rows:
            it = QListWidgetItem(icon, text)
            it.setData(_KEY, key)
            it.setData(_SNIP, snip_id)
            self.snips.addItem(it)
        bar.setValue(pos)
        self._show_content()

    def _snip_menu(self, pos) -> None:
        item = self.snips.itemAt(pos)
        if item is None:
            return
        menu, snip_id = QMenu(self), item.data(_SNIP)
        for action, name in (("copy", tr("複製圖片")), ("done", tr("標記／取消「已複習」")), ("delete", tr("從錯題本刪除"))):
            menu.addAction(name).triggered.connect(
                lambda _=False, a=action: self.snipAction.emit(a, snip_id))
        menu.exec(self.snips.viewport().mapToGlobal(pos))

    def _toc_activated(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        key = item.data(0, _KEY)
        if key:
            self.pageChosen.emit(key)

    # ---- 搜尋 -----------------------------------------------------------
    def focus_search(self) -> None:
        self.show_tab(SEARCH)
        self.query.setFocus()
        self.query.selectAll()

    def _query_changed(self, text: str) -> None:
        if text.strip():
            self._search_timer.start()
        else:
            self._search_now()

    def _auto_search(self) -> None:
        if len(self.query.text().strip()) >= MIN_AUTO_CHARS:
            self._search_now()

    def _search_now(self) -> None:
        self._search_timer.stop()
        self.clear_hits()
        self.searchRequested.emit(self.query.text().strip())

    def reset_search(self) -> None:
        """換書：清掉搜尋字與結果，不發訊號。"""
        self._search_timer.stop()
        self.query.blockSignals(True)
        self.query.clear()
        self.query.blockSignals(False)
        self.clear_hits()

    def clear_hits(self) -> None:
        self.hits.clear()
        self.status.setText("")

    def add_hit(self, page_key: str, text: str, kind: str = "") -> None:
        it = QListWidgetItem(text)
        it.setData(_KEY, page_key)
        it.setData(_KIND, kind)
        self.hits.addItem(it)

    def remove_hits(self, page_key: str, kind: str) -> None:
        """拿掉某頁某一類的結果（手寫重新認過）。"""
        for i in reversed(range(self.hits.count())):
            it = self.hits.item(i)
            if it.data(_KEY) == page_key and it.data(_KIND) == kind:
                self.hits.takeItem(i)

    def search_for(self, text: str) -> None:
        """從別的地方（在此頁搜尋）改成搜尋整本書：帶字過來、立刻找。"""
        self.show_tab(SEARCH)
        self.query.blockSignals(True)
        self.query.setText(text)
        self.query.blockSignals(False)
        self.query.setFocus()
        self._search_now()

    # ---- 事件 -----------------------------------------------------------
    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape:
            self.escaped.emit()
        ev.accept()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), style.c("surface2"))
        p.setPen(QPen(style.c("line"), 1))
        p.drawLine(QPointF(self.width() - 0.5, 0), QPointF(self.width() - 0.5, self.height()))
