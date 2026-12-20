"""M3 劃記互動（無視窗）：鋼筆、橡皮擦、復原重做、便利貼標籤與卡片、捲頁合成圖、截圖、LaTeX 排版。"""

import os
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QGuiApplication, QImage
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
        def __init__(self, note, parent=None, is_new=False, **kw):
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


# ---- 圖形、局部擦除、套索 --------------------------------------------------------
def drag(r, *pts, mods=Qt.KeyboardModifier.NoModifier):
    """用真的滑鼠事件在畫布上拖曳（頁面 point）。"""
    ps = [canvas_point(r, p) for p in pts]
    QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, mods, ps[0])
    for p in ps[1:]:
        r.annot.move(r.pencil.tool, QPointF(p), r.canvas.page_rect().topLeft(), r.zoom,
                     straight=bool(mods & Qt.KeyboardModifier.ShiftModifier))
    QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, mods, ps[-1])


def strokes_of(r):
    return r.annot.store.strokes(f"p{r.page}")


def test_shape_tool_draws_one_stroke(reader):
    reader.pencil.set_tool("shape")
    for kind in ("line", "arrow", "box", "ellipse"):
        reader.pencil.options["shape"] = kind
        drag(reader, (100, 600), (150, 620), (200, 660))
    drag(reader, (300, 600), (300, 600))  # 沒拉開：不留東西
    got = strokes_of(reader)
    assert len(got) == 4 and {s.tool for s in got} == {"pen"}
    x0, y0, x1, y1 = got[2].bbox()
    assert abs(x0 - 100) < 3 and abs(y0 - 600) < 3 and abs(x1 - 200) < 3 and abs(y1 - 660) < 3


def test_partial_eraser_splits_and_undoes(reader):
    reader.pencil.set_tool("pen")
    drag(reader, (100, 600), (300, 600), mods=Qt.KeyboardModifier.ShiftModifier)
    original, = strokes_of(reader)
    reader.pencil.set_tool("eraser")
    reader.pencil.options["eraser"] = "part"
    try:
        drag(reader, (200, 570), (200, 600), (200, 630))
        left, right = sorted(strokes_of(reader), key=lambda s: s.points[0][0])
        assert left.points[-1][0] < 200 < right.points[0][0]
        assert left.color == original.color and left.width == original.width
        drag(reader, (200, 700), (220, 700))  # 沒碰到東西：不產生復原步驟
        reader.undo()
        assert [s.id for s in strokes_of(reader)] == [original.id]
        reader.redo()
        assert len(strokes_of(reader)) == 2
    finally:
        reader.pencil.options["eraser"] = "stroke"


def test_lasso_move_scale_delete(reader):
    reader.pencil.set_tool("pen")
    drag(reader, (100, 600), (200, 600), mods=Qt.KeyboardModifier.ShiftModifier)
    drag(reader, (400, 700), (450, 700), mods=Qt.KeyboardModifier.ShiftModifier)
    reader.annot.undo.push(SaveNote(Note.new(f"p{reader.page}", "textbox", 110, 620, "WWW", font_pt=10)))
    reader.pencil.set_tool("lasso")
    lasso = reader.annot.lasso
    drag(reader, (80, 580), (260, 580), (260, 680), (80, 680))
    assert len(lasso.strokes) == 1 and len(lasso.notes) == 1
    drag(reader, (150, 605), (170, 625), (180, 635))  # 移動 (30, 30)
    s, n = strokes_of(reader)[0], reader.annot.store.notes(f"p{reader.page}")[0]
    assert abs(s.points[0][0] - 130) < 2 and abs(s.points[0][1] - 630) < 2 and abs(n.x - 140) < 2
    corner = (lasso.box.right() + 2, lasso.box.bottom() + 2)
    width = lasso.box.width()
    drag(reader, corner, (corner[0] + width, corner[1] + 5))  # 放大約兩倍
    s, n = strokes_of(reader)[0], reader.annot.store.notes(f"p{reader.page}")[0]
    assert abs(s.points[1][0] - s.points[0][0] - 200) < 8 and 18 < n.font_pt < 22
    reader.activateWindow()
    reader.scroll.setFocus()
    QTest.keyClick(reader.scroll, Qt.Key.Key_Delete)
    assert len(strokes_of(reader)) == 1 and not reader.annot.store.notes(f"p{reader.page}")
    for _ in range(3):  # 刪除、縮放、移動各一步
        reader.undo()
    s, n = strokes_of(reader)[0], reader.annot.store.notes(f"p{reader.page}")[0]
    assert abs(s.points[0][0] - 100) < 2 and abs(n.x - 110) < 1 and n.font_pt == 10


