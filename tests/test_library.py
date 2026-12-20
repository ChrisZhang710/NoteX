"""書庫與匯入測試。"""

import sys
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QImage

from notex.core.library import SCHEMA_VERSION, DuplicateBookError, Library, LibraryError

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def sample_pdf(tmp_path_factory):
    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    return build(tmp_path_factory.mktemp("pdf") / "工程數學.pdf", pages=12)


@pytest.fixture
def lib(tmp_path):
    library = Library(tmp_path / "lib")
    yield library
    library.close()


def test_add_file_copies_and_starts_importing(lib, sample_pdf):
    book = lib.add_file(sample_pdf)
    assert book.title == "工程數學"
    assert book.status == "importing"
    assert book.file_path.read_bytes() == Path(sample_pdf).read_bytes()
    assert book.file_path.name == "original.pdf"
    assert len(book.sha1) == 40


def test_duplicate_rejected_and_no_leftover_folder(lib, sample_pdf):
    first = lib.add_file(sample_pdf)
    with pytest.raises(DuplicateBookError) as err:
        lib.add_file(sample_pdf)
    assert err.value.book.id == first.id
    assert len(list((lib.root / "books").iterdir())) == 1


def test_unsupported_type(lib, tmp_path):
    p = tmp_path / "notes.txt"
    p.write_text("x")
    with pytest.raises(LibraryError):
        lib.add_file(p)


def test_finish_import_creates_pages_and_filters_junk_title(lib, sample_pdf):
    book = lib.add_file(sample_pdf)
    lib.finish_import(book.id, 12, title="Microsoft Word - ch1.docx", author="王小明")
    book = lib.get(book.id)
    assert book.status == "ready" and book.page_count == 12
    assert book.title == "工程數學"  # 亂碼書名不採用
    assert book.author == "王小明"
    assert lib.page_keys(book.id) == [f"p{i}" for i in range(12)]
    lib.finish_import(book.id, 12, title="Advanced Engineering Mathematics")
    assert lib.get(book.id).title == "Advanced Engineering Mathematics"


def test_order_recent_and_reading_position(lib, tmp_path):
    ids = []
    for name in ["甲", "乙", "丙"]:
        p = tmp_path / f"{name}.pdf"
        p.write_bytes(b"%PDF-1.4 " + name.encode())  # 內容不同才不會被當成重複
        ids.append(lib.add_file(p).id)
        time.sleep(0.01)
    assert [b.title for b in lib.books()] == ["丙", "乙", "甲"]
    lib.record_reading(ids[0], "p7", 0.5, zoom=1.5)
    assert [b.title for b in lib.books()] == ["甲", "丙", "乙"]
    first = lib.get(ids[0])
    assert (first.last_page_key, first.progress, first.zoom, first.is_new) == ("p7", 0.5, 1.5, False)
    assert [b.title for b in lib.books(order="title")] == sorted(["甲", "乙", "丙"])


def test_edits_persist_across_reopen(tmp_path, sample_pdf):
    lib = Library(tmp_path / "lib")
    book = lib.add_file(sample_pdf)
    lib.rename(book.id, "  工程數學（上）  ")
    lib.move_to_shelf(book.id, "大二上")
    lib.set_page_offset(book.id, 4)
    lib.cover_changed(book.id, "cloth", {"color": "#2E4A7D"})
    lib.close()
    again = Library(tmp_path / "lib")
    b = again.get(book.id)
    assert (b.title, b.shelf, b.page_offset) == ("工程數學（上）", "大二上", 4)
    assert (b.cover_kind, b.cover_meta, b.cover_rev) == ("cloth", {"color": "#2E4A7D"}, 1)
    assert again.shelves() == ["我的書櫃", "大二上"]
    with pytest.raises(LibraryError):
        again.rename(book.id, "   ")
    again.close()


def test_delete_moves_to_trash(lib, sample_pdf):
    book = lib.add_file(sample_pdf)
    dest = lib.delete(book.id)
    assert not book.folder.exists()
    assert (dest / "original.pdf").exists()
    assert (dest / "title.txt").read_text(encoding="utf-8") == "工程數學"
    assert lib.books() == []
    # 刪掉之後可以重新匯入同一個檔案
    assert lib.add_file(sample_pdf).status == "importing"


def test_bookmarks(lib, sample_pdf):
    book = lib.add_file(sample_pdf)
    lib.finish_import(book.id, 12)
    assert lib.toggle_bookmark(book.id, "p7", "第 3 頁") is True
    assert lib.toggle_bookmark(book.id, "p2", "第 ii 頁") is True
    assert lib.bookmarks(book.id) == [("p2", "第 ii 頁"), ("p7", "第 3 頁")]  # 依頁序
    assert lib.toggle_bookmark(book.id, "p7") is False
    assert lib.bookmarks(book.id) == [("p2", "第 ii 頁")]


