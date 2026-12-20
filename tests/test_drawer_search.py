"""抽屜的筆記清單與整本書搜尋（無視窗）。"""

import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from notex.core.annotations import AddStroke, DeleteStrokes, Note, SaveNote, Stroke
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


# ---- 手寫（手寫索引換成假的辨識）-------------------------------------------------------
def fake_ink(monkeypatch, mapping):
    """打開手寫索引（前瞻功能開著）、換掉辨識：每頁回 mapping 裡的詞。回傳每次送去認的頁。"""
    from notex.ui import ink_index

    monkeypatch.setattr(ink_index, "ENABLED", True)
    monkeypatch.setattr(ink_index, "enabled", lambda: True)
    calls = []

    def fake(jobs):
        calls.append(sorted(jobs))
        return {k: mapping.get(k, []) for k in jobs}

    monkeypatch.setattr(ink_index, "_recognize", fake)
    return calls


def write(reader, key, points=((50, 60), (150, 80))):
    s = Stroke.new(key, "pen", "#1A3C8B", 1.5, points)
    reader.annot.undo.push(AddStroke(s))
    return s


def test_search_finds_handwriting_and_follows_erasing(reader, monkeypatch):
    calls = fake_ink(monkeypatch, {"p3": [{"t": ["拉式轉換", "拉氏轉換"], "b": [50, 60, 150, 80], "l": 0}]})
    s = write(reader, "p3")
    write(reader, "p4")  # 認不出字的頁
    hits = search(reader, "拉氏")
    assert wait_until(lambda: any("✍" in reader.drawer.hits.item(i).text()
                                  for i in range(reader.drawer.hits.count())))
    hits = [(reader.drawer.hits.item(i).data(Qt.ItemDataRole.UserRole), reader.drawer.hits.item(i).text())
            for i in range(reader.drawer.hits.count())]
    assert [k for k, t in hits if "✍" in t] == ["p3"] and "拉氏轉換" in dict(hits)["p3"]
    assert calls == [["p3", "p4"]]
    assert [50, 60, 150, 80] in reader.search_rects(reader.index_of("p3"))
    assert wait_until(lambda: "辨識" not in reader.drawer.status.text())
    # 認過的存在書庫：關掉再開不用重認
    assert reader.library.ink_texts(reader.book.id)["p3"][1][0]["t"][1] == "拉氏轉換"
    # 擦掉：手寫結果跟著消失
    reader.annot.undo.push(DeleteStrokes([s]))
    reader.annot.ink_index.flush()
    assert wait_until(lambda: not any("✍" in reader.drawer.hits.item(i).text()
                                      for i in range(reader.drawer.hits.count())))
    assert "p3" not in reader.found_ink and "p3" not in reader.library.ink_texts(reader.book.id)


def test_index_skips_pages_already_recognized(reader, monkeypatch):
    calls = fake_ink(monkeypatch, {"p2": [{"t": ["筆記"], "b": [50, 60, 150, 80], "l": 0}]})
    write(reader, "p2")
    index = reader.annot.ink_index
    index.flush()
    assert wait_until(lambda: not index.busy())
    assert calls == [["p2"]]
    book = reader.book
    reader.close_book()
    assert reader.open_book(reader.library.get(book.id))
    index = reader.annot.ink_index
    assert index.words("p2")[0]["t"] == ["筆記"]
    index.flush()
    assert wait_until(lambda: not index.busy())
    assert calls == [["p2"]]  # 筆跡沒變：不重認


def test_no_recognizer_says_so(reader, monkeypatch):
    from notex.ui import ink_index

    fake_ink(monkeypatch, {})
    monkeypatch.setattr(ink_index, "_recognize", lambda jobs: None)
    write(reader, "p3")
    search(reader, "絕對沒有的字串")
    assert wait_until(lambda: "沒有手寫辨識" in reader.drawer.status.text())