def test_lasso_copy_cut_paste(reader):
    """套索選取 → Ctrl+C（剪貼簿有筆跡格式＋圖）→ 別頁 Ctrl+V 貼在原位置；同頁再貼會錯開；貼在指定位置；
    Ctrl+X 剪下；每次貼上是一個復原步驟。"""
    from notex.ui.lasso import MIME

    reader.pencil.set_tool("pen")
    drag(reader, (100, 600), (200, 600), mods=Qt.KeyboardModifier.ShiftModifier)
    reader.annot.undo.push(SaveNote(Note.new(f"p{reader.page}", "textbox", 110, 620, "WWW", font_pt=10)))
    reader.pencil.set_tool("lasso")
    lasso = reader.annot.lasso
    drag(reader, (80, 580), (260, 580), (260, 680), (80, 680))
    assert len(lasso.strokes) == 1 and len(lasso.notes) == 1
    reader.activateWindow()
    reader.scroll.setFocus()
    QTest.keyClick(reader.scroll, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    mime = QApplication.clipboard().mimeData()
    assert mime.hasFormat(MIME) and not mime.imageData().isNull()           # 也能貼成圖片到別的程式
    src = reader.page
    reader.go_to(src + 1)
    reader.scroll.setFocus()
    QTest.keyClick(reader.scroll, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    s = strokes_of(reader)
    notes = reader.annot.store.notes(f"p{reader.page}")
    assert len(s) == 1 and len(notes) == 1 and notes[0].body == "WWW" and notes[0].font_pt == 10
    assert abs(s[0].points[0][0] - 100) < 2 and abs(s[0].points[0][1] - 600) < 2  # 別頁：原位置
    assert reader.pencil.tool == "lasso" and len(lasso.strokes) == 1           # 貼完就選好，可以直接拖
    reader.undo()
    assert not strokes_of(reader) and not reader.annot.store.notes(f"p{reader.page}")
    reader.go_to(src)
    assert reader.paste_ink() and reader.paste_ink()                          # 同頁連貼兩次：一次比一次錯開
    xs = sorted(st.points[0][0] for st in strokes_of(reader))
    assert len(xs) == 3 and abs(xs[1] - xs[0] - 12) < 0.5 and abs(xs[2] - xs[1] - 12) < 0.5
    assert reader.paste_ink(QPointF(400, 300))                                 # 貼在指定位置（選取框中心）
    box = lasso.box
    assert abs(box.center().x() - 400) < 3 and abs(box.center().y() - 300) < 3
    lasso._select([strokes_of(reader)[0]], [])
    reader.cut_ink()
    assert len(strokes_of(reader)) == 3 and not lasso.active()
    QApplication.clipboard().setText("plain text")
    assert not reader.paste_ink()                                              # 剪貼簿不是筆跡：不動


def test_lasso_handwriting_to_textbox(reader, monkeypatch):
    """套索選起手寫 → 右鍵「手寫轉成文字方塊」→ 確認（可以改）→ 手寫換成文字方塊；Ctrl+Z 一次復原。"""
    from notex import inkocr
    from notex.ui import ink_index
    from notex.ui import reader as reader_module

    assert not ink_index.enabled()  # 前瞻功能「搜尋手寫」關著也能用（按了才認）
    words = [{"t": ["拉式"], "b": [100, 590, 150, 612], "l": 0}, {"t": ["轉換"], "b": [155, 590, 200, 612], "l": 0}]
    monkeypatch.setattr(inkocr, "recognizers", lambda refresh=False: ["中文"])
    monkeypatch.setattr(inkocr, "recognize", lambda pages, timeout=0: {k: words for k in pages})
    asked = []
    monkeypatch.setattr(reader, "_ask_text", lambda title, label, text: (asked.append(text), "拉氏轉換")[1])
    reader.pencil.set_tool("pen")
    drag(reader, (100, 600), (200, 600), mods=Qt.KeyboardModifier.ShiftModifier)
    key = f"p{reader.page}"
    before = strokes_of(reader)
    reader.pencil.set_tool("lasso")
    drag(reader, (80, 580), (260, 580), (260, 680), (80, 680))
    assert len(reader.annot.lasso.strokes) == 1
    reader.copy_ink_text()
    assert wait_until(lambda: QApplication.clipboard().text() == "拉式轉換")
    reader.ink_to_textbox()
    assert wait_until(lambda: not strokes_of(reader))
    assert asked == ["拉式轉換"]
    note, = reader.annot.store.notes(key)
    assert note.kind == "textbox" and note.body == "拉氏轉換" and note.color == before[0].color
    assert 8 <= note.font_pt <= 36 and abs(note.x - before[0].bbox()[0]) < 1
    reader.undo()
    assert len(strokes_of(reader)) == 1 and not reader.annot.store.notes(key)
    monkeypatch.setattr(reader_module, "_read_ink", lambda pts: [])  # 認不出字：什麼都不改
    reader.annot.lasso._select(strokes_of(reader), [])
    reader.ink_to_textbox()
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.01)
    assert len(strokes_of(reader)) == 1 and not reader.annot.store.notes(key)


def test_lasso_stays_on_page_and_clears(reader):
    reader.pencil.set_tool("pen")
    drag(reader, (100, 600), (200, 600), mods=Qt.KeyboardModifier.ShiftModifier)
    reader.pencil.set_tool("lasso")
    lasso = reader.annot.lasso
    drag(reader, (150, 600), (150, 600))  # 點一下也能選
    assert len(lasso.strokes) == 1
    drag(reader, (150, 600), (-300, 600))
    assert min(x for x, _ in strokes_of(reader)[0].points) >= 0
    reader.scroll.setFocus()
    QTest.keyClick(reader.scroll, Qt.Key.Key_Escape)
    assert not lasso.active() and reader.pencil.tool == "lasso"
    drag(reader, (50, 600), (50, 600))
    assert lasso.active()
    reader.go_to(reader.page + 1)
    assert not lasso.active()
    reader.go_to(reader.page - 1)


def test_pencil_case_fits_small_window(reader):
    """最小視窗高度：圓點與選項都要點得到。"""
    from notex.ui import pencil_case

    pc = reader.pencil
    for tool in ("shape", "pen", "highlighter"):  # 鋼筆的形狀校正開關最多（5 個）、顏色最多（8 色）
        pc.set_tool(tool)
        for h in (900, 620, 590, 450):  # 450 = 最小視窗 540 扣掉上下工具列
            pc.resize(pc.width(), h)
            last_tool = pc._slot_rect(len(pencil_case.TOOLS) - 1).bottom()
            dots, widths = pc._dot_centers(), pc._width_rects()
            assert dots[0].y() - pc._dot_r() >= last_tool                       # 不蓋到工具
            assert widths[0].top() >= dots[-1].y() + pc._dot_r()                 # 粗細在顏色下面
            assert pc._option_rects()[0][2].top() >= widths[-1].bottom()
            assert pc._option_rects()[-1][2].bottom() <= h
            for d in dots:                                                       # 每顆顏色點下去都是它自己
                assert 0 <= d.x() - pc._dot_r() and d.x() + pc._dot_r() <= pc.width()
                i = dots.index(d)
                want = ("more", "") if i == len(pc._palette()) else ("color", pc._palette()[i])
                assert pc._hit(d) == want
            for i, r in enumerate(widths):
                assert pc._hit(r.center()) == ("width", str(i))


def test_pen_width_and_new_colors_used(reader):
    """選粗、選第 6 色畫一筆：筆跡用的是選的粗細和顏色；設定存起來，下次開還在。"""
    from notex.ui import ink

    pc = reader.pencil
    pc.set_tool("pen")
    pc.resize(pc.width(), 800)
    center = pc._width_rects()[2].center()
    QTest.mouseClick(pc, Qt.MouseButton.LeftButton, pos=center.toPoint())
    QTest.mouseClick(pc, Qt.MouseButton.LeftButton, pos=pc._dot_centers()[5].toPoint())
    drag(reader, (100, 300), (160, 320), (220, 300))
    s = strokes_of(reader)[-1]
    assert s.width == ink.PEN_WIDTHS[2] and s.color == ink.PEN_COLORS[5]
    assert reader.library.setting("stroke_widths")["pen"] == ink.PEN_WIDTHS[2]
    assert reader.library.setting("ink_colors")["pen"].lower() == ink.PEN_COLORS[5].lower()
    pc.set_tool("highlighter")
    QTest.mouseClick(pc, Qt.MouseButton.LeftButton, pos=pc._width_rects()[0].center().toPoint())
    drag(reader, (100, 400), (220, 400))
    assert strokes_of(reader)[-1].width == ink.HIGHLIGHT_WIDTHS[0]
    assert pc.stroke_width("pen") == ink.PEN_WIDTHS[2]                                 # 兩支筆各自記
    pc.set_widths({"pen": ink.PEN_WIDTH, "highlighter": ink.HIGHLIGHT_WIDTH})
    pc.set_colors({"pen": ink.PEN_COLORS[0], "highlighter": ink.HIGHLIGHT_COLORS[0]})


def test_editor_color_swatches_cover_all_colors(reader):
    from notex.ui import ink, notes as notes_mod

    for kind in ("textbox", "sticky"):
        dlg = notes_mod.NoteEditor(Note.new(f"p{reader.page}", kind, 100, 100, "x"), reader, is_new=True)
        want = len(ink.NOTE_COLORS) if kind == "sticky" else len(ink.PEN_COLORS)
        assert len(dlg._swatches) == want
        if kind == "textbox":
            dlg._swatches[6].click()
            assert dlg._color == ink.PEN_COLORS[6] and [b.isChecked() for b in dlg._swatches].count(True) == 1
        else:
            assert len(dlg._ink_swatches) == len(ink.PEN_COLORS)
            dlg._ink_swatches[4].click()
            assert dlg.pad.pen_color == ink.PEN_COLORS[4]
        dlg.reject()


# ---- 截圖標註、錯題本、圖表貼頁面 ---------------------------------------------------
def take_snip(r):
    origin, zoom = r.view_geometry()
    r.last_snip = None
    r._snip_selected(QRect(int(origin.x() + 50 * zoom), int(origin.y() + 60 * zoom), int(200 * zoom), int(100 * zoom)))
    assert wait_until(lambda: r.last_snip is not None, 10)
    return r.last_snip


def test_snip_caption_and_notebook(reader):
    from notex.ui.drawer import SNIPS

    lib = reader.library
    with_caption = take_snip(reader)
    lib.set_setting("snip_caption", False)
    try:
        plain = take_snip(reader)
    finally:
        lib.set_setting("snip_caption", True)
    assert with_caption.width() == plain.width() and with_caption.height() > plain.height() + 10
    snips = reader.snips.snips()
    assert len(snips) >= 2 and all(s.path.exists() for s in snips)
    assert snips[0].page_key == reader.page_key()

    here = reader.page
    reader.go_to(here + 2)
    reader.drawer.show_tab(SNIPS)
    reader.toggle_drawer()
    items = reader.drawer.snips
    assert items.count() == len(snips) and not items.item(0).icon().isNull()
    items.itemClicked.emit(items.item(0))
    assert reader.page == here
    reader._snip_action("done", snips[0].id)
    assert items.item(0).text().startswith("✔")
    for s in snips:
        reader._snip_action("delete", s.id)
    assert items.count() == 0 and not any(s.path.exists() for s in snips)
    assert reader.drawer.stack.currentWidget() is reader.drawer.empty_snips
    reader.drawer.show_tab(0)
    reader.toggle_drawer()


def png_b64(w=400, h=300, color="#2060C0"):
    import base64

    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return base64.b64encode(bytes(buf.data())).decode()


def test_paste_plot_move_and_hide_from_lists(reader):
    reader.pencil.set_tool("lasso")
    reader.paste_to_page(png_b64(), image=True)
    n, = reader.annot.store.notes(f"p{reader.page}")
    from notex.ui import ink

    r = ink.textbox_rect(n, QPointF(0, 0), 1.0)
    assert abs(r.width() / r.height() - 4 / 3) < 0.01
    w, h = reader.page_size_pt()
    assert r.right() <= w and r.bottom() <= h
    shot = reader.canvas.grab().toImage()
    c = canvas_point(reader, (r.center().x(), r.center().y())) * shot.devicePixelRatio()
    assert shot.pixelColor(c).name() == "#2060c0"
    assert reader.drawer.notes.count() == 0                 # 圖片不列進筆記清單
    center = (r.center().x(), r.center().y())
    drag(reader, center, center)
    assert len(reader.annot.lasso.notes) == 1
    reader.annot.lasso.delete()
    assert not reader.annot.store.notes(f"p{reader.page}")
    reader.undo()
    assert len(reader.annot.store.notes(f"p{reader.page}")) == 1


def test_broken_image_note_is_harmless(reader):
    reader.annot.undo.push(SaveNote(Note.new(f"p{reader.page}", "image", 100, 100, "AAAA", w=80)))
    reader.pencil.set_tool("pen")
    assert not reader.canvas.grab().isNull()


# ---- 標籤太多、裁白邊、參考小窗 ------------------------------------------------------
def test_sticky_tabs_never_overlap_and_collapse():
    from notex.ui.ink import sticky_tabs

    def tabs(n, y=800):
        return sticky_tabs([Note.new("p0", "sticky", 10, y, f"第{i}則") for i in range(n)], 600, 842, 0.5)

    for n in (1, 5, 16, 40):
        got = tabs(n)
        rects = [r for _, r in got]
        assert all(not a.intersects(b) for i, a in enumerate(rects) for b in rects[i + 1:])
        assert rects[-1].bottom() <= 842 * 0.5 and rects[0].top() >= 0
        shown = [x for x, _ in got if x.kind == "sticky"]
        if len(shown) < n:
            assert got[-1][0].body == f"+{n - len(shown)}"
        else:
            assert len(shown) == n
    assert len(tabs(40)) < 20


def test_more_tab_opens_notes_list(reader):
    from notex.ui.drawer import NOTES

    for i in range(60):
        reader.annot.store.save_note(Note.new(f"p{reader.page}", "sticky", 100, 400, f"第{i}則"))
    reader.annot._changed(f"p{reader.page}")
    origin, zoom = reader.view_geometry()
    from notex.ui import ink

    out = ink.TAB_OUT if reader.mode == "canvas" else 0
    more, rect = ink.sticky_tabs(reader.annot.store.notes(f"p{reader.page}"), *reader.page_size_pt(), zoom, out=out)[-1]
    tab = reader.annot.tab_at(rect.translated(origin).center(), origin, zoom)
    assert tab.kind == "more" and tab.body == more.body
    reader.annot.hover(tab)
    reader.annot.click_tab(tab)
    assert reader.drawer.isVisible() and reader.drawer.tab == NOTES and reader.drawer.notes.count() == 60
    reader.toggle_drawer()


def test_trim_margins_follows_pages(reader):
    from notex.ui import ink

    reader.go_to(5)
    assert wait_until(lambda: reader.page in reader.fit_images)
    reader.toggle_trim()
    box = ink.content_box(*reader.fit_images[reader.page])
    w, _ = reader.page_size_pt()
    assert box.left() > 40 and box.right() < w - 40           # 範例書四周有 56 point 白邊
    assert reader.mode == "canvas" and reader.zoom > reader._fit_width_zoom() * 1.1
    left = reader.canvas.page_rect().left() + box.left() * reader.zoom - reader.scroll.horizontalScrollBar().value()
    assert abs(left - 10 * reader.zoom) < 2                    # 內容離視窗左邊 10 point
    zoom = reader.zoom
    reader.next_page()
    assert wait_until(lambda: reader.page in reader.fit_images)
    QApplication.processEvents()
    assert reader.trim and abs(reader.zoom - zoom) / zoom < 0.2
    reader.go_to(0)                                            # 內容很窄的頁：有上限
    assert wait_until(lambda: reader.page in reader.fit_images)
    assert reader.zoom < reader._fit_width_zoom() * 1.8
    reader.zoom_by(1.2)
    assert not reader.trim                                     # 自己縮放就離開裁邊模式
    reader.toggle_trim()
    reader.toggle_trim()
    assert not reader.trim
    reader.go_to(0)


def test_trim_blank_page(reader):
    from PySide6.QtGui import QImage

    from notex.ui import ink

    img = QImage(300, 400, QImage.Format.Format_RGB32)
    img.fill(0xFFFFFF)
    assert ink.content_box(img, 1.0) is None


def test_pin_reference_window(reader):
    here = reader.page
    reader.pin_reference()
    assert wait_until(lambda: reader.refs)
    ref = reader.refs[0]
    assert ref.isVisible() and abs(ref.page.width() - ref.viewport().width()) <= 1
    ref.resize(600, 500)
    QApplication.processEvents()
    img = ref.page.image
    assert abs(ref.page.height() / ref.page.width() - img.height() / img.width()) < 0.01
    # 縮放與拖動：放大後出現水平捲軸、拖動會平移；整頁模式整張放得進視窗；符合寬度回到 100%
    ref.step(1)
    ref.step(1)
    QApplication.processEvents()
    assert ref.zoom > 1.5 and ref.page.width() > ref.viewport().width()
    assert ref.label.text() == f"{round(ref.zoom * 100)}%"
    hbar, vbar = ref.scroll.horizontalScrollBar(), ref.scroll.verticalScrollBar()
    hbar.setValue(0)
    vbar.setValue(0)
    vp = ref.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(200, 200))
    QTest.mouseMove(vp, QPoint(120, 140))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(120, 140))
    assert hbar.value() == 80 and vbar.value() == 60
    # 以錨點縮放：錨點底下的那一點留在原處
    anchor = QPoint(150, 150)
    before = ((anchor.x() - ref.page.x()) / ref.page.width(), (anchor.y() - ref.page.y()) / ref.page.height())
    ref.set_zoom(ref.zoom * 1.3, anchor)
    after = ((anchor.x() - ref.page.x()) / ref.page.width(), (anchor.y() - ref.page.y()) / ref.page.height())
    assert abs(before[0] - after[0]) < 0.01 and abs(before[1] - after[1]) < 0.01
    for _ in range(30):
        ref.step(1)
    assert ref.zoom == 6.0 and not ref.btn_in.isEnabled()
    ref.fit_whole()
    QApplication.processEvents()
    assert ref.page.height() <= vp.height() + 1 and ref.page.width() <= vp.width() + 1
    ref.fit_width()
    QApplication.processEvents()
    assert ref.zoom == 1.0 and abs(ref.page.width() - vp.width()) <= 1
    reader.go_to(here + 3)
    ref.btn_go.click()
    assert reader.page == here
    ref.close()
    QApplication.processEvents()
    reader.pin_reference()  # 關掉一個之後再開一個，不會碰到已刪除的物件
    assert wait_until(lambda: any(r is not ref for r in reader.refs))
    reader.close_book()
    assert reader.refs == []


