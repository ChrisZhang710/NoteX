"""使用說明書：打包在 resources/guide 的 PDF（tools/build_guide.py 產生，中英各一本）。

- 第一次啟動時放上書櫃：書櫃是空的（剛安裝）就直接打開，已經有書的話只放上去、跳一個提示。
  之後使用者把它移除，不會再自己跑回來。
- 設定視窗最下面的「使用說明」隨時打開（書櫃上沒有就重新匯入）。

說明書就是一本普通的書：可以在上面寫字、畫重點、選字翻譯，當成練習本。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import QObject, Slot

from .core.library import LibraryError
from .i18n import language, tr
from .paths import resource_dir

SETTING = "guide_added"   # 書庫設定：第一次放上書櫃時的版本號；有值就不再自動放


def guide_path(lang: str | None = None) -> Path | None:
    """目前介面語言的說明書；沒有那個語言就用中文、再沒有就英文。找不到（開發中還沒產生）回 None。"""
    for code in (lang or language(), "zh_TW", "en"):
        p = resource_dir() / "guide" / f"guide_{code}.pdf"
        if p.is_file():
            return p
    return None


def _sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


class GuideOpener(QObject):
    """把說明書匯入書櫃，匯入好了（需要的話）就打開。

    掛在主視窗底下：匯入在背景執行緒完成，finished 訊號要排回主執行緒，所以接到這個 QObject 的方法上。
    """

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self._waiting: str | None = None   # 等哪一本（sha1）匯入好就打開
        win.importer.finished.connect(self._on_imported)

    def add(self, open_it: bool) -> bool:
        """放上書櫃；open_it 就順便打開。找不到說明書檔案回 False。"""
        path = guide_path()
        if path is None:
            return False
        digest = _sha1(path)
        book = self.win.library.find_by_sha1(digest)
        if book is not None and book.status == "ready":
            if open_it:
                self._open(book.id)
            return True
        if open_it:
            self._waiting = digest
        if book is None:   # 匯入中（status importing）就等它好
            self.win.importer.import_files([path])
        return True

    @Slot(str)
    def _on_imported(self, book_id: str) -> None:
        if self._waiting is None:
            return
        try:
            book = self.win.library.get(book_id)
        except LibraryError:
            return
        if book.sha1 == self._waiting:
            self._waiting = None
            self._open(book_id)

    def _open(self, book_id: str) -> None:
        win = self.win
        if win.stack.currentWidget() is win.reader:
            if win.reader.book is not None and win.reader.book.id == book_id:
                return   # 已經開著
            win.reader.close_book()   # 先回書櫃（存檔），再開說明書
        win.open_book(book_id)


def first_run(win, open_it: bool = True) -> bool:
    """啟動時呼叫：還沒放過說明書就放上書櫃。書櫃是空的而且 open_it 就直接打開。回傳這次有沒有放。"""
    from . import __version__
    from .ui.chrome import show_toast

    lib = win.library
    if lib.setting(SETTING):
        return False
    empty = not lib.books()
    if not win.guide.add(open_it and empty):
        return False
    lib.set_setting(SETTING, __version__)
    if not empty:
        show_toast(win.shelf, tr("已把「使用說明」放上書櫃，設定最下面也能打開"), 4000)
    return True
