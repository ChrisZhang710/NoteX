"""書內連結：停留預覽、點了跳頁、返回；外部網址要先問；平移不會誤觸。"""

import sys
import time
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from notex.core.library import Library

ROOT = Path(__file__).resolve().parents[1]
INNER, WEB, BAD = (60, 600, 200, 640), (60, 660, 200, 700), (60, 720, 200, 760)


def wait_until(cond, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from notex.render.client import RenderClient

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    tmp = tmp_path_factory.mktemp("links")
    doc = pymupdf.open(build(tmp / "raw.pdf", pages=12))
    page = doc[0]
    page.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(INNER), "page": 8, "to": pymupdf.Point(0, 300)})
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(WEB), "uri": "https://example.com/a"})
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(BAD), "uri": "file:///C:/Windows/notepad.exe"})
    doc.save(tmp / "書.pdf")
    doc.close()
    lib = Library(tmp / "lib")
    book = lib.add_file(tmp / "書.pdf")
    lib.finish_import(book.id, 12)
    client = RenderClient()
    yield lib, client, book.id
    client.shutdown()
    lib.close()


@pytest.fixture(params=["curl", "canvas"])
def reader(env, request):
    from notex.ui.reader import ReaderWindow

    lib, client, book_id = env
    r = ReaderWindow(lib, client)
    r.resize(1000, 900)
    r.show()
    assert r.open_book(lib.get(book_id))
    r.go_to(0)
    if request.param == "canvas":
        r.set_zoom(r._fit_page_zoom() * 1.05)
        assert r.mode == "canvas"
    else:
        r.zoom_fit_page()  # 上一個測試的放大倍率會跟著書存下來
        if r.mode != "curl":
            pytest.skip("此環境沒有 OpenGL 捲頁")
    assert wait_until(lambda: r.links._links.get(0))
    yield r
    r.close_book()
    r.close()
    r.deleteLater()


def target(r, rect):
    """連結中心：(收滑鼠事件的元件, 元件座標)。"""
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    if r.mode == "curl":
        origin, zoom = r.view_geometry()
        w = r.curl
    else:
        origin, zoom, w = r.canvas.page_rect().topLeft(), r.zoom, r.canvas
    return w, QPoint(int(origin.x() + cx * zoom), int(origin.y() + cy * zoom))


def test_click_jumps_and_back_returns(reader):
    w, pos = target(reader, INNER)
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=pos)
    assert reader.page == 8 and reader.btn_back.isVisibleTo(reader)
    assert reader.bar.isVisible()  # 沒有被當成「點頁面中間」而收起工具列
    reader.go_to_key("p3")
    reader.go_back()
    assert reader.page == 8
    reader.go_back()
    assert reader.page == 0 and not reader.btn_back.isVisibleTo(reader)
    reader.go_back()  # 沒有東西可以返回
    assert reader.page == 0


def test_hover_shows_preview(reader):
    w, pos = target(reader, INNER)
    QTest.mouseMove(w, pos)
    assert wait_until(lambda: reader.links.popup.isVisible(), 5)
    assert reader.links.popup.pixmap().width() > 300
    QTest.mouseMove(w, pos + QPoint(0, -200))
    assert not reader.links.popup.isVisible()


def test_drag_over_link_does_not_jump(reader):
    if reader.mode != "canvas":
        pytest.skip("只有放大檢視能平移")
    w, pos = target(reader, INNER)
    QTest.mousePress(w, Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseMove(w, pos + QPoint(20, 12))
    QTest.mouseRelease(w, Qt.MouseButton.LeftButton, pos=pos + QPoint(20, 12))
    assert reader.page == 0


def test_pen_ignores_links(reader):
    reader.pencil.set_tool("pen")
    try:
        w, pos = target(reader, INNER)
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=pos)
        assert reader.page == 0
        for s in reader.annot.store.strokes("p0"):
            reader.annot.store.delete_stroke(s)
    finally:
        reader.pencil.set_tool("hand")


def test_web_link_asks_first_and_bad_scheme_is_blocked(reader, monkeypatch):
    from PySide6.QtGui import QDesktopServices

    opened, asked = [], []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    answer = {"v": QMessageBox.StandardButton.No}
    monkeypatch.setattr(QMessageBox, "exec", lambda self: (asked.append(self.informativeText()), answer["v"])[1])
    w, pos = target(reader, WEB)
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=pos)
    assert asked == ["https://example.com/a"] and opened == []
    answer["v"] = QMessageBox.StandardButton.Yes
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=pos)
    assert opened == ["https://example.com/a"]
    w, pos = target(reader, BAD)
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=pos)
    assert len(opened) == 1 and len(asked) == 2 and reader.page == 0