# ---- 在此頁搜尋 ----------------------------------------------------------------------
def test_find_on_page_counts_text_ink_and_textboxes(reader, monkeypatch):
    from notex.ui.find_bar import order

    fake_ink(monkeypatch, {"p1": [{"t": ["初值定理"], "b": [300, 500, 400, 520], "l": 0}]})
    hits = search(reader, "初值定理")
    key = hits[0][0]
    reader.toggle_drawer()  # 收起：全書的標記清掉
    reader.go_to(reader.index_of(key))
    write(reader, key, ((300, 500), (400, 520)))
    reader.annot.undo.push(SaveNote(Note.new(key, "textbox", 60, 700, "複習初值定理")))
    fake_ink(monkeypatch, {key: [{"t": ["初值定理"], "b": [300, 500, 400, 520], "l": 0}]})
    QTest.keySequence(reader.views.currentWidget(), "Ctrl+F")
    bar = reader.finder.bar
    assert bar.isVisible() and bar.edit.hasFocus()
    bar.edit.setText("初值定理")
    bar.flush()
    assert wait_until(lambda: reader.finder._parts.get("pdf") and not reader.finder.pending
                      and len(reader.finder.hits) >= 3)
    finder = reader.finder
    n = len(finder.hits)
    assert bar.count.text() == f"1/{n}"
    assert [300, 500, 400, 520] in finder.hits
    assert finder.hits == sorted(finder.hits, key=order)  # 由上而下（同一行由左而右）
    first = finder.current_rect(key)
    assert reader.search_current(reader.page) == first and first in reader.search_rects(reader.page)
    QTest.keyClick(bar.edit, Qt.Key.Key_Return)
    assert finder.current == 1 and bar.count.text() == f"2/{n}"
    QTest.keyClick(bar.edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(bar.edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert finder.current == n - 1  # 繞回最後一個
    # 換到沒有這個字的頁：同一個字重找
    reader.go_to(reader.index_of("p19"))
    assert wait_until(lambda: bar.count.text() == "這頁沒有")
    # 再按一次 Ctrl+F：改找整本書
    QTest.keySequence(bar.edit, "Ctrl+F")
    assert not bar.isVisible() and reader.drawer.isVisible() and reader.drawer.query.text() == "初值定理"
    assert wait_until(lambda: reader.drawer.status.text().startswith("找到"))


def test_find_bar_escape_clears_marks(reader):
    reader.finder.open()
    bar = reader.finder.bar
    bar.edit.setText("的")
    bar.flush()
    assert wait_until(lambda: reader.finder.hits)
    QTest.keyClick(bar.edit, Qt.Key.Key_Escape)
    assert not bar.isVisible() and not reader.finder.hits and reader.search_rects(reader.page) == []
    reader.finder.open()  # 再打開：字還在、馬上再找
    assert bar.edit.text() == "的" and wait_until(lambda: reader.finder.hits)
    reader.close_book()
    assert not bar.isVisible()


def test_handwriting_is_off_until_turned_on_in_settings(reader, monkeypatch):
    """前瞻功能預設關：不認、不搜手寫；設定裡打開就開始在背景認（之前寫的也認），關掉就拿掉手寫結果。"""
    from notex import prefs
    from notex.ui import ink_index

    monkeypatch.setattr(ink_index, "ENABLED", True)
    calls = []
    monkeypatch.setattr(ink_index, "_recognize",
                        lambda jobs: calls.append(sorted(jobs)) or {k: [{"t": ["拉氏"], "b": [50, 60, 150, 80], "l": 0}]
                                                                    for k in jobs})
    monkeypatch.setattr(prefs, "set", lambda key, value: prefs._load().__setitem__(key, value))  # 不寫檔
    assert ink_index.enabled() is False                      # 預設關
    write(reader, "p3")
    index = reader.annot.ink_index
    index.flush()
    assert not index.busy() and not index.dirty
    search(reader, "拉氏")
    for _ in range(30):
        QApplication.processEvents()
        time.sleep(0.01)
    assert calls == [] and not reader.found_ink
    reader.go_to(reader.index_of("p3"))
    reader.finder.open()
    reader.finder.bar.edit.setText("拉氏")
    reader.finder.bar.flush()
    assert not reader.finder._parts["ink"]
    try:
        ink_index.set_enabled(True)                          # 設定 → 前瞻功能 打開
        assert wait_until(lambda: calls == [["p3"]])
        assert wait_until(lambda: [50, 60, 150, 80] in reader.finder.hits)
        reader.open_search()
        reader.drawer.search_for("拉氏")
        assert wait_until(lambda: "p3" in reader.found_ink)
        ink_index.set_enabled(False)                         # 關掉：手寫結果拿掉
        assert not reader.found_ink and [50, 60, 150, 80] not in reader.finder.hits
        assert not any("✍" in reader.drawer.hits.item(i).text() for i in range(reader.drawer.hits.count()))
    finally:
        prefs._load()[ink_index.PREF] = False

