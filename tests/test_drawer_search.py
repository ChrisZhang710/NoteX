"""抽屜的筆記清單與整本書搜尋（無視窗）。"""

import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from notex.core.annotations import Note, SaveNote
from notex.core.library import Library

ROOT = Path(__file__).resolve().parents[1]


def wait_until(cond, timeout=20.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture(scope="module")
def client():
    from notex.render.client import RenderClient

    c = RenderClient()
    yield c
    c.shutdown()


@pytest.fixture
def reader(client, tmp_path):
    from notex.ui.reader import ReaderWindow

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    lib = Library(tmp_path / "lib")
    book = lib.add_file(build(tmp_path / "書.pdf", pages=20))
    lib.finish_import(book.id, 20)
    r = ReaderWindow(lib, client)
    r.resize(1100, 800)
    r.show()
    assert r.open_book(lib.get(book.id))
    assert wait_until(lambda: r.page in r.fit_images)
    yield r
    r.shutdown()
    r.close()
    r.deleteLater()
    lib.close()


def search(reader, text):
    reader.open_search()
    reader.drawer.query.setText(text)
    QTest.keyClick(reader.drawer.query, Qt.Key.Key_Return)
    assert wait_until(lambda: reader.drawer.status.text().startswith(("找", "符合")))
    hits = reader.drawer.hits
    return [(hits.item(i).data(Qt.ItemDataRole.UserRole), hits.item(i).text()) for i in range(hits.count())]


def test_search_finds_pages_and_marks_them(reader):
    hits = search(reader, "初值定理")
    assert hits and all("初值定理" in text for _, text in hits)
    assert [k for k, _ in hits] == sorted((k for k, _ in hits), key=lambda k: int(k[1:]))
    reader.drawer.hits.itemClicked.emit(reader.drawer.hits.item(0))
    assert reader.page_key() == hits[0][0]
    assert reader.search_rects(reader.page)
    assert wait_until(lambda: reader.page in reader.fit_images)
    img, scale = reader.fit_images[reader.page]
    assert reader.annot.composite(reader.page, img, scale) is not img
    key = reader._curl_key(reader.page, scale)
    reader.toggle_drawer()  # 收起抽屜：標記消失
    assert not reader.found and reader.annot.composite(reader.page, img, scale) is img
    assert reader._curl_key(reader.page, scale) != key


def test_search_includes_own_notes(reader):
    reader.annot.undo.push(SaveNote(Note.new("p3", "sticky", 50, 60, "獨一無二的筆記 $x$")))
    hits = search(reader, "獨一無二")
    assert [k for k, _ in hits] == ["p3"]


def test_search_nothing_and_new_query_replaces_old(reader):
    assert search(reader, "絕對沒有的字串") == []
    assert "找不到" in reader.drawer.status.text()
    reader._search("的")            # 還沒找完就換字：舊的結果不能混進來
    reader.drawer.clear_hits()
    hits = search(reader, "初值定理")
    assert hits and all("初值定理" in t for _, t in hits)


def test_keys_in_drawer_do_not_reach_reader(reader):
    """搜尋框裡按 Esc 不關書、按上下或 PageDown 不翻頁、打字母不換工具。"""
    reader.open_search()
    q = reader.drawer.query
    for key in (Qt.Key.Key_Down, Qt.Key.Key_PageDown, Qt.Key.Key_P, Qt.Key.Key_Escape):
        QTest.keyClick(q, key)
    QApplication.processEvents()
    assert reader.book is not None and reader.page == 0 and reader.pencil.tool == "hand"
    assert not q.hasFocus()  # Esc 把焦點還給頁面


def test_notes_tab_follows_changes(reader):
    notes = reader.drawer.notes
    assert notes.count() == 0
    b, a = Note.new("p5", "sticky", 50, 60, "後面"), Note.new("p2", "textbox", 50, 60, "前面")
    for n in (b, a):
        reader.annot.undo.push(SaveNote(n))
    assert [notes.item(i).text().split("　")[1] for i in range(2)] == ["前面", "後面"]
    notes.itemClicked.emit(notes.item(1))
    assert reader.page_key() == "p5"
    reader.undo()
    assert notes.count() == 1


def test_close_book_during_search(reader):
    reader.open_search()
    reader.drawer.query.setText("的")
    reader.drawer._search_now()
    reader.close_book()
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.01)
    assert reader.drawer.hits.count() == 0 and not reader.found