def test_reference_pages_toc_and_dock(reader, env):
    """參考小窗自己換頁（‹ ›、打頁碼、目錄）、停靠到書頁下方再變回浮動。範例書：i–iv 前言，1–4 正文，目錄一章在正文 1。"""
    lib = env[0]
    lib.set_setting("ref_docked", False)
    reader.go_to(0)
    reader.pin_reference()
    assert wait_until(lambda: reader.refs)
    ref = reader.refs[-1]
    assert (ref.index, ref.page_edit.text(), ref.total.text()) == (0, "i", "/ 4")
    assert not ref.btn_prev.isEnabled() and ref.btn_next.isEnabled()

    def flip(action):
        old = ref.page.image
        action()
        assert wait_until(lambda: ref.page.image is not old)

    flip(ref.btn_next.click)
    assert ref.index == 1 and ref.page_edit.text() == "ii" and "ii" in ref.windowTitle()
    ref.page_edit.setText("2")
    flip(lambda: QTest.keyClick(ref.page_edit, Qt.Key.Key_Return))
    assert ref.index == 5 and ref.page_key == "p5"
    ref.page_edit.setText("999")
    QTest.keyClick(ref.page_edit, Qt.Key.Key_Return)  # 找不到：留在原頁，框變紅
    assert ref.index == 5 and "danger" not in ref.page_edit.styleSheet()  # style.sheet 已換成實際顏色
    menu = ref.build_toc_menu()
    chapter = next(a for a in menu.actions() if a.text().startswith("第 1 章"))
    assert chapter.text().endswith("\t1")
    flip(chapter.trigger)
    assert ref.index == 4
    assert reader.page == 0  # 主視窗沒有跟著翻
    ref.btn_go.click()
    assert reader.page == 4
    # 停靠到書頁下方：變成分割區的一部分，書頁變矮；記住這次的選擇
    height = reader.views.height()
    width = ref.page.width()
    ref.btn_dock.click()
    QApplication.processEvents()
    assert ref.docked and ref.parent() is reader.vsplit and ref.isVisible() and not ref.isWindow()
    assert abs(ref.page.width() - width) <= 2 and ref.zoom < 0.6  # 頁面在螢幕上一樣大，不會撐滿整個寬度
    assert reader.views.height() < height - 100 and lib.setting("ref_docked") is True
    assert ref.btn_close.isVisible()
    flip(ref.btn_prev.click)  # 停靠時一樣能翻頁
    assert ref.index == 3
    reader.pin_reference()  # 已經有停靠的：新的浮動
    assert wait_until(lambda: len(reader.refs) == 2)
    second = reader.refs[-1]
    assert not second.docked and second.isWindow()
    second.btn_dock.click()  # 換它停靠，原本的變回浮動
    QApplication.processEvents()
    assert second.docked and not ref.docked and ref.isWindow() and reader.docked_ref() is second
    second.btn_close.click()
    assert reader.refs == [ref] and reader.docked_ref() is None
    assert wait_until(lambda: reader.views.height() > height - 20)  # 書頁拿回高度
    ref.btn_dock.click()
    ref.btn_dock.click()  # 停靠再浮動
    assert not ref.docked and ref.isWindow() and lib.setting("ref_docked") is False
    reader.close_book()
    assert reader.refs == []