def test_upgrade_v7_keeps_notes_and_adds_ink(tmp_path, sample_pdf):
    """v7 → v8：便利貼多一欄手寫（ink），舊的便利貼還在、手寫是空的。"""
    import sqlite3

    from notex.core.annotations import AnnotationStore, Note

    lib = Library(tmp_path / "lib")
    book = lib.add_file(sample_pdf)
    AnnotationStore(lib, book.id).save_note(Note.new("p0", "sticky", 10, 20, "舊的"))
    lib.close()
    db = sqlite3.connect(tmp_path / "lib" / "library.db")
    db.executescript("DROP TABLE ink_text; ALTER TABLE notes DROP COLUMN ink; DROP TABLE ocr_memory; DROP TABLE shelves; "
                     "ALTER TABLE books DROP COLUMN color; PRAGMA user_version=7;")
    db.close()
    lib = Library(tmp_path / "lib")
    store = AnnotationStore(lib, book.id)
    old, = store.notes("p0")
    assert old.body == "舊的" and old.ink == ""
    old.ink = '{"s":[{"c":"#000","w":1.8,"p":[[1,2],[3,4]]}]}'
    store.save_note(old)
    assert store.notes("p0")[0].ink == old.ink
    lib.close()


def test_upgrade_from_schema_v1(tmp_path, sample_pdf):
    """模擬 M1 建立的書庫（v1，沒有 bookmarks）：打開後自動升級，舊資料還在。"""
    import sqlite3

    lib = Library(tmp_path / "lib")
    book = lib.add_file(sample_pdf)
    lib.close()
    db = sqlite3.connect(tmp_path / "lib" / "library.db")
    db.executescript("DROP TABLE ink_text; DROP TABLE bookmarks; DROP TABLE strokes; DROP TABLE notes; DROP TABLE cells; DROP TABLE settings; DROP TABLE snips; "
                     "DROP TABLE ocr_memory; DROP TABLE shelves; ALTER TABLE books DROP COLUMN color; "
                     "ALTER TABLE pages DROP COLUMN ext_right; ALTER TABLE pages DROP COLUMN ext_bottom; PRAGMA user_version=1;")
    db.close()
    lib = Library(tmp_path / "lib")
    assert lib.get(book.id).title == "工程數學"
    assert lib.toggle_bookmark(book.id, "p0") is True
    lib.close()
    db = sqlite3.connect(tmp_path / "lib" / "library.db")
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    db.close()


def test_newer_schema_refused(tmp_path):
    import sqlite3

    Library(tmp_path / "lib").close()
    db = sqlite3.connect(tmp_path / "lib" / "library.db")
    db.execute("PRAGMA user_version=99")
    db.close()
    with pytest.raises(LibraryError):
        Library(tmp_path / "lib")


def test_concurrent_access(lib, tmp_path):
    """匯入執行緒寫入時，主執行緒同時讀取不會出錯。"""
    errors = []

    def writer():
        try:
            for i in range(20):
                p = tmp_path / f"b{i}.pdf"
                p.write_bytes(b"%PDF " + str(i).encode())
                lib.add_file(p)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    t = threading.Thread(target=writer)
    t.start()
    while t.is_alive():
        lib.books()
    t.join()
    assert not errors and len(lib.books()) == 20


def test_importer_end_to_end(tmp_path, sample_pdf):
    from notex.core.importer import COVER_HEIGHT_PX, BookImporter
    from notex.render.client import RenderClient

    app = QCoreApplication.instance() or QCoreApplication([])
    lib = Library(tmp_path / "lib")
    client = RenderClient()
    importer = BookImporter(lib, client)
    events = []
    importer.started.connect(lambda i: events.append(("started", i)))
    importer.finished.connect(lambda i: events.append(("finished", i)))
    importer.failed.connect(lambda p, m: events.append(("failed", m)))
    bad = tmp_path / "壞掉.pdf"
    bad.write_bytes(b"not a pdf at all")
    assert importer.import_files([sample_pdf, sample_pdf, bad, tmp_path / "x.txt"]) == 3
    deadline = time.time() + 60
    # 共 5 個事件：started+finished（好檔）、failed（重複）、started+failed（壞檔）。
    # 忙碌旗標在背景執行緒先歸零，signal 要等主執行緒處理，所以要等事件數到齊而不是只看 is_busy。
    while len(events) < 5 and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)
    try:
        kinds = [e[0] for e in events]
        assert kinds.count("finished") == 1, events
        assert kinds.count("failed") == 2, events  # 一個重複、一個壞檔
        book = next(b for b in lib.books() if b.status == "ready")
        assert book.page_count == 12
        cover = QImage(str(book.cover_path))
        assert cover.height() == COVER_HEIGHT_PX and 0.6 < cover.width() / cover.height() < 0.8
        broken = next(b for b in lib.books() if b.title == "壞掉")
        assert broken.status == "error" and broken.error
    finally:
        importer.shutdown()
        client.shutdown()
        lib.close()


