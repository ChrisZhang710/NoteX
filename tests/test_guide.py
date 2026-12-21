"""使用說明書：打包的 PDF 完整、第一次啟動放上書櫃、移除後不再自己回來、設定視窗能打開。"""

import sys
import time
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtWidgets import QApplication

from notex import guide


def _wait(cond, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_guide_pdf_is_complete(lang):
    """tools/build_guide.py 產生的說明書：有封面、九個章節的目錄（書籤）、標題與作者。"""
    path = guide.guide_path(lang)
    assert path is not None and path.name == f"guide_{lang}.pdf"
    doc = pymupdf.open(path)
    try:
        assert doc.page_count == 10
        toc = doc.get_toc()
        assert len(toc) == 9 and [t[2] for t in toc] == list(range(2, 11))
        assert doc.metadata["author"] == "Chris Zhang" and "NoteX" in doc.metadata["title"]
        assert len(doc[0].get_images()) >= 1    # 封面的圖
        assert doc[4].get_text().strip()          # 內文是真的文字（選得到、翻譯得到），不是整頁圖片
    finally:
        doc.close()


def test_guide_falls_back_to_chinese():
    assert guide.guide_path("fr").name == "guide_zh_TW.pdf"


@pytest.fixture(scope="module")
def sample_pdf(tmp_path_factory):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from make_sample_pdf import build

    return build(tmp_path_factory.mktemp("pdf") / "工程數學.pdf", pages=12)


def _movable(folder):
    try:
        folder.rename(folder.with_name(folder.name + "_t"))
        folder.with_name(folder.name + "_t").rename(folder)
        return True
    except OSError:
        return False


@pytest.fixture
def win(tmp_path):
    from notex.app import MainWindow
    from notex.core.library import Library

    w = MainWindow(Library(tmp_path / "lib"))
    w.show()
    yield w
    w.close()


def test_first_run_adds_and_opens_guide_once(win):
    lib = win.library
    assert guide.first_run(win)
    assert _wait(lambda: win.reader.book is not None), "書櫃是空的：說明書匯入後要直接打開"
    book = win.reader.book
    assert "NoteX" in book.title and book.page_count == 10
    # 第二次啟動不會再放一次
    win.reader.close_book()
    assert not guide.first_run(win)
    assert len(lib.books()) == 1
    # 使用者移除之後也不會自己跑回來（先等渲染行程把檔案關掉：Windows 上開著的檔案搬不動）
    assert _wait(lambda: _movable(book.folder), 15)
    lib.delete(book.id)
    assert not guide.first_run(win)
    QApplication.processEvents()
    assert lib.books() == []
    # 設定視窗的「使用說明」會重新匯入並打開
    win.open_guide()
    assert _wait(lambda: win.reader.book is not None)
    assert len(lib.books()) == 1


def test_first_run_with_books_only_adds(win, sample_pdf):
    """已經有書（升級安裝）：說明書只放上書櫃，不打斷使用者。"""
    lib = win.library
    lib.add_file(sample_pdf)
    assert guide.first_run(win)
    assert _wait(lambda: len([b for b in lib.books() if b.status == "ready"]) == 1)
    QApplication.processEvents()
    assert win.reader.book is None
    assert any("NoteX" in b.title for b in lib.books())


def test_guide_opens_while_another_book_is_open(win, sample_pdf):
    """看別本書時按「使用說明」：先關掉那本（存好進度），再開說明書。"""
    lib = win.library
    other = lib.add_file(sample_pdf)
    lib.finish_import(other.id, 12, "別本", "")
    assert win._show_reader(other.id)
    win.open_guide()
    assert _wait(lambda: win.reader.book is not None and "NoteX" in win.reader.book.title)


def test_settings_has_guide_button(win):
    from notex.ui.settings import SettingsDialog

    dlg = SettingsDialog(win)
    try:
        assert not dlg.btn_guide.isHidden()
        dlg.btn_guide.click()
        assert _wait(lambda: win.reader.book is not None)
    finally:
        dlg.deleteLater()
    lonely = SettingsDialog(None)   # 沒有主視窗（例如單獨測試設定視窗）就不顯示
    assert lonely.btn_guide.isHidden()
    lonely.deleteLater()
