"""M3 劃記互動（無視窗）：鋼筆、橡皮擦、復原重做、便利貼標籤與卡片、捲頁合成圖、截圖、LaTeX 排版。"""

import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QGuiApplication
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
def env(tmp_path_factory):
    from notex.render.client import RenderClient

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    tmp = tmp_path_factory.mktemp("annot")
    pdf = build(tmp / "書.pdf", pages=8)
    lib = Library(tmp / "lib")
    book = lib.add_file(pdf)
    lib.finish_import(book.id, 8)
    client = RenderClient()
    yield lib, client, book.id
    client.shutdown()
    lib.close()


@pytest.fixture
def reader(env):
    from notex.ui.reader import ReaderWindow

    lib, client, book_id = env
    r = ReaderWindow(lib, client)
    r.resize(1100, 820)
    r.show()
    assert r.open_book(lib.get(book_id))
    assert wait_until(lambda: r.page in r.fit_images)
    yield r
    r.pencil.set_tool("hand")
    if r.book is not None:
        # 清掉這次測試留下的劃記
        for k in [f"p{i}" for i in range(8)]:
            for s in r.annot.store.strokes(k):
                r.annot.store.delete_stroke(s)
            for n in r.annot.store.notes(k):
                r.annot.store.delete_note(n)
        r.close_book()
    r.close()
    r.deleteLater()


def canvas_point(r, pt):
    """PDF point → PageCanvas 座標。"""
    o = r.canvas.page_rect().topLeft()
    return QPoint(int(o.x() + pt[0] * r.zoom), int(o.y() + pt[1] * r.zoom))


def test_pen_switches_to_canvas_and_draws(reader):
    reader.pencil.set_tool("pen")
    assert reader.mode == "canvas"
    assert abs(reader.zoom - reader._fit_page_zoom()) < 1e-6
    a, b, c = canvas_point(reader, (100, 100)), canvas_point(reader, (150, 120)), canvas_point(reader, (200, 160))
    QTest.mousePress(reader.canvas, Qt.MouseButton.LeftButton, pos=a)
    QTest.mouseMove(reader.canvas, b)
    QTest.mouseMove(reader.canvas, c)
    QTest.mouseRelease(reader.canvas, Qt.MouseButton.LeftButton, pos=c)
    strokes = reader.annot.store.strokes(f"p{reader.page}")
    assert len(strokes) == 1 and len(strokes[0].points) >= 2
    x, y = strokes[0].points[0]
    assert abs(x - 100) < 2 and abs(y - 100) < 2  # 存的是 PDF point
    reader.undo()
    assert reader.annot.store.strokes(f"p{reader.page}") == []
    reader.redo()
    assert len(reader.annot.store.strokes(f"p{reader.page}")) == 1


def test_eraser(reader):
    annot = reader.annot
    reader.pencil.set_tool("pen")
    o, z = reader.canvas.page_rect().topLeft(), reader.zoom
    for y in (100, 300):
        annot.press("pen", QPointF(canvas_point(reader, (100, y))), o, z)
        annot.move("pen", QPointF(canvas_point(reader, (300, y))), o, z)
        annot.release("pen", QPointF(canvas_point(reader, (300, y))), o, z)
    assert len(annot.store.strokes(f"p{reader.page}")) == 2
    reader.pencil.set_tool("eraser")
    annot.press("eraser", QPointF(canvas_point(reader, (200, 100))), o, z)
    annot.release("eraser", QPointF(canvas_point(reader, (200, 100))), o, z)
    left = annot.store.strokes(f"p{reader.page}")
    assert len(left) == 1 and abs(left[0].points[0][1] - 300) < 1
    reader.undo()
    assert len(annot.store.strokes(f"p{reader.page}")) == 2