def test_insert_and_delete_grid_pages(tmp_path):
    from notex.core.library import LibraryError

    lib = Library(tmp_path / "lib")
    p = tmp_path / "b.pdf"
    p.write_bytes(b"%PDF x")
    book = lib.add_file(p)
    lib.finish_import(book.id, 3)
    g1 = lib.insert_page(book.id, "p0")
    g2 = lib.insert_page(book.id, "p0")      # 插在 p0 與 g1 之間
    g3 = lib.insert_page(book.id, "p2")      # 最後一頁後面
    assert [e.key for e in lib.pages(book.id)] == ["p0", g2.key, g1.key, "p1", "p2", g3.key]
    assert lib.pages(book.id)[1].kind == "grid" and lib.pages(book.id)[1].source_page is None
    lib.toggle_bookmark(book.id, g1.key, "方格紙")
    lib.delete_page(book.id, g1.key)
    assert g1.key not in lib.page_keys(book.id)
    assert lib.bookmarks(book.id) == []
    with pytest.raises(LibraryError):
        lib.delete_page(book.id, "p1")
    # 重新匯入（finish_import 再跑一次）不影響插入的頁
    lib.finish_import(book.id, 3)
    assert lib.page_keys(book.id) == ["p0", g2.key, "p1", "p2", g3.key]
    lib.close()


def test_restore_brings_back_everything(lib, sample_pdf):
    """刪除再還原：劃記（含二進位筆跡）、便利貼、書籤、插入頁、計算紙都要回來。"""
    from notex.core.annotations import AnnotationStore, Note, Stroke
    from notex.core.cells import CellStore

    book = lib.add_file(sample_pdf)
    lib.finish_import(book.id, 12)
    lib.toggle_bookmark(book.id, "p2", "第 ii 頁")
    grid = lib.insert_page(book.id, "p3")
    store = AnnotationStore(lib, book.id)
    stroke = Stroke.new("p1", "pen", "#1A3C8B", 1.2, [(10.5, 20.25), (30.0, 40.0)])
    store.add_stroke(stroke)
    store.save_note(Note.new("p1", "sticky", 5, 6, "標題\n$x^2$"))
    CellStore(lib, book.id).add("p1", "python", "1+1")
    before = lib.dump_book(book.id)

    folder = lib.delete(book.id)
    assert [(f, t) for f, t in lib.trashed()] == [(folder, "工程數學")]
    back = lib.restore(folder)
    assert back.id == book.id and (back.folder / "original.pdf").exists()
    assert lib.dump_book(book.id) == before
    assert AnnotationStore(lib, book.id).strokes("p1")[0].points == stroke.points
    assert grid.key in lib.page_keys(book.id)
    assert lib.trashed() == []
    assert not (back.folder / "notex-data.json").exists()


def test_restore_refuses_duplicate_and_keeps_trash(lib, sample_pdf):
    from notex.core.library import DuplicateBookError

    folder = lib.delete(lib.add_file(sample_pdf).id)
    lib.add_file(sample_pdf)
    with pytest.raises(DuplicateBookError):
        lib.restore(folder)
    assert (folder / "original.pdf").exists() and len(lib.trashed()) == 1


def test_restore_failure_puts_files_back(lib, sample_pdf):
    import json
    import sqlite3

    folder = lib.delete(lib.add_file(sample_pdf).id)
    f = folder / "notex-data.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["bookmarks"] = [{"page_key": None, "title": "", "created_at": 0}]
    f.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(sqlite3.IntegrityError):
        lib.restore(folder)
    assert (folder / "original.pdf").exists()
    assert lib.books() == []