def test_reference_follows_ink_on_same_page(reader):
    """主視窗在參考小窗那一頁寫字、復原、換紙色：小窗跟著更新，捲動位置不動；別頁寫字不影響。"""
    from notex.core.annotations import AddStroke, Stroke

    reader.go_to(1)
    assert wait_until(lambda: reader.page in reader.fit_images)
    reader.pin_reference()
    assert wait_until(lambda: reader.refs)
    ref = reader.refs[-1]
    ref.step(1)
    ref.scroll.verticalScrollBar().setValue(120)
    first = ref.page.image

    def dark_pixels(img):
        img = img.scaled(120, 170)
        return sum(1 for y in range(170) for x in range(120) if img.pixelColor(x, y).red() < 60
                   and img.pixelColor(x, y).blue() > 120)

    blue = Stroke.new(reader.page_key(1), "pen", "#1F4FD8", 6.0, [(80 + i * 4, 300 + (i % 2) * 6) for i in range(100)])
    reader.annot.undo.push(AddStroke(blue))
    assert wait_until(lambda: ref.page.image is not first)
    assert dark_pixels(ref.page.image) > dark_pixels(first) + 20       # 藍色的筆跡出現在小窗
    assert ref.scroll.verticalScrollBar().value() == 120 and ref.zoom > 1.2  # 位置、縮放沒動
    with_ink = ref.page.image
    other = Stroke.new(reader.page_key(3), "pen", "#1F4FD8", 6.0, [(80, 300), (300, 320)])
    reader.annot.undo.push(AddStroke(other))
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.01)
    assert ref.page.image is with_ink                                  # 別頁寫字：不重畫
    reader.annot.undo.undo()
    reader.annot.undo.undo()
    assert wait_until(lambda: dark_pixels(ref.page.image) < dark_pixels(with_ink) - 20)  # 復原：筆跡消失
    before = ref.page.image.pixelColor(5, 5)
    reader.set_page_tint("night")
    assert wait_until(lambda: ref.page.image.pixelColor(5, 5) != before)  # 換紙色也跟著換
    reader.set_page_tint("white")
    reader.close_book()


