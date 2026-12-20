"""書櫃的清單檢視：一本一列，點欄位標題排序。書很多、用書名找比較快時用。訊號與 ShelfView 相同。

書名前的小圓點是顏色標籤；一開始照「檢視」選單的排序（最後開啟／書名／加入時間，升降冪）。
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem

from ..core.library import Book, display_shelf, natural_key
from ..i18n import tr
from . import shelf_tags, style

_ID = Qt.ItemDataRole.UserRole
_SORT = Qt.ItemDataRole.UserRole + 1
COLUMNS = (tr("書名"), tr("作者"), tr("書櫃"), tr("進度"), tr("最後開啟"), tr("加入時間"))
ORDER_COLUMN = {"title": 0, "recent": 4, "added": 5}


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
        self._icons = {key: shelf_tags.icon(key, 12) for key in shelf_tags.HEX}
        self._blank = shelf_tags.blank_icon(12)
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

    def set_books(self, books: list[Book], order: str | None = None, descending: bool = True) -> None:
        """books 已照 order 排好；order 給了就把欄位排序對到同一欄（之後使用者可以再點欄位標題）。"""
        self.setSortingEnabled(False)  # 一邊加一邊排會很慢，也會加錯列
        self.clear()
        for b in books:
            read = b.last_opened_at or 0.0
            state = {"importing": tr("匯入中…"), "error": tr("無法讀取")}.get(b.status) or f"{round(b.progress * 100)}%"
            cells = [(b.title, (natural_key(b.title), b.added_at)), (b.author, b.author.lower()), (display_shelf(b.shelf), b.shelf),
                     (state, b.progress),
                     (time.strftime("%Y-%m-%d", time.localtime(read)) if read else tr("還沒讀過"), read or b.added_at),
                     (time.strftime("%Y-%m-%d", time.localtime(b.added_at)), b.added_at)]
            row = _Row([text for text, _ in cells])
            row.setData(0, _ID, b.id)
            row.setIcon(0, self._icons.get(b.color, self._blank))
            if b.color in shelf_tags.HEX:
                row.setToolTip(0, shelf_tags.name(b.color))
            for i, (_, key) in enumerate(cells):
                row.setData(i, _SORT, key)
            self.addTopLevelItem(row)
        self.setSortingEnabled(True)
        if order in ORDER_COLUMN:
            self.sortByColumn(ORDER_COLUMN[order], Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)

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