def test_restore_covers_every_book_table(lib):
    """新增有 book_id 的資料表時，忘了加進 _BOOK_TABLES 會讓還原漏資料。"""
    names = [r[0] for r in lib._db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    owned = {t for t in names if any(c[1] == "book_id" for c in lib._db.execute(f"PRAGMA table_info({t})"))}
    assert owned == set(lib._BOOK_TABLES)


def _fake_books(lib, tmp_path, titles):
    out = []
    for title in titles:
        p = tmp_path / f"{title}.pdf"
        p.write_bytes(b"%PDF fake " + title.encode())
        out.append(lib.add_file(p))
        time.sleep(0.002)  # 加入時間要分得出先後
    return out


def test_upgrade_v9_keeps_shelves(tmp_path, sample_pdf):
    """v9 → v10：書已經用到的書櫃搬進書櫃表，書都沒有顏色。"""
    import sqlite3

    lib = Library(tmp_path / "lib")
    book = lib.add_file(sample_pdf)
    lib.move_to_shelf(book.id, "大二上")
    lib.close()
    db = sqlite3.connect(tmp_path / "lib" / "library.db")
    db.executescript("DROP TABLE ink_text; DROP TABLE shelves; ALTER TABLE books DROP COLUMN color; PRAGMA user_version=9;")
    db.close()
    lib = Library(tmp_path / "lib")
    assert lib.shelves() == ["我的書櫃", "大二上"] and lib.get(book.id).color == ""
    lib.close()


def test_sort_orders_and_colors(tmp_path):
    lib = Library(tmp_path / "lib")
    b2, b10, ba, bb = _fake_books(lib, tmp_path, ["第2冊", "第10冊", "apple", "Banana"])
    titles = lambda **kw: [b.title for b in lib.books(**kw)]  # noqa: E731
    assert titles(order="title") == ["apple", "Banana", "第2冊", "第10冊"]  # 自然排序、不分大小寫
    assert titles(order="title", descending=True) == ["第10冊", "第2冊", "Banana", "apple"]
    assert titles(order="added") == ["Banana", "apple", "第10冊", "第2冊"]
    assert titles(order="added", descending=False) == ["第2冊", "第10冊", "apple", "Banana"]
    lib.record_reading(b10.id, "p0", 0.1)
    assert titles()[0] == "第10冊"  # 預設：最後開啟的在最前面
    assert titles(descending=False)[-1] == "第10冊"
    lib.set_color(ba.id, "red")
    lib.set_color(b2.id, "blue")
    assert titles(order="title", colors=["red", "blue"]) == ["apple", "第2冊"]
    assert titles(order="title", colors=["green"]) == []
    lib.set_color(ba.id, "")
    assert lib.get(ba.id).color == ""
    with pytest.raises(LibraryError):
        lib.set_color(ba.id, "pink")
    with pytest.raises(LibraryError):
        lib.books(order="size")
    lib.close()


def test_shelf_add_rename_delete(tmp_path):
    lib = Library(tmp_path / "lib")
    (book,) = _fake_books(lib, tmp_path, ["電磁學"])
    assert lib.add_shelf("  生物  ") == "生物"
    lib.add_shelf("數學")
    assert lib.shelves() == ["我的書櫃", "生物", "數學"]  # 空的書櫃也在，照建立先後
    for bad in ("生物", "我的書櫃", "   ", "長" * 41):
        with pytest.raises(LibraryError):
            lib.add_shelf(bad)
    lib.move_to_shelf(book.id, "數學")
    assert lib.shelf_counts() == {"數學": 1}
    assert lib.rename_shelf("數學", "物理") == "物理"
    assert lib.get(book.id).shelf == "物理" and lib.shelves() == ["我的書櫃", "生物", "物理"]
    with pytest.raises(LibraryError):
        lib.rename_shelf("物理", "生物")
    with pytest.raises(LibraryError):
        lib.rename_shelf("我的書櫃", "主書櫃")
    assert lib.delete_shelf("物理") == 1
    assert lib.get(book.id).shelf == "我的書櫃" and lib.shelves() == ["我的書櫃", "生物"]
    with pytest.raises(LibraryError):
        lib.delete_shelf("我的書櫃")
    lib.move_to_shelf(book.id, "化學")  # 右鍵「新書櫃…」：沒有的書櫃順便建起來
    lib.close()
    again = Library(tmp_path / "lib")
    assert again.shelves() == ["我的書櫃", "生物", "化學"]
    again.close()


def test_ink_text_roundtrip_and_upgrade_from_v10(tmp_path, sample_pdf):
    """手寫轉文字的結果存在書庫（每頁一筆，再存會蓋掉）；v10 的書庫打開時自動加表。"""
    import sqlite3

    lib = Library(tmp_path / "lib")
    book = lib.add_file(sample_pdf)
    words = [{"t": ["拉氏", "拉式"], "b": [1, 2, 30, 20], "l": 0}]
    lib.set_ink_text(book.id, "p3", "sig1", words)
    lib.set_ink_text(book.id, "p3", "sig2", words + words)
    lib.set_ink_text(book.id, "g1", "s", [])
    got = lib.ink_texts(book.id)
    assert got["p3"] == ("sig2", words + words) and got["g1"] == ("s", [])
    lib.delete_ink_text(book.id, "g1")
    assert set(lib.ink_texts(book.id)) == {"p3"}
    lib.close()
    db = sqlite3.connect(tmp_path / "lib" / "library.db")
    db.executescript("DROP TABLE ink_text; PRAGMA user_version=10;")
    db.close()
    lib = Library(tmp_path / "lib")
    assert lib.ink_texts(book.id) == {}
    lib.set_ink_text(book.id, "p0", "x", words)
    assert lib.ink_texts(book.id)["p0"][1] == words
    lib.close()

