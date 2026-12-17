"""打包檔：匯出再匯入內容一致；壞的或動過手腳的檔案不會寫到書庫外面，也不留下殘骸。"""

import json
import zipfile

import pytest

from notex.core.annotations import AnnotationStore, Note, Stroke
from notex.core.bundle import export_bundle, import_bundle
from notex.core.library import DuplicateBookError, Library, LibraryError
from notex.core.snips import SnipStore


@pytest.fixture
def packed(tmp_path):
    """(打包檔, 來源書庫, 書)：有筆跡、便利貼、截圖。"""
    src = Library(tmp_path / "a")
    pdf = tmp_path / "電路學.pdf"
    pdf.write_bytes(b"%PDF fake content")
    book = src.add_file(pdf)
    src.finish_import(book.id, 5)
    store = AnnotationStore(src, book.id)
    store.add_stroke(Stroke.new("p1", "pen", "#112233", 1.5, [(1, 2), (3, 4)]))
    store.save_note(Note.new("p2", "sticky", 5, 6, "筆記 $x$"))
    SnipStore(src, book.id).add("p1", "第 2 頁", b"png-bytes")
    out = tmp_path / "電路學.notex"
    export_bundle(src, book.id, out)
    yield out, src, src.get(book.id)
    src.close()


def rewrite(path, out, edit=None, extra=None, drop=()):
    """改寫打包檔：edit(data) 改資料，extra 加檔案。"""
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(out, "w") as w:
        for name in z.namelist():
            if name in drop:
                continue
            raw = z.read(name)
            if name == "notex-data.json" and edit:
                data = json.loads(raw)
                edit(data)
                raw = json.dumps(data).encode()
            w.writestr(name, raw)
        for name, raw in (extra or {}).items():
            w.writestr(name, raw)
    return out


def assert_clean(lib):
    assert lib.books() == [] and list((lib.root / "books").iterdir()) == []
    assert not list(lib.root.glob("_unpack_*"))


def test_round_trip(packed, tmp_path):
    out, src, book = packed
    assert "source_path" in json.loads(zipfile.ZipFile(out).read("notex-data.json"))["books"][0]
    assert json.loads(zipfile.ZipFile(out).read("notex-data.json"))["books"][0]["source_path"] == ""
    dst = Library(tmp_path / "b")
    got = import_bundle(dst, out)
    assert got.title == book.title and got.file_path.read_bytes() == b"%PDF fake content"
    assert AnnotationStore(dst, got.id).strokes("p1")[0].points == [(1, 2), (3, 4)]
    assert AnnotationStore(dst, got.id).notes("p2")[0].body == "筆記 $x$"
    assert SnipStore(dst, got.id).snips()[0].path.read_bytes() == b"png-bytes"
    with pytest.raises(DuplicateBookError):
        import_bundle(dst, out)
    assert len(dst.books()) == 1 and not list(dst.root.glob("_unpack_*"))
    assert not (tmp_path / "電路學.notex.part").exists()
    dst.close()


@pytest.mark.parametrize("edit", [
    lambda d: d["books"][0].update(id="../../evil"),
    lambda d: d["books"][0].update(file_name="../../../secret.txt"),
    lambda d: d["snips"][0].update(id="../../../evil"),
    lambda d: d["books"][0].update(sha1="0" * 40),
    lambda d: d.pop("books"),
    lambda d: d["strokes"].append({"不存在的欄": 1, "id": "x"}),
])
def test_tampered_data_is_refused(packed, tmp_path, edit):
    bad = rewrite(packed[0], tmp_path / "bad.notex", edit)
    dst = Library(tmp_path / "b")
    with pytest.raises(Exception):  # noqa: B017 - 種類不重要，重要的是下面沒有留下東西
        import_bundle(dst, bad)
    assert_clean(dst)
    dst.close()


def test_unexpected_files_are_ignored(packed, tmp_path):
    bad = rewrite(packed[0], tmp_path / "x.notex", extra={"../evil.txt": b"x", "run.exe": b"x", "snips/../../y.png": b"x"})
    dst = Library(tmp_path / "b")
    book = import_bundle(dst, bad)
    assert sorted(f.name for f in book.folder.rglob("*") if f.is_file() and f.suffix != ".png") == ["original.pdf"]
    assert not (tmp_path / "evil.txt").exists() and not (dst.root / "y.png").exists()
    dst.close()


def test_rows_cannot_attach_to_other_books(packed, tmp_path):
    dst = Library(tmp_path / "b")
    other = tmp_path / "別本.pdf"
    other.write_bytes(b"%PDF other")
    victim = dst.add_file(other)
    bad = rewrite(packed[0], tmp_path / "bad.notex", lambda d: d["notes"][0].update(book_id=victim.id))
    import_bundle(dst, bad)
    assert AnnotationStore(dst, victim.id).notes() == []
    dst.close()


@pytest.mark.parametrize("content", [b"not a zip", b""])
def test_not_a_bundle(tmp_path, content):
    f = tmp_path / "x.notex"
    f.write_bytes(content)
    dst = Library(tmp_path / "b")
    with pytest.raises(LibraryError):
        import_bundle(dst, f)
    assert_clean(dst)
    dst.close()


def test_missing_original(packed, tmp_path):
    bad = rewrite(packed[0], tmp_path / "bad.notex", drop=("original.pdf",))
    dst = Library(tmp_path / "b")
    with pytest.raises(LibraryError, match="原檔"):
        import_bundle(dst, bad)
    assert_clean(dst)
    dst.close()


def test_importer_accepts_bundle(packed, tmp_path):
    import time

    from PySide6.QtWidgets import QApplication

    from notex.core.importer import BookImporter

    dst = Library(tmp_path / "b")
    imp = BookImporter(dst, None)  # 打包檔不需要渲染行程
    done, failed = [], []
    imp.finished.connect(done.append)
    imp.failed.connect(lambda p, m: failed.append(m))
    assert imp.import_files([packed[0]], shelf="大二下") == 1
    end = time.time() + 10
    while not done and not failed and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    imp.shutdown()
    assert not failed and dst.get(done[0]).shelf == "大二下"
    dst.close()