# ---- 形狀校正、便利貼手寫、上下頁按鈕 ------------------------------------------------
def draw(r, pts, tool="pen"):
    annot = r.annot
    o, z = r.canvas.page_rect().topLeft(), r.zoom
    annot.press(tool, QPointF(canvas_point(r, pts[0])), o, z)
    for pt in pts[1:]:
        annot.move(tool, QPointF(canvas_point(r, pt)), o, z)
    annot.release(tool, QPointF(canvas_point(r, pts[-1])), o, z)


def wobbly_circle(cx, cy, rad, n=60):
    import math

    return [(cx + rad * math.cos(t) + 2 * math.sin(5 * t), cy + rad * math.sin(t) + 1.5 * math.cos(3 * t))
            for t in (2 * math.pi * i / n * 1.04 for i in range(n + 1))]


def test_pen_shape_correction_and_undo(reader):
    import math

    reader.pencil.set_tool("pen")
    reader.pencil.set_snap(set())
    key = f"p{reader.page}"
    draw(reader, wobbly_circle(200, 200, 60))
    raw, = reader.annot.store.strokes(key)            # 開關都關：保持手繪
    reader.undo()
    reader.pencil.toggle_snap("all")                  # 一鍵全開
    assert reader.pencil.snap == {"line", "circle", "ellipse", "rect"}
    assert reader.library.setting("pen_snap") == ["circle", "ellipse", "line", "rect"]
    draw(reader, wobbly_circle(200, 200, 60))
    s, = reader.annot.store.strokes(key)
    cx = sum(p[0] for p in s.points[:-1]) / (len(s.points) - 1)
    cy = sum(p[1] for p in s.points[:-1]) / (len(s.points) - 1)
    radii = [math.dist(p, (cx, cy)) for p in s.points]
    assert max(radii) - min(radii) < 0.5                     # 變成正圓
    reader.undo()                                            # 第一次復原：回到手繪的樣子
    back, = reader.annot.store.strokes(key)
    assert len(back.points) == len(raw.points)
    reader.undo()
    assert reader.annot.store.strokes(key) == []
    # 直線：歪歪的橫線拉直
    draw(reader, [(100 + i * 10, 300 + (i % 3) * 0.8) for i in range(21)])
    s, = reader.annot.store.strokes(key)
    assert len(s.points) == 2 and s.points[0][1] == s.points[1][1]
    reader.undo()
    reader.undo()
    # 太小的（寫字的 o）不校正
    draw(reader, wobbly_circle(300, 400, 4))
    s, = reader.annot.store.strokes(key)
    assert len(s.points) > 10
    reader.undo()
    reader.pencil.toggle_snap("all")                         # 再按一次：全關
    assert reader.pencil.snap == set()