def test_sticky_tab_hover_and_pin(reader):
    annot = reader.annot
    note = Note.new(f"p{reader.page}", "sticky", 200, 300, "拉氏轉換\n$\\mathcal{L}\\{1\\} = \\frac{1}{s}$")
    annot.undo.push(SaveNote(note))
    origin, zoom = reader.view_geometry()
    w, h = reader.page_size_pt()
    from notex.ui import ink

    out = ink.TAB_OUT if reader.mode == "canvas" else 0
    (n, rect), = ink.sticky_tabs([note], w, h, zoom, out=out)
    center = rect.translated(origin).center()
    assert annot.tab_at(center, origin, zoom).id == note.id
    annot.hover(note)
    assert wait_until(lambda: annot.hover_card.isVisible(), 3)
    assert annot.hover_card.geometry().right() <= center.x()  # 卡片在標籤左邊
    annot.hover(None)
    assert wait_until(lambda: not annot.hover_card.isVisible(), 3)
    annot.toggle_pin(note.id)
    assert annot.store.notes(f"p{reader.page}")[0].pinned
    assert wait_until(lambda: note.id in annot.pinned_cards and annot.pinned_cards[note.id].isVisible(), 3)
    annot.toggle_all_pins()
    assert not annot.store.notes(f"p{reader.page}")[0].pinned


def test_curl_composite_changes_with_annotations(reader):
    if not reader.curl_ok:
        pytest.skip("此環境沒有 OpenGL 捲頁")
    annot = reader.annot
    img, scale = reader.fit_images[reader.page]
    assert annot.composite(reader.page, img, scale) is img  # 沒有劃記：原圖
    key0 = reader._curl_key(reader.page, scale)
    annot.undo.push(SaveNote(Note.new(f"p{reader.page}", "textbox", 72, 72, "$x^2$ 筆記")))
    comp = annot.composite(reader.page, img, scale)
    assert comp is not img and comp.size() == img.size()
    assert reader._curl_key(reader.page, scale) != key0  # 貼圖會重新上傳


def test_snip_to_clipboard(reader):
    reader.zoom_fit_page()
    origin, zoom = reader.view_geometry()
    rect = QRect(int(origin.x() + 50 * zoom), int(origin.y() + 60 * zoom), int(200 * zoom), int(100 * zoom))
    reader.last_snip = None
    reader._snip_selected(rect)
    assert wait_until(lambda: reader.last_snip is not None, 10)
    img = reader.last_snip
    assert img.width() >= 200 * 3 - 4 and img.height() >= 100 * 3 - 4  # 至少 3 倍解析度
    assert not QGuiApplication.clipboard().image().isNull()


def test_snip_outside_page_is_rejected(reader):
    reader.last_snip = None
    reader._snip_selected(QRect(0, 0, 10, 10))  # 左上角留白，不在頁面上
    QApplication.processEvents()
    assert reader.last_snip is None


def test_blank_spot_avoids_text_and_boxes():
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    from notex.ui.ink import blank_spot

    img = QImage(400, 600, QImage.Format.Format_RGB888)  # 200×300 point，2 倍
    img.fill(QColor("#EFE8D8"))  # 掃描書的泛黃紙張也要算空白
    p = QPainter(img)
    p.fillRect(0, 0, 400, 300, QColor("black"))
    p.end()
    spot = blank_spot(img, 2.0, (80, 30), QPointF(50, 100), [])
    assert spot is not None and spot.y() >= 150 and spot.y() < 165
    spot2 = blank_spot(img, 2.0, (80, 30), QPointF(50, 100), [QRectF(0, 150, 200, 50)])
    assert spot2.y() >= 200
    assert blank_spot(img, 2.0, (80, 200), QPointF(50, 100), []) is None
    assert blank_spot(img, 2.0, (900, 20), QPointF(0, 0), []) is None


def test_layout_rich_math_and_error():
    from notex.ui.ink import layout_rich

    lay = layout_rich("設 $\\frac{a}{b}$ 為分數，$$\\int_0^1 x\\,dx$$ 結束 $\\frac{$", 16, 300)
    kinds = [it.kind for it in lay.items]
    assert kinds.count("math") == 2
    assert "error" in kinds  # 排版失敗的公式以紅字顯示原始碼
    assert lay.width <= 300 + 1e-6
    long = layout_rich("工程數學" * 40, 16, 200)
    assert long.width <= 200 and long.height > 16 * 5  # 中文會自動換行


