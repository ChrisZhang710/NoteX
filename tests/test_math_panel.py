"""M4 計算紙介面（無視窗）：執行流程、快捷鍵不互搶、換書、刪除復原、貼到書頁、文字方塊拖曳。

大部分用假核心；最後一項用真的核心跑一遍完整流程。
"""

import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from notex.core.cells import CellStore
from notex.core.library import Library
from notex.mathx.kernel import ExecResult
from notex.mathx.worker import KernelWorker
from notex.ui import ink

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


class FakeSession:
    """回傳 LaTeX 結果；code 含 "slow" 時等到 gate 打開（模擬算很久）。"""

    gate = True

    def start(self):
        return 0.1

    def is_alive(self):
        return True

    def interrupt(self):
        pass

    kill = shutdown = interrupt

    def execute(self, code):
        while "slow" in code and not FakeSession.gate:
            time.sleep(0.005)
        return ExecResult("ok", [{"type": "result", "data": {
            "text/latex": r"$\displaystyle \frac{1}{s^{2}}$", "text/plain": "1/s**2"}}], execution_count=3)


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from notex.render.client import RenderClient

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    tmp = tmp_path_factory.mktemp("math")
    lib = Library(tmp / "lib")
    ids = []
    for name, pages in (("甲", 8), ("乙", 5)):
        book = lib.add_file(build(tmp / f"{name}.pdf", pages=pages))
        lib.finish_import(book.id, pages)
        ids.append(book.id)
    client = RenderClient()
    yield lib, client, ids
    client.shutdown()
    lib.close()


@pytest.fixture
def reader(env):
    from notex.ui.reader import ReaderWindow

    lib, client, ids = env
    FakeSession.gate = True
    lib.set_setting("math_open", False)
    r = ReaderWindow(lib, client, kernel=KernelWorker(session_factory=FakeSession))
    r.resize(1300, 820)
    r.show()
    assert r.open_book(lib.get(ids[0]))
    assert wait_until(lambda: r.page in r.fit_images)
    r.activateWindow()  # 快捷鍵只在啟用中的視窗有作用；沒啟用的話「不會誤觸」的測試等於沒測
    assert QTest.qWaitForWindowActive(r)
    yield r
    FakeSession.gate = True
    r.pencil.set_tool("hand")
    r.shutdown()
    for book_id in ids:
        store = CellStore(lib, book_id)
        for c in store.cells():
            store.delete(c)
    r.close()
    r.deleteLater()