def test_snap_switch_click_in_pencil_case(reader):
    reader.pencil.set_tool("pen")
    reader.pencil.set_snap(set())
    rects = {v: r for v, _, r in reader.pencil._option_rects()}
    QTest.mouseClick(reader.pencil, Qt.MouseButton.LeftButton, pos=rects["circle"].center().toPoint())
    assert reader.pencil.snap == {"circle"}
    QTest.mouseClick(reader.pencil, Qt.MouseButton.LeftButton, pos=rects["all"].center().toPoint())
    assert reader.pencil.snap == {"line", "circle", "ellipse", "rect"}
    reader.pencil.set_tool("highlighter")                     # 螢光筆共用同一組開關
    assert [v for v, _, _ in reader.pencil._option_rects()][-1] == "all"
    reader.pencil.set_snap(set())


def test_sticky_handwriting_saved_and_shown(reader, monkeypatch):
    from notex.ui import notes as notes_mod

    note = Note.new(f"p{reader.page}", "sticky", 100, 120, "")
    dlg = notes_mod.NoteEditor(note, reader, is_new=True, snap={"line"})
    pad = dlg.pad
    pad.show()
    a, b = QPoint(20, 40), QPoint(200, 44)
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, pos=a)
    for x in range(30, 200, 10):
        QTest.mouseMove(pad, QPoint(x, 40 + (x // 10) % 3))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, pos=b)
    assert len(pad.strokes) == 1 and len(pad.strokes[0]["p"]) == 2   # 手寫板也套用直線校正
    vals = dlg.values()
    assert vals["ink"] and not vals["body"]
    dlg.deleteLater()
    for k, v in vals.items():
        setattr(note, k, v)
    reader.annot.undo.push(SaveNote(note))
    saved, = [n for n in reader.annot.store.notes(f"p{reader.page}") if n.id == note.id]
    assert saved.ink == note.ink and saved.title == "（手寫）" and not saved.is_blank()
    card = notes_mod.NoteCard(reader.views)
    card.set_note(saved)
    plain = notes_mod.NoteCard(reader.views)
    plain.set_note(Note.new("p0", "sticky", 0, 0, "一行字"))
    assert card.height() >= 40 and card._layout is None and card._ink
    card.deleteLater()
    plain.deleteLater()


def test_page_buttons(reader):
    reader.go_to(0)
    assert not reader.bottom.btn_prev.isEnabled() and reader.bottom.btn_next.isEnabled()
    reader.bottom.btn_next.click()
    assert wait_until(lambda: reader.page == 1 and not reader.curl.isAnimating(), 10)
    assert reader.bottom.btn_prev.isEnabled()
    reader.bottom.btn_prev.click()
    assert wait_until(lambda: reader.page == 0 and not reader.curl.isAnimating(), 10)
    reader.go_to(reader.page_count() - 1)
    assert not reader.bottom.btn_next.isEnabled()


def test_rect_select(reader):
    """方形選取：框住的選到，框外的沒選到；選到後照樣能拖曳移動。"""
    reader.pencil.set_tool("pen")
    drag(reader, (100, 600), (200, 600), mods=Qt.KeyboardModifier.ShiftModifier)
    drag(reader, (100, 700), (200, 700), mods=Qt.KeyboardModifier.ShiftModifier)
    inside, outside = strokes_of(reader)
    reader.pencil.set_tool("lasso")
    pc = reader.pencil
    pc.resize(pc.width(), 800)
    rect_option = next(r for value, _, r in pc._option_rects() if value == "rect")
    QTest.mouseClick(pc, Qt.MouseButton.LeftButton, pos=rect_option.center().toPoint())
    assert pc.option("lasso") == "rect"
    lasso = reader.annot.lasso
    drag(reader, (80, 570), (150, 600), (220, 640))        # 拖的路徑歪歪的也沒關係：只看起點和終點
    assert len(lasso.loop or []) == 0 and [s.id for s in lasso.strokes] == [inside.id]
    drag(reader, (150, 600), (150, 650))
    moved = {s.id: s for s in strokes_of(reader)}
    assert abs(moved[inside.id].points[0][1] - 650) < 2 and abs(moved[outside.id].points[0][1] - 700) < 2
    drag(reader, (220, 720), (80, 560))                     # 由右下往左上拖也可以
    assert {s.id for s in lasso.strokes} == {inside.id, outside.id}
    pc.options["lasso"] = "free"


# ---- 調色盤與粗細拉桿 ------------------------------------------------------------
def open_picker(pc):
    pc.resize(pc.width(), 800)
    QTest.mouseClick(pc, Qt.MouseButton.LeftButton, pos=pc._dot_centers()[-1].toPoint())
    assert pc.picker is not None and pc.picker.isVisible()
    return pc.picker


def test_picker_any_color_and_width(reader):
    """「＋」打開調色盤：點色域換顏色、拉桿換粗細，畫出來的筆跡就是那個顏色與粗細；關掉後進最近用過，重開還在。"""
    from notex.ui import ink

    pc = reader.pencil
    pc.set_tool("pen")
    picker = open_picker(pc)
    field = picker.field
    QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=QPoint(int(field.width() * 0.6), field.height() - 4))  # 色相
    QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=QPoint(200, 30))                                       # 鮮豔
    chosen = picker.color()
    assert chosen not in (c.lower() for c in ink.PEN_COLORS) and pc.color("pen") == chosen
    picker.slider.setValue(picker.slider.maximum())
    assert pc.stroke_width("pen") == 8.0 and picker.width_label.text() == "8.0 pt"
    picker.hex.setText("#12ab34")
    picker.hex.editingFinished.emit()
    assert pc.color("pen") == "#12ab34"
    picker.hex.setText("不是色碼")
    picker.hex.editingFinished.emit()
    assert pc.color("pen") == "#12ab34" and picker.hex.text() != "不是色碼"
    picker.close()
    QApplication.processEvents()
    assert pc.picker is None and pc.recent["pen"][0] == "#12ab34"
    assert reader.library.setting("recent_colors")["pen"][0] == "#12ab34"
    assert pc._custom()                                       # 「＋」那顆塗成自訂色
    drag(reader, (100, 300), (200, 330))
    s = strokes_of(reader)[-1]
    assert s.color == "#12ab34" and s.width == 8.0
    # 再開一次：最近用過的點一下就換回來
    pc.set_colors({"pen": ink.PEN_COLORS[1]})
    picker = open_picker(pc)
    assert len(picker._recent_buttons) == 1
    QTest.mouseClick(picker._recent_buttons[0], Qt.MouseButton.LeftButton)
    assert pc.color("pen") == "#12ab34"
    picker.close()
    pc.set_widths({"pen": ink.PEN_WIDTH})
    pc.set_colors({"pen": ink.PEN_COLORS[0]})


def test_highlighter_picker_stays_light(reader):
    """螢光筆選不到會蓋住字的深色：色域最下面也夠淺，打深色色碼會被調淺並提示。"""
    from PySide6.QtGui import QColor

    from notex.ui import ink

    pc = reader.pencil
    pc.set_tool("highlighter")
    picker = open_picker(pc)
    field = picker.field
    QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=QPoint(field.width() - 1, 139))   # 方塊右下角＝最深
    assert QColor(pc.color("highlighter")).lightnessF() >= ink.HIGHLIGHT_MIN_L - 0.01
    picker.hex.setText("#101060")
    picker.hex.editingFinished.emit()
    got = QColor(pc.color("highlighter"))
    assert got.lightnessF() >= ink.HIGHLIGHT_MIN_L - 0.01 and picker.note.text()
    assert abs(got.hslHueF() - QColor("#101060").hslHueF()) < 0.02             # 色相不變
    picker.slider.setValue(0)
    assert pc.stroke_width("highlighter") == 3.0
    picker.close()
    pc.set_widths({"highlighter": ink.HIGHLIGHT_WIDTH})
    pc.set_colors({"highlighter": ink.HIGHLIGHT_COLORS[0]})


