"""劃記儲存與復原重做。"""

import pytest

from notex.core.annotations import (AddStroke, AnnotationStore, DeleteNote, DeleteStrokes, Note, SaveNote,
                                    Stroke, UndoStack)
from notex.core.library import Library


@pytest.fixture
def store(tmp_path):
    lib = Library(tmp_path / "lib")
    p = tmp_path / "b.pdf"
    p.write_bytes(b"%PDF x")
    book = lib.add_file(p)
    lib.finish_import(book.id, 5)
    yield AnnotationStore(lib, book.id)
    lib.close()


def test_stroke_roundtrip_and_revision(store):
    s = Stroke.new("p1", "pen", "#112233", 1.5, [(10, 10), (20, 25.5), (30, 40)])
    assert store.revision("p1") == 0
    store.add_stroke(s)
    assert store.revision("p1") == 1
    got = store.strokes("p1")
    assert len(got) == 1 and got[0].points == [(10.0, 10.0), (20.0, 25.5), (30.0, 40.0)]
    assert got[0].bbox() == pytest.approx((9.25, 9.25, 30.75, 40.75))
    assert store.strokes("p2") == []


def test_stroke_hit_test():
    s = Stroke.new("p0", "pen", "#000000", 2, [(0, 0), (100, 0)])
    assert s.hit(50, 2, 1)
    assert not s.hit(50, 5, 1)
    assert not s.hit(200, 0, 3)
    dot = Stroke.new("p0", "pen", "#000000", 2, [(5, 5)])
    assert dot.hit(6, 5, 1)


def test_undo_redo_strokes(store):
    changes = []
    undo = UndoStack(store, on_change=changes.append)
    a = Stroke.new("p0", "pen", "#000000", 1, [(0, 0), (1, 1)])
    b = Stroke.new("p0", "highlighter", "#FFE14D", 8, [(0, 5), (50, 5)])
    undo.push(AddStroke(a))
    undo.push(AddStroke(b))
    undo.push(DeleteStrokes([a, b]))
    assert store.strokes("p0") == []
    undo.undo()
    assert {s.id for s in store.strokes("p0")} == {a.id, b.id}
    undo.undo()
    assert [s.id for s in store.strokes("p0")] == [a.id]
    undo.redo()
    assert len(store.strokes("p0")) == 2
    undo.push(AddStroke(Stroke.new("p0", "pen", "#000000", 1, [(3, 3)])))
    assert not undo.can_redo()  # 新動作清掉重做
    assert changes and set(changes) == {"p0"}


def test_notes_and_title(store):
    undo = UndoStack(store)
    n = Note.new("p2", "sticky", 100, 200, "$\\frac{1}{s}$ 拉氏轉換\n第二行")
    assert n.title == "frac{1}{s} 拉…"
    undo.push(SaveNote(n))
    edited = Note(**{**n.__dict__, "body": "改過的內容", "pinned": True})
    undo.push(SaveNote(edited, before=n))
    got = store.notes("p2")[0]
    assert got.body == "改過的內容" and got.pinned
    undo.undo()
    assert store.notes("p2")[0].body.startswith("$")
    undo.push(DeleteNote(store.notes("p2")[0]))
    assert store.notes() == []
    undo.undo()
    assert len(store.notes()) == 1
    undo.undo()  # 「修改」那一步已被復原過、又被新動作清掉，所以這次復原的是「新增」
    assert store.notes() == []


def test_annotations_removed_with_book(store, tmp_path):
    store.add_stroke(Stroke.new("p0", "pen", "#000000", 1, [(0, 0)]))
    store.save_note(Note.new("p0", "textbox", 1, 1, "hi"))
    store.library.delete(store.book_id)
    with store._lock:
        assert store._db.execute("SELECT COUNT(*) FROM strokes").fetchone()[0] == 0
        assert store._db.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0


def test_created_at_always_increases():
    """疊放順序靠 created_at；同時間的兩筆搬動後順序會亂掉。"""
    times = [Stroke.new("p0", "pen", "#000000", 1, [(0, 0)]).created_at for _ in range(500)]
    times += [Note.new("p0", "sticky", 0, 0).created_at for _ in range(500)]
    assert all(b > a for a, b in zip(times, times[1:], strict=False))