def test_toggle_is_remembered(reader, env):
    lib, client, ids = env
    QTest.keyClick(reader.views.currentWidget(), Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
    assert reader.math.isVisible() and lib.setting("math_open") is True
    assert reader.views.width() >= 320 and reader.math.width() >= 300
    reader.close_book()
    reader.open_book(lib.get(ids[0]))
    assert reader.math.isVisible()
    reader.toggle_math()
    assert not reader.math.isVisible()


def test_typing_does_not_trigger_reader_shortcuts(reader):
    """閱讀器的單鍵快捷鍵（V P H E T N）、Home／End、Ctrl+Z、方向鍵、Esc 都不能從計算紙漏出去。"""
    reader.go_to(3)
    reader.toggle_math()
    w = reader.math.add_cell("python")
    QApplication.processEvents()
    assert w.editor.hasFocus()
    QTest.keyClick(reader.views.currentWidget(), Qt.Key.Key_P)  # 對照組：焦點在書頁時快捷鍵確實有效
    assert reader.pencil.tool == "pen"
    reader.pencil.set_tool("hand")
    w.editor.setFocus()
    QTest.keyClicks(w.editor, "vphetn")
    assert w.editor.toPlainText() == "vphetn" and reader.pencil.tool == "hand"
    for key in (Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right,
                Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_End, Qt.Key.Key_Right, Qt.Key.Key_Down):
        QTest.keyClick(w.editor, key)
    assert reader.page == 3
    QTest.keyClick(w.editor, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert w.editor.toPlainText() == ""  # 復原的是打字，不是劃記
    QTest.keyClick(w.editor, Qt.Key.Key_Escape)
    assert reader.book is not None and not w.editor.hasFocus()  # Esc 只是離開格子，不會關書
    QTest.keyClick(reader.math, Qt.Key.Key_Escape)
    QTest.keyClick(reader.math, Qt.Key.Key_Right)
    assert reader.book is not None and reader.page == 3


def test_adding_cells_opens_no_stray_window(reader):
    """元件在還沒有父元件時 setVisible(True) 會變成獨立視窗，閃一下並搶走焦點。"""
    from PySide6.QtCore import QEvent, QObject

    shown = []

    class Spy(QObject):
        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Type.Show and obj.isWidgetType() and obj.isWindow():
                shown.append(type(obj).__name__)
            return False

    spy = Spy()
    QApplication.instance().installEventFilter(spy)
    try:
        reader.toggle_math()
        for kind in ("python", "latex"):
            reader.math.run_cell(reader.math.add_cell(kind, source="1"), True)
            wait_until(lambda: not reader.kernel.is_busy(), 5)
            QApplication.processEvents()
    finally:
        QApplication.instance().removeEventFilter(spy)
    assert [n for n in shown if n != "Toast"] == []


def test_run_shows_result_and_goes_next(reader):
    reader.go_to(2)
    reader.toggle_math()
    w = reader.math.add_cell("python", source="laplace_transform(t, t, s)")
    QTest.keyClick(w.editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert len(reader.math.ordered()) == 2 and reader.math.ordered()[1].editor.hasFocus()
    assert wait_until(lambda: w.cell.status == "ok" and not w.state_)
    assert [b.kind for b in w.output.blocks] == ["math"] and w.output.height() > 20
    assert w.state.text() == "[3]" and w.tag.text() == reader.page_tag("p2")
    reader.go_to(5)
    w.tag.click()
    assert reader.page == 2
    # 重開：內容與結果都在
    book = reader.book
    reader.close_book()
    reader.open_book(book)
    first = reader.math.ordered()[0]
    assert first.editor.toPlainText() == "laplace_transform(t, t, s)"
    assert [b.kind for b in first.output.blocks] == ["math"]


def test_note_cell_previews_while_typing(reader):
    reader.toggle_math()
    w = reader.math.add_cell("latex")
    QTest.keyClicks(w.editor, "a $x^2$")
    assert wait_until(lambda: w.output.blocks and w.output.blocks[0].kind == "rich", 3)
    lay = w.output.blocks[0].value
    assert "math" in [i.kind for i in lay.items]
    reader.math._flush_sources()
    assert reader.math.store.cells()[0].source == "a $x^2$"


def test_result_survives_switching_books(reader, env):
    lib, client, ids = env
    FakeSession.gate = False
    reader.toggle_math()
    w = reader.math.add_cell("python", source="slow")
    cell_id = w.cell.id
    reader.math.run_cell(w)
    assert wait_until(lambda: reader.kernel.running_id() == cell_id)
    reader.close_book()
    reader.open_book(lib.get(ids[1]))
    assert reader.math.ordered() == []
    reader.close_book()
    reader.open_book(lib.get(ids[0]))
    assert reader.math.widgets[cell_id].state_ == "running"  # 還在算
    reader.close_book()
    reader.open_book(lib.get(ids[1]))
    FakeSession.gate = True
    assert wait_until(lambda: not reader.kernel.is_busy())
    QApplication.processEvents()
    assert CellStore(lib, ids[0]).cells()[0].status == "ok"


def test_delete_and_undo_keeps_position(reader):
    reader.toggle_math()
    a, b, c = (reader.math.add_cell("python", source=s) for s in "abc")
    reader.math.delete_cell(b)
    assert [w.cell.source for w in reader.math.ordered()] == ["a", "c"] and reader.math.undo_bar.isVisible()
    reader.math.undo_delete()
    assert [w.cell.source for w in reader.math.ordered()] == ["a", "b", "c"]
    assert [x.source for x in reader.math.store.cells()] == ["a", "b", "c"]
    for w in reader.math.ordered():
        reader.math.delete_cell(w)
    assert reader.math.empty.isVisible()


def test_paste_result_then_drag(reader):
    page_key = reader.page_key()
    reader.toggle_math()
    w = reader.math.add_cell("python", source="t")
    assert w.paste_text() is None and not w.btn_paste.isEnabled()
    reader.math.run_cell(w)
    assert wait_until(lambda: w.cell.status == "ok")
    QApplication.processEvents()
    w.btn_paste.click()
    w.btn_paste.click()
    n1, n2 = reader.annot.store.notes(page_key)
    assert n1.body == r"$\frac{1}{s^{2}}$"
    r1, r2 = (ink.textbox_rect(n, QPointF(0, 0), 1.0) for n in (n1, n2))
    assert not r1.intersects(r2)  # 第二個不會疊在第一個上面
    reader.undo()
    (n1,) = reader.annot.store.notes(page_key)
    # 文字工具：按住拖曳＝移動
    reader.pencil.set_tool("text")
    QTest.qWait(250)
    o, z = reader.canvas.page_rect().topLeft(), reader.zoom
    start = QPoint(int(o.x() + (n1.x + 4) * z), int(o.y() + (n1.y + 4) * z))
    QTest.mousePress(reader.canvas, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(reader.canvas, start + QPoint(30, 20))
    QTest.mouseMove(reader.canvas, start + QPoint(60, 40))
    QTest.mouseRelease(reader.canvas, Qt.MouseButton.LeftButton, pos=start + QPoint(60, 40))
    (moved,) = reader.annot.store.notes(page_key)
    assert abs(moved.x - n1.x - 60 / z) < 1 and abs(moved.y - n1.y - 40 / z) < 1
    reader.undo()
    (back,) = reader.annot.store.notes(page_key)
    assert (back.x, back.y) == (n1.x, n1.y)
    reader.annot.store.delete_note(back)


def test_click_textbox_opens_editor(reader, monkeypatch):
    opened = []
    n = reader.annot.add_textbox("點我", QPointF(100, 100))  # 會自動挪到附近的空白處
    monkeypatch.setattr(reader.annot, "edit_note", lambda n: opened.append(n.body))
    reader.pencil.set_tool("text")
    o, z = reader.canvas.page_rect().topLeft(), reader.zoom
    QTest.mouseClick(reader.canvas, Qt.MouseButton.LeftButton, pos=QPoint(int(o.x() + (n.x + 4) * z), int(o.y() + (n.y + 4) * z)))
    assert opened == ["點我"]
    reader.undo()


def test_panel_resize_keeps_fit_page(reader):
    """拿著筆、剛好適合頁面時打開計算紙：頁面要跟著縮小，不能有一半被蓋住。"""
    reader.pencil.set_tool("pen")
    reader.toggle_math()
    assert wait_until(lambda: abs(reader.zoom - reader._fit_page_zoom()) < 1e-6 and not reader._resize_timer.isActive(), 3)


def test_code_edit_indent(reader):
    from notex.ui.code_edit import CodeEdit

    e = CodeEdit()
    e.show()
    QTest.keyClicks(e, "for i in range(3):")
    QTest.keyClick(e, Qt.Key.Key_Return)
    QTest.keyClicks(e, "print(i)")
    QTest.keyClick(e, Qt.Key.Key_Return)
    assert e.toPlainText() == "for i in range(3):\n    print(i)\n    "
    QTest.keyClick(e, Qt.Key.Key_Backtab)
    assert e.toPlainText().endswith("\n")
    e.selectAll()
    QTest.keyClick(e, Qt.Key.Key_Tab)
    assert e.toPlainText().startswith("    for")
    h = e.height()
    QTest.keyClick(e, Qt.Key.Key_Delete)
    assert e.height() < h
    e.deleteLater()


def test_real_kernel_end_to_end(env):
    from notex.ui.reader import ReaderWindow

    lib, client, ids = env
    r = ReaderWindow(lib, client)
    r.resize(1300, 820)
    r.show()
    r.open_book(lib.get(ids[0]))
    if not r.math.isVisible():
        r.toggle_math()
    w = r.math.add_cell("python", source="laplace_transform(t*exp(-2*t), t, s, noconds=True)")
    loop = r.math.add_cell("python", source="while True:\n    pass")
    plot = r.math.add_cell("python", source="plt.plot([0, 1], [0, 1]); plt.show()")
    r.math.run_cell(w)
    assert wait_until(lambda: w.cell.status == "ok", 60)
    assert w.paste_text() == r"$\frac{1}{\left(s + 2\right)^{2}}$"
    r.math.run_cell(loop)
    assert wait_until(lambda: loop.state_ == "running" and r.kernel.running_id() == loop.cell.id)
    QTest.qWait(500)
    r.math.interrupt()
    assert wait_until(lambda: loop.cell.status == "error", 20)
    r.math.run_cell(plot)
    assert wait_until(lambda: plot.cell.status == "ok", 30)
    assert "image" in [b.kind for b in plot.output.blocks]
    t0 = time.time()
    r.math.run_cell(loop)
    QTest.qWait(300)
    r.shutdown()  # 還在跑無窮迴圈時關程式：要很快結束
    assert time.time() - t0 < 6
    r.close()