def test_text_tool_picker_has_no_width(reader):
    pc = reader.pencil
    pc.set_tool("text")
    picker = open_picker(pc)
    assert picker.slider is None
    picker.close()
    pc.set_tool("hand")
    assert pc._dot_centers() == []                              # 沒有顏色的工具也沒有「＋」


def test_settings_load_and_migrate():
    from notex.ui import ink
    from notex.ui.pencil_case import PencilCase

    pc = PencilCase()
    # 舊版存的是細中粗的索引
    pc.set_widths(PencilCase.widths_from_settings(None, {"pen": 2, "highlighter": 0}), notify=False)
    assert pc.widths == {"pen": ink.PEN_WIDTHS[2], "highlighter": ink.HIGHLIGHT_WIDTHS[0]}
    # 新版存 point；超出範圍、壞掉的值不採用或拉回範圍
    pc.set_widths(PencilCase.widths_from_settings({"pen": 99, "highlighter": "x"}, {"pen": 0}), notify=False)
    assert pc.widths["pen"] == 8.0 and pc.widths["highlighter"] == ink.HIGHLIGHT_WIDTHS[0]
    pc.set_widths({"pen": float("nan"), "highlighter": True}, notify=False)
    assert pc.widths["pen"] == 8.0
    pc.set_colors({"pen": "#ABCDEF", "highlighter": "#000000", "text": "紅色", "shape": 3}, notify=False)
    assert pc.colors["pen"] == "#abcdef" and pc.colors["text"] == ink.PEN_COLORS[0]
    from PySide6.QtGui import QColor

    assert QColor(pc.colors["highlighter"]).lightnessF() >= ink.HIGHLIGHT_MIN_L - 0.01
    pc.set_recent({"pen": ["#111111", "壞的", 5] + ["#222222"] * 20, "highlighter": "不是清單"})
    assert pc.recent["pen"][0] == "#111111" and len(pc.recent["pen"]) <= 8 and pc.recent["highlighter"] == []


def test_highlighter_safe():
    from PySide6.QtGui import QColor

    from notex.ui import ink

    for c in ink.HIGHLIGHT_COLORS:                              # 預設色本來就夠淺，不會被改
        assert ink.highlighter_safe(c) == c.lower()
    for dark in ("#000000", "#C62828", "#1A4FA0", "#333300"):
        assert QColor(ink.highlighter_safe(dark)).lightnessF() >= ink.HIGHLIGHT_MIN_L - 0.01
    assert ink.highlighter_safe("亂打") == ink.HIGHLIGHT_COLORS[0].lower()


def test_width_slider_mapping():
    from notex.ui.ink_picker import WIDTH_RANGE, slider_to_width, width_to_slider

    for kind, (lo, hi) in WIDTH_RANGE.items():
        assert slider_to_width(0, kind) == lo and slider_to_width(200, kind) == hi
        for w in (lo, 1.4, 11.0, hi):
            w = min(max(w, lo), hi)
            assert abs(slider_to_width(width_to_slider(w, kind), kind) - w) <= max(0.1, w * 0.02)


# ---- 快取圖層（寫字不隨筆數變慢） ------------------------------------------------------
def view_pixels(r, layer: bool):
    import numpy as np

    r.canvas.use_layer = layer
    img = r.scroll.viewport().grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    r.canvas.use_layer = True
    rows = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    return rows[:, : img.width() * 4].copy()  # 複製：img 離開這個函式就釋放了


def same_as_direct(r) -> bool:
    """用快取圖層畫出來的畫面和每次全部重畫的一樣（容許反鋸齒的一點點差）。"""
    import numpy as np

    a, b = view_pixels(r, True).astype(int), view_pixels(r, False).astype(int)
    if a.shape != b.shape:
        return False
    bad = np.abs(a - b) > 24
    if np.mean(bad) < 0.0005:
        return True
    ys, xs = np.nonzero(bad)
    print(f"快取圖層和直接畫不一樣：{np.mean(bad):.4%}，範圍 x {xs.min() // 4}–{xs.max() // 4}、y {ys.min()}–{ys.max()}，"
          f"快取範圍 {r.canvas._layer_cache.region if r.canvas._layer_cache else None}，"
          f"捲軸 {r.scroll.horizontalScrollBar().value()},{r.scroll.verticalScrollBar().value()}")
    if os.environ.get("NOTEX_LAYER_DEBUG"):   # 存兩張圖到 spikes/out 方便比對
        out = ROOT / "spikes" / "out"
        for layer in (True, False):
            r.canvas.use_layer = layer
            r.scroll.viewport().grab().save(str(out / f"layer_debug_{'cache' if layer else 'direct'}.png"))
        r.canvas.use_layer = True
    return False


