"""頁邊延伸：原書內容不動，右側／下方多出方格紙；可以寫、截圖、匯出，有東西時不會被收掉。"""

import sys
import time
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from notex.core.annotations import AnnotationStore, Note, Stroke
from notex.core.library import Library
from notex.render.export import export_pdf
from notex.ui.export import build_job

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
def reader(tmp_path):
    from notex.render.client import RenderClient
    from notex.ui.reader import ReaderWindow

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    lib = Library(tmp_path / "lib")
    book = lib.add_file(build(tmp_path / "書.pdf", pages=8))
    lib.finish_import(book.id, 8)
    client = RenderClient()
    r = ReaderWindow(lib, client)
    r.resize(1000, 800)
    r.show()
    assert r.open_book(lib.get(book.id))
    r.go_to(5)
    assert wait_until(lambda: r.page in r.fit_images)
    yield r
    if r.book is not None:
        r.close_book()
    r.close()
    client.shutdown()
    lib.close()


def is_grid_paper(color: QColor) -> bool:
    return color.green() >= color.red() and color != QColor("white")


def test_extend_write_snip_and_collapse(reader):
    w, h = reader.page_size_pt()
    before, before_scale = reader.fit_images[5]
    reader.toggle_extension("right")
    reader.toggle_extension("bottom")
    assert reader.page_size_pt() == (pytest.approx(w * 1.6), pytest.approx(h * 1.5)) and reader.page == 5
    assert reader.page_size_pt(4) == (w, h)                       # 別頁不受影響
    assert wait_until(lambda: 5 in reader.fit_images)
    img, scale = reader.fit_images[5]
    assert abs(img.width() - w * 1.6 * scale) <= 1 and abs(img.height() - h * 1.5 * scale) <= 1
    assert is_grid_paper(img.pixelColor(int(w * 1.3 * scale), int(h * 0.31 * scale)))
    from notex.ui.ink import content_box

    crop = img.copy(0, 0, int(w * scale), int(h * scale))         # 原書內容還在左上角，大小不變
    a, b = content_box(crop, scale), content_box(before, before_scale)
    assert abs(a.left() - b.left()) < 3 and abs(a.top() - b.top()) < 3 and abs(a.right() - b.right()) < 3

    key = reader.page_key()
    store = reader.annot.store
    for clip_w in (w * 0.9, w * 1.1):                             # 截圖跨過交界、整塊在延伸區
        reader.last_snip = None
        origin, zoom = reader.view_geometry()
        reader._snip_selected(QRect(int(origin.x() + clip_w * zoom), int(origin.y() + 50 * zoom),
                                    int(150 * zoom), int(90 * zoom)))
        assert wait_until(lambda: reader.last_snip is not None)
        assert reader.last_snip.width() / reader.last_snip.height() > 1.2

    stroke = Stroke.new(key, "pen", "#C0282D", 2, [(w * 1.2, 100), (w * 1.3, 160)])
    store.add_stroke(stroke)
    reader.annot.reset_cache()
    reader.toggle_extension("right")                              # 上面有筆跡：不收
    assert reader.extension()[0] > 0
    store.delete_stroke(stroke)
    reader.annot.reset_cache()
    reader.toggle_extension("right")
    reader.toggle_extension("bottom")
    assert reader.extension() == (0, 0) and reader.page_size_pt() == (w, h)


def test_zoomed_in_extension_is_sharp(reader):
    reader.toggle_extension("right")
    assert wait_until(lambda: 5 in reader.fit_images)
    reader.set_zoom(reader._fit_width_zoom() * 8)
    reader.scroll.horizontalScrollBar().setValue(reader.scroll.horizontalScrollBar().maximum())
    reader.hires = None
    reader._request_hires()
    assert wait_until(lambda: reader.hires is not None and reader.hires.get("image") is not None)
    hi = reader.hires
    x0, y0, x1, y1 = hi["clip"]
    assert abs(hi["image"].width() - (x1 - x0) * hi["scale"]) <= 2
    assert not reader.canvas.grab(QRect(0, 0, 400, 300)).isNull()


def test_extension_survives_reopen(reader):
    reader.toggle_extension("right")
    book_id, size = reader.book.id, reader.page_size_pt()
    reader.close_book()
    assert reader.open_book(reader.library.get(book_id))
    reader.go_to(5)
    assert reader.page_size_pt() == size


