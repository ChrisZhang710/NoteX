"""閱讀器（無視窗）：開書、跳頁、翻頁、縮放模式切換、書籤、記住位置。

offscreen 模式下 OpenGL 可能可用也可能不可用；兩種情況閱讀器都要能用（不支援時走 PageCanvas 備援）。
"""

import sys
import time
from pathlib import Path

import pytest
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


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from notex.render.client import RenderClient

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    tmp = tmp_path_factory.mktemp("reader")
    pdf = build(tmp / "書.pdf", pages=20)
    lib = Library(tmp / "lib")
    book = lib.add_file(pdf)
    lib.finish_import(book.id, 20)
    client = RenderClient()
    yield lib, client, book.id
    client.shutdown()
    lib.close()


@pytest.fixture
def reader(env):
    from notex.ui.reader import ReaderWindow

    lib, client, book_id = env
    r = ReaderWindow(lib, client)
    r.resize(1000, 800)
    r.show()
    assert r.open_book(lib.get(book_id))
    assert wait_until(lambda: r.page in r.fit_images)
    yield r
    if r.book is not None:
        r.close_book()
    r.close()
    r.deleteLater()


def test_open_shows_first_page_with_labels(reader):
    assert reader.page == 0
    assert reader.nums.real  # 範例書有 i–iv 頁碼標籤
    assert reader.nums.label(0) == "i"
    assert "第 i 頁" in reader.btn_page.text()
    assert reader.drawer.toc.topLevelItemCount() == 2  # 20 頁：第 1、2 章


def test_go_to_and_prefetch(reader):
    reader.go_to(reader.nums.resolve("5"))
    assert reader.page == 8
    assert wait_until(lambda: all(p in reader.fit_images for p in (7, 8, 9)))
    assert reader.bottom.slider.value() == 8


def test_next_prev(reader):
    reader.go_to(3)
    assert wait_until(lambda: 4 in reader.fit_images and 3 in reader.fit_images)
    reader.next_page()
    assert wait_until(lambda: reader.page == 4 and not reader.curl.isAnimating())
    assert wait_until(lambda: 3 in reader.fit_images)
    reader.prev_page()
    assert wait_until(lambda: reader.page == 3 and not reader.curl.isAnimating())


def test_zoom_switches_to_canvas_and_back(reader):
    reader.zoom_by(2.0)
    assert reader.mode == "canvas"
    assert reader.views.currentWidget() is reader.scroll
    assert wait_until(lambda: reader.hires is not None and reader.hires.get("image") is not None)
    assert reader.hires["image"].width() > reader.fit_images[reader.page][0].width()
    if reader.curl_ok:
        reader.zoom_fit_page()
        assert reader.mode == "curl"


def test_huge_zoom_uses_clip(reader):
    reader.set_zoom(reader._fit_width_zoom() * 7.9)
    assert wait_until(lambda: reader.hires is not None and reader.hires.get("image") is not None)
    assert reader.hires["clip"] is not None  # 整頁太大，只渲染看得到的地方
    reader.zoom_fit_page()


def test_bookmark_and_reading_position_saved(env, reader):
    lib, _, book_id = env
    reader.go_to(6)
    reader.toggle_bookmark()
    assert reader.is_bookmarked()
    assert reader.drawer.marks.count() == 1
    reader.close_book()
    b = lib.get(book_id)
    assert b.last_page_key == "p6"
    assert abs(b.progress - 7 / 20) < 1e-9
    assert lib.bookmarks(book_id) == [("p6", "第 3 頁")]
    lib.toggle_bookmark(book_id, "p6")  # 清掉，避免影響其他測試