def test_layer_matches_direct_paint(reader):
    """快取圖層：畫面和以前每次全部重畫一樣；新增、還原、換紙色、捲動、放大後都馬上跟著變，不會看到舊的。"""

    r = reader
    r.set_zoom(r._fit_page_zoom(), allow_curl=False)
    QApplication.processEvents()
    r.pencil.set_tool("pen")
    drag(r, (80, 120), (200, 160), (300, 140))
    r.pencil.set_tool("highlighter")
    drag(r, (60, 200), (400, 200))
    assert same_as_direct(r)
    assert r.canvas._layer_cache is not None
    before = view_pixels(r, True)
    r.pencil.set_tool("pen")
    drag(r, (100, 400), (300, 450))                       # 快取已經有了：新的一筆要出現
    import numpy as np

    assert not np.array_equal(before, view_pixels(r, True)) and same_as_direct(r)
    r.undo()
    assert np.array_equal(before, view_pixels(r, True)) or same_as_direct(r)
    assert same_as_direct(r)
    r.set_page_tint("night")
    assert same_as_direct(r)
    r.set_page_tint("white")
    r.set_zoom(r._fit_page_zoom() * 2.2, allow_curl=False)
    QApplication.processEvents()
    bar = r.scroll.verticalScrollBar()
    for v in (0, bar.maximum() // 3, bar.maximum()):      # 捲到快取範圍外：重建
        bar.setValue(v)
        assert same_as_direct(r)


def test_layer_while_moving_ink(reader):
    """擦、拖、套索搬動時，被動到的那筆要從快取圖上拿掉（不然看起來會有兩筆），放開後又要出現在新位置。"""
    r = reader
    r.set_zoom(r._fit_page_zoom(), allow_curl=False)
    r.pencil.set_tool("pen")
    drag(r, (100, 300), (200, 330))
    r.pencil.set_tool("lasso")
    r.pencil.options["lasso"] = "rect"
    drag(r, (80, 280), (230, 360))
    QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, canvas_point(r, (150, 315)))
    r.annot.move("lasso", QPointF(canvas_point(r, (250, 415))), r.canvas.page_rect().topLeft(), r.zoom)
    assert same_as_direct(r)
    QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, canvas_point(r, (250, 415)))
    assert same_as_direct(r)
    r.pencil.options["lasso"] = "free"
    r.pencil.set_tool("eraser")
    QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, canvas_point(r, (250, 415)))
    r.annot.move("eraser", QPointF(canvas_point(r, (300, 430))), r.canvas.page_rect().topLeft(), r.zoom)
    assert same_as_direct(r)
    QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, canvas_point(r, (300, 430)))
    assert same_as_direct(r)


def test_layer_partial_repaint(reader, monkeypatch):
    """劃記變了只重畫那一小塊：結果仍和全部重畫一樣（螢光筆要在鋼筆底下、文字方塊在最上面），而且真的只重畫一小塊。"""
    r = reader
    r.set_zoom(r._fit_page_zoom(), allow_curl=False)
    QApplication.processEvents()
    r.pencil.set_tool("pen")
    for i in range(12):
        drag(r, (60 + i * 30, 100), (80 + i * 30, 500))
    assert same_as_direct(r)
    L = r.canvas._layer_cache
    areas = []
    real = r.canvas._repaint
    monkeypatch.setattr(r.canvas, "_repaint", lambda L_, a, rr: (areas.append(a), real(L_, a, rr)))
    r.pencil.set_tool("highlighter")
    drag(r, (40, 300), (450, 300))                       # 疊在鋼筆上：重畫時螢光筆要畫在鋼筆底下
    assert same_as_direct(r)
    assert r.canvas._layer_cache is L                    # 沒有整張重建
    region = L.region.width() * L.region.height()
    assert areas and sum(a.width() * a.height() for a in areas) < region * 0.2
    areas.clear()
    note = Note.new(f"p{r.page}", "textbox", 100, 250, "快取圖層\n文字方塊")
    r.annot.undo.push(SaveNote(note))
    assert same_as_direct(r)
    moved = Note(**{**note.__dict__, "x": 300.0, "y": 600.0})
    r.annot.undo.push(SaveNote(moved))
    assert same_as_direct(r)
    r.undo()
    r.undo()
    assert same_as_direct(r)
    assert sum(a.width() * a.height() for a in areas) < region * 0.5
    # 局部擦除進行中：每一格都對
    r.pencil.set_tool("eraser")
    r.pencil.options["eraser"] = "part"
    QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, canvas_point(r, (50, 200)))
    for x in range(50, 400, 35):
        r.annot.move("eraser", QPointF(canvas_point(r, (x, 210))), r.canvas.page_rect().topLeft(), r.zoom)
        assert same_as_direct(r)
    QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, canvas_point(r, (400, 210)))
    assert same_as_direct(r)
    r.undo()
    assert same_as_direct(r)
    r.pencil.options["eraser"] = "stroke"


def test_layer_scroll_steps(reader):
    """放大後一小格一小格地捲（上下左右）：舊圖挪過去、只補露出來的那條，接縫看不出來；捲到一半寫字也對。"""
    r = reader
    r.pencil.set_tool("pen")
    r.set_zoom(r._fit_page_zoom(), allow_curl=False)
    for i in range(10):
        drag(r, (40 + i * 50, 60), (90 + i * 50, 780))
    r.set_zoom(r._fit_page_zoom() * 2.6, allow_curl=False)
    QApplication.processEvents()
    vbar, hbar = r.scroll.verticalScrollBar(), r.scroll.horizontalScrollBar()
    vbar.setValue(0)
    hbar.setValue(0)
    for step in range(14):
        vbar.setValue(vbar.value() + 97)
        if step % 3 == 0:
            hbar.setValue(hbar.value() + 61)
        assert same_as_direct(r), step
    drag(r, (200, 300), (260, 330))
    assert same_as_direct(r)
    for _ in range(6):
        vbar.setValue(vbar.value() - 143)
        hbar.setValue(hbar.value() - 40)
        assert same_as_direct(r)