def test_curl_does_not_stretch_other_shapes():
    from notex.ui.page_curl import fit_into, same_shape

    wide = QImage(800, 600, QImage.Format.Format_RGB32)
    wide.fill(QColor("white"))
    tall = QImage(500, 700, QImage.Format.Format_RGB32)
    assert not same_shape(wide, tall)
    out = fit_into(wide, 500 / 700)
    assert same_shape(out, tall)
    white = [(x, y) for x in range(0, out.width(), 10) for y in range(0, out.height(), 10)
             if out.pixelColor(x, y) == QColor("white")]
    ys = [y for _, y in white]
    assert out.width() == 800 and 580 <= max(ys) - min(ys) <= 600


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [False, True])
def test_exported_extension(tmp_path, rotation, crop):
    """匯出後：看到的原書內容留在左上角，延伸區的筆跡與方格紙落在右側／下方。"""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.draw_rect(pymupdf.Rect(100, 150, 160, 180), fill=(0, 0, 0))
    if crop:
        page.set_cropbox(pymupdf.Rect(20, 30, 380, 560))
    page.set_rotation(rotation)
    doc.save(tmp_path / "a.pdf")
    lib = Library(tmp_path / "lib")
    b = lib.add_file(tmp_path / "a.pdf")
    lib.finish_import(b.id, 1)
    src = pymupdf.open(tmp_path / "a.pdf")[0]
    w, h = src.rect.width, src.rect.height
    lib.extend_page(b.id, "p0", 200, 100)
    store = AnnotationStore(lib, b.id)
    store.add_stroke(Stroke.new("p0", "pen", "#FF0000", 4, [(w + 50, 40), (w + 120, 40)]))
    store.save_note(blue_note(30, h + 40))
    info = {"page_count": 1, "sizes": [[w, h]], "labels": ["1"]}
    export_pdf(build_job(lib, b, info, tmp_path / "out.pdf"))
    out = pymupdf.open(tmp_path / "out.pdf")[0]
    assert out.rect.width == pytest.approx(w + 200) and out.rect.height == pytest.approx(h + 100)
    old, new = src.get_pixmap(), out.get_pixmap(clip=pymupdf.Rect(0, 0, w, h))
    diff = [(x, y) for x in range(0, int(w) - 1, 4) for y in range(0, int(h) - 1, 4) if old.pixel(x, y) != new.pixel(x, y)]
    assert len(diff) <= 12, diff[:20]                                              # 原本那塊一模一樣（邊緣可有取整誤差）
    full = out.get_pixmap()
    assert full.pixel(int(w + 80), 40)[:3] == (255, 0, 0)
    assert full.pixel(int(w + 195), int(h + 95))[1] > 200          # 右下角是方格紙，不是黑的或透明
    assert blue_box(out) == pytest.approx((30, h + 40, 50, h + 50), abs=1.5)
    lib.close()


def blue_box(page):
    pix = page.get_pixmap()
    pts = [(x, y) for x in range(pix.width) for y in range(pix.height) if pix.pixel(x, y)[:3] == (0, 0, 255)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def blue_note(x, y) -> Note:
    """20×10 point 的藍色圖片（位置比文字好量）。"""
    import base64

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20))
    pix.set_rect(pix.irect, (0, 0, 255))
    return Note.new("p0", "image", x, y, base64.b64encode(pix.tobytes("png")).decode(), w=20)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_image_lands_right_on_cropped_rotated_page(tmp_path, rotation):
    """沒有延伸也要對：PyMuPDF 在裁切又旋轉的頁面直接 insert_image 會跑位。"""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.set_cropbox(pymupdf.Rect(20, 30, 380, 560))
    page.set_rotation(rotation)
    doc.save(tmp_path / "a.pdf")
    lib = Library(tmp_path / "lib")
    b = lib.add_file(tmp_path / "a.pdf")
    lib.finish_import(b.id, 1)
    AnnotationStore(lib, b.id).save_note(blue_note(60, 80))
    info = {"page_count": 1, "sizes": [[page.rect.width, page.rect.height]], "labels": ["1"]}
    export_pdf(build_job(lib, b, info, tmp_path / "out.pdf"))
    out = pymupdf.open(tmp_path / "out.pdf")
    assert out[0].rotation == rotation and blue_box(out[0]) == pytest.approx((60, 80, 80, 90), abs=1.5)
    lib.close()
