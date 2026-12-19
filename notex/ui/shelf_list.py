"""書櫃的清單檢視：一本一列，點欄位標題排序。書很多、用書名找比較快時用。訊號與 ShelfView 相同。"""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem

from ..core.library import Book, display_shelf
from ..i18n import tr
from . import style

_ID = Qt.ItemDataRole.UserRole
_SORT = Qt.ItemDataRole.UserRole + 1
COLUMNS = (tr("書名"), tr("作者"), tr("書架"), tr("進度"), tr("最近閱讀"))


class _Row(QTreeWidgetItem):
    def __lt__(self, other) -> bool:
        col = self.treeWidget().sortColumn()
        return self.data(col, _SORT) < other.data(col, _SORT)


class ShelfList(QTreeWidget):
    openRequested = Signal(str)
    contextRequested = Signal(str, QPointF)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(len(COLUMNS))
        self.setHeaderLabels(COLUMNS)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setSortingEnabled(True)
        self.sortByColumn(4, Qt.SortOrder.DescendingOrder)
        style.sheet(self, "QTreeWidget { background: @bg; alternate-background-color: @surface2; color: @text;"
                          " border: none; border-radius: 0; font-size: 10.5pt; outline: none; }"
                          " QTreeWidget::item { padding: 8px 4px; }"
                          "QTreeWidget::item:selected { background: @accent_soft; color: @text; }"
                          "QHeaderView::section { background: @bg; color: @text2; border: none;"
                          " border-bottom: 1px solid @line; padding: 6px 14px 6px 6px; font-weight: 600; }")
        self.empty_hint = ""
        header = self.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setStretchLastSection(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.itemActivated.connect(lambda it, _c: self.openRequested.emit(it.data(0, _ID)))
        self.customContextMenuRequested.connect(self._menu)

    def set_books(self, books: list[Book]) -> None:
        self.setSortingEnabled(False)  # 一邊加一邊排會很慢，也會加錯列
        self.clear()
        for b in books:
            read = b.last_opened_at or 0.0
            state = {"importing": tr("匯入中…"), "error": tr("無法讀取")}.get(b.status) or f"{round(b.progress * 100)}%"
            cells = [(b.title, b.title.lower()), (b.author, b.author.lower()), (display_shelf(b.shelf), b.shelf),
                     (state, b.progress),
                     (time.strftime("%Y-%m-%d", time.localtime(read)) if read else tr("還沒讀過"), read)]
            row = _Row([text for text, _ in cells])
            row.setData(0, _ID, b.id)
            for i, (_, key) in enumerate(cells):
                row.setData(i, _SORT, key)
            self.addTopLevelItem(row)
        self.setSortingEnabled(True)

    def paintEvent(self, ev) -> None:
        super().paintEvent(ev)
        if self.topLevelItemCount() == 0 and self.empty_hint:
            p = QPainter(self.viewport())
            p.setPen(QColor("#7A6A50"))
            p.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.empty_hint)

    def _menu(self, pos) -> None:
        item = self.itemAt(pos)
        if item is not None:
            self.contextRequested.emit(item.data(0, _ID), QPointF(self.viewport().mapToGlobal(pos)))
