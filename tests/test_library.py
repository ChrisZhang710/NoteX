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


def test_upgrade_from_schema_v1(tmp_path, sample_pdf):
    """模擬 M1 建立的書庫（v1，沒有 bookmarks）：打開後自動升級，舊資料還在。"""
    import sqlite3

    lib = Library(tmp_path / "lib")
    book = lib.add_file(sample_pdf)
    lib.close()
    db = sqlite3.connect(tmp_path / "lib" / "library.db")
    db.executescript("DROP TABLE bookmarks; DROP TABLE strokes; DROP TABLE notes; DROP TABLE cells; DROP TABLE settings; PRAGMA user_version=1;")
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
