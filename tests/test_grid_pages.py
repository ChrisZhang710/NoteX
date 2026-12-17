"""插入方格紙頁：閱讀順序、翻頁、印刷頁碼跳頁、劃記、書籤、截圖、刪除、重開還在。"""

import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, QRect
from PySide6.QtWidgets import QApplication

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


@pytest.fixture
def env(tmp_path):
    from notex.render.client import RenderClient

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    pdf = build(tmp_path / "書.pdf", pages=10)
    lib = Library(tmp_path / "lib")
    book = lib.add_file(pdf)
    lib.finish_import(book.id, 10)
    client = RenderClient()
    yield lib, client, book.id
    client.shutdown()
    lib.close()


def open_reader(lib, client, book_id):
    from notex.ui.reader import ReaderWindow

    r = ReaderWindow(lib, client)
    r.resize(1000, 800)
    r.show()
    assert r.open_book(lib.get(book_id))
    assert wait_until(lambda: r.page in r.fit_images)
    return r


def test_insert_navigate_annotate_delete(env):
    lib, client, book_id = env
    r = open_reader(lib, client, book_id)
    r.go_to(5)  # 印刷第 2 頁（前 4 頁是 i–iv）
    assert r.page_title() == "第 2 頁"
    r.insert_grid_page()
    assert r.page == 6 and r.is_grid() and r.page_count() == 11
    assert r.page_title() == "方格紙（第 2 頁後）"
    assert r.page_size_pt() == r.page_size_pt(5)  # 方格紙大小跟前一頁一樣
    assert 6 in r.fit_images  # 主行程直接畫，不必等渲染
    # 印刷頁碼跳頁要跳到正確的閱讀位置（插入頁之後的頁序都 +1）
    r.go_to_key(f"p{r.nums.resolve('3')}")
    assert r.page == 7 and r.page_title() == "第 3 頁"
    # 翻回方格紙頁、在上面寫字、加書籤
    r.go_to(6)
    r.pencil.set_tool("pen")
    annot = r.annot
    o, z = r.canvas.page_rect().topLeft(), r.zoom
    annot.press("pen", QPointF(o.x() + 100 * z, o.y() + 100 * z), o, z)
    annot.move("pen", QPointF(o.x() + 200 * z, o.y() + 150 * z), o, z)
    annot.release("pen", QPointF(o.x() + 200 * z, o.y() + 150 * z), o, z)
    grid_key = r.page_key()
    assert grid_key.startswith("g") and len(annot.store.strokes(grid_key)) == 1
    r.toggle_bookmark()
    assert r.drawer.marks.count() == 1
    # 截圖方格紙頁：不經渲染行程，立刻完成
    r.last_snip = None
    r._snip_selected(QRect(int(o.x() + 50 * z), int(o.y() + 50 * z), int(200 * z), int(150 * z)))
    assert r.last_snip is not None and r.last_snip.width() >= 590
    r.pencil.set_tool("hand")
    r.close_book()
    assert lib.get(book_id).last_page_key == grid_key

    # 重開：停在方格紙頁，劃記還在
    r2 = open_reader(lib, client, book_id)
    assert r2.page == 6 and r2.is_grid()
    assert len(r2.annot.store.strokes(grid_key)) == 1
    # 刪除（上面有劃記 → 會問；測試直接略過對話框）
    from PySide6.QtWidgets import QMessageBox

    orig = QMessageBox.question
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    try:
        r2.delete_grid_page()
    finally:
        QMessageBox.question = orig
    assert r2.page_count() == 10 and not any(e.kind == "grid" for e in r2.pages)
    assert r2.page == 5 and r2.page_title() == "第 2 頁"
    assert r2.drawer.marks.count() == 0
    r2.close_book()
    r.close()
    r2.close()


def test_grid_page_turns_with_curl(env):
    lib, client, book_id = env
    r = open_reader(lib, client, book_id)
    if not r.curl_ok:
        pytest.skip("此環境沒有 OpenGL 捲頁")
    r.go_to(2)
    r.insert_grid_page()   # 現在在 3（方格紙）
    r.go_to(2)
    r.next_page()  # 第 2 頁可能還在渲染：要直接跳頁，不能沒反應
    assert wait_until(lambda: r.page == 3 and not r.curl.isAnimating())
    r.go_to(2)
    assert wait_until(lambda: 2 in r.fit_images and 3 in r.fit_images)
    r.next_page()
    assert wait_until(lambda: r.page == 3 and not r.curl.isAnimating())
    assert r.is_grid()
    r.next_page()
    assert wait_until(lambda: r.page == 4 and not r.curl.isAnimating())
    assert r.page_key() == "p3"
    r.close_book()
    r.close()