def test_escape_puts_pen_down_then_closes(reader):
    from PySide6.QtGui import QKeyEvent

    def esc():
        reader.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))

    reader.pencil.set_tool("eraser")
    reader.annot.eraser_pos = QPointF(10, 10)
    esc()
    assert reader.pencil.tool == "hand"
    assert reader.annot.eraser_pos is None  # 換工具時收掉橡皮擦游標
    if reader.curl_ok:
        assert reader.mode == "curl"  # 放下筆就回到捲頁
    closed = []
    reader.closed.connect(lambda: closed.append(True))
    for _ in range(3):
        if closed:
            break
        esc()
    assert closed and reader.book is None


def test_double_click_tab_edits_without_pinning(reader, monkeypatch):
    import notex.ui.annotate as annotate_mod

    opened = []

    class FakeEditor:
        def __init__(self, note, parent=None, is_new=False):
            opened.append(note.id)
            self.result_action = None

        def exec(self):
            return 0

    monkeypatch.setattr(annotate_mod, "NoteEditor", FakeEditor)
    annot = reader.annot
    note = Note.new(f"p{reader.page}", "sticky", 100, 100, "標題")
    annot.undo.push(SaveNote(note))
    annot.click_tab(note)          # 雙擊的第一下
    annot.double_click_tab(note)   # 第二下
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert opened == [note.id]
    assert not annot.store.notes(f"p{reader.page}")[0].pinned
    annot.click_tab(note)          # 真的單擊：延遲後釘選
    assert wait_until(lambda: annot.store.notes(f"p{reader.page}")[0].pinned, 3)


def test_sticky_tab_keeps_its_color():
    """標籤的底色就是便利貼的顏色（曾經被沒清掉的筆刷塗暗）。"""
    from PySide6.QtGui import QColor, QImage, QPainter

    from notex.ui import ink

    img = QImage(400, 400, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    note = Note.new("p0", "sticky", 100, 200, "標題", color="#FFE680")
    p = QPainter(img)
    ink.paint_sticky_tabs(p, [note], QPointF(0, 0), 400, 400, 1.0, out=0)
    p.end()
    (_, r), = ink.sticky_tabs([note], 400, 400, 1.0, out=0)
    c = img.pixelColor(int(r.right()) - 3, int(r.center().y()))
    assert abs(c.red() - 0xFF) < 12 and abs(c.green() - 0xE6) < 14 and abs(c.blue() - 0x80) < 20


def test_shift_draws_straight_line(reader):
    annot = reader.annot
    reader.pencil.set_tool("pen")
    o, z = reader.canvas.page_rect().topLeft(), reader.zoom
    annot.press("pen", QPointF(canvas_point(reader, (100, 100))), o, z)
    for pt in ((150, 160), (220, 90), (300, 104)):  # 亂晃，最後接近水平
        annot.move("pen", QPointF(canvas_point(reader, pt)), o, z, straight=True)
    annot.release("pen", QPointF(canvas_point(reader, (300, 104))), o, z)
    s, = annot.store.strokes(f"p{reader.page}")
    assert len(s.points) == 2
    assert s.points[0][1] == s.points[1][1]  # 自動對齊水平
    assert abs(s.points[1][0] - 300) < 2


def test_page_tint_shown_but_not_in_snip(reader):
    """夜間：捲頁圖與放大檢視都變暗，截圖仍是原色，設定會記住。"""
    annot = reader.annot
    img, scale = reader.fit_images[reader.page]
    try:
        reader.set_page_tint("night")
        assert reader.library.setting("page_tint", "white") == "night"
        comp = annot.composite(reader.page, img, scale)
        assert comp is not img and comp.pixelColor(5, 5).lightness() < 60 < img.pixelColor(5, 5).lightness()
        assert annot.paint_snip(img, reader.page, scale, (0, 0, 100, 100)) is img
        reader.pencil.set_tool("pen")
        shot = reader.canvas.grab().toImage()
        corner = reader.canvas.page_rect().topLeft() * shot.devicePixelRatio()
        assert shot.pixelColor(int(corner.x()) + 12, int(corner.y()) + 12).lightness() < 60
    finally:
        reader.set_page_tint("white")
    assert annot.composite(reader.page, img, scale) is img


def test_turn_duration_is_remembered(reader):
    from notex.ui.reader import TURN_SPEEDS

    try:
        reader.set_turn_duration(0.0)
        assert reader.library.setting("turn_duration", 1) == 0.0
    finally:
        reader.set_turn_duration(TURN_SPEEDS["標準"])
