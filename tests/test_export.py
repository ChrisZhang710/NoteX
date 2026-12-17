"""匯出含劃記的 PDF：頁序、註解、文字方塊位置、旋轉頁、印刷頁碼、失敗時不留殘檔。"""

import sys
import time
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtWidgets import QApplication

from notex.core.annotations import AnnotationStore, Note, Stroke
from notex.core.library import Library
from notex.render.export import export_pdf
from notex.ui.export import PdfExporter, build_job

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def book(tmp_path):
    """8 頁的書：第 6 頁（頁序 5）旋轉 90 度，頁序 4 後面插一張方格紙。"""
    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    doc = pymupdf.open(build(tmp_path / "raw.pdf", pages=8))
    doc[5].set_rotation(90)
    doc.save(tmp_path / "書.pdf")
    doc.close()
    lib = Library(tmp_path / "lib")
    b = lib.add_file(tmp_path / "書.pdf")
    lib.finish_import(b.id, 8)
    grid = lib.insert_page(b.id, "p4")
    yield lib, lib.get(b.id), grid.key
    lib.close()


def info_of(book):
    doc = pymupdf.open(book.file_path)
    return {"page_count": doc.page_count, "sizes": [[p.rect.width, p.rect.height] for p in doc],
            "labels": [p.get_label() or str(p.number + 1) for p in doc]}


def dark_box(page, clip):
    """clip 內有顏色（不是白紙）的範圍，PDF point、看到的座標。"""
    pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=clip, alpha=False)
    pts = [(x, y) for y in range(pix.height) for x in range(pix.width) if min(pix.pixel(x, y)) < 160]
    assert pts, "這個範圍裡什麼都沒有"
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return clip[0] + min(xs) / 2, clip[1] + min(ys) / 2, clip[0] + max(xs) / 2, clip[1] + max(ys) / 2


def test_export_contents(book, tmp_path):
    lib, b, grid = book
    store = AnnotationStore(lib, b.id)
    store.add_stroke(Stroke.new("p4", "pen", "#C0282D", 2, [(60, 700), (200, 700), (200, 740)]))
    store.add_stroke(Stroke.new("p4", "highlighter", "#FFE14D", 11, [(60, 100), (300, 100)]))
    store.add_stroke(Stroke.new(grid, "pen", "#1A3C8B", 2, [(100, 100)]))  # 只點一下
    store.save_note(Note.new("p4", "sticky", 300, 300, "重點\n$x^2$"))
    dest = tmp_path / "out.pdf"
    export_pdf(build_job(lib, b, info_of(b), dest))
    out = pymupdf.open(dest)
    assert out.page_count == 9
    kinds = sorted(a.type[1] for a in out[4].annots())
    assert kinds == ["Ink", "Ink", "Text"]
    assert next(a for a in out[4].annots() if a.type[1] == "Text").info["content"] == "重點\n$x^2$"
    assert len(list(out[5].annots())) == 1 and out[5].get_text().strip() == ""  # 方格紙頁
    assert out[6].rotation == 90                                                  # 後面的原書頁沒有錯位
    src = pymupdf.open(b.file_path)
    assert [out[i].get_label() for i in (0, 4, 6)] == [src[i].get_label() for i in (0, 4, 5)]
    assert out[5].get_label() == src[4].get_label() + "+"
    assert out.get_toc() == src.get_toc()
    x0, y0, x1, y1 = dark_box(out[4], (40, 690, 230, 760))
    assert abs(x0 - 59) < 3 and abs(x1 - 201) < 3 and abs(y0 - 699) < 3 and abs(y1 - 741) < 3


@pytest.mark.parametrize("key,index", [("p4", 4), ("p5", 6)])
def test_text_and_ink_land_where_seen(book, tmp_path, key, index):
    """一般頁與旋轉頁：文字方塊與筆跡都要落在看到的位置，而且文字是橫的。"""
    lib, b, _ = book
    w, h = info_of(b)["sizes"][int(key[1:])]
    store = AnnotationStore(lib, b.id)
    y = h - 60
    store.save_note(Note.new(key, "textbox", 60, y, "WWWWWWWW\nW", font_pt=12, color="#1A1A1A"))
    store.add_stroke(Stroke.new(key, "pen", "#1A1A1A", 2, [(w - 150, y), (w - 60, y)]))
    dest = tmp_path / "out.pdf"
    export_pdf(build_job(lib, b, info_of(b), dest))
    page = pymupdf.open(dest)[index]
    assert (round(page.rect.width), round(page.rect.height)) == (round(w), round(h))
    x0, y0, x1, y1 = dark_box(page, (50, y - 8, 250, y + 50))
    assert abs(x0 - 60) < 6 and abs(y0 - y) < 8
    mid = (y0 + y1) / 2  # 第一行長、第二行只有一個字而且靠左：上下顛倒或左右相反都會被抓到
    top, bottom = dark_box(page, (50, y - 2, 250, mid)), dark_box(page, (50, mid + 2, 250, y + 50))
    assert top[2] - top[0] > 4 * (bottom[2] - bottom[0]) and abs(bottom[0] - top[0]) < 3
    x0, y0, x1, y1 = dark_box(page, (w - 170, y - 2, w - 40, y + 10))  # 再往上就碰到內文了
    assert abs(x0 - (w - 151)) < 3 and abs(x1 - (w - 59)) < 3 and abs(y0 - y) < 3


def test_exporter_process_and_failure(book, tmp_path):
    lib, b, _ = book
    ex = PdfExporter()
    got = []
    ex.finished.connect(lambda d: got.append(("ok", d)))
    ex.failed.connect(lambda m: got.append(("fail", m)))

    def run(job):
        got.clear()
        ex.start(job)
        with pytest.raises(RuntimeError):
            ex.start(job)
        deadline = time.time() + 60
        while not got and time.time() < deadline:
            QApplication.processEvents()
            time.sleep(0.02)
        return got[0]

    dest = tmp_path / "out.pdf"
    job = build_job(lib, b, info_of(b), dest)
    assert run(job) == ("ok", str(dest)) and dest.exists()
    before = dest.read_bytes()
    job["src"] = str(tmp_path / "不存在.pdf")
    assert run(job)[0] == "fail"
    assert dest.read_bytes() == before and not Path(str(dest) + ".part").exists()
    assert not ex.is_busy()


def test_pasted_plot_is_exported(book, tmp_path):
    import base64

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20))
    pix.set_rect(pix.irect, (200, 0, 0))
    lib, b, _ = book
    AnnotationStore(lib, b.id).save_note(
        Note.new("p4", "image", 100, 650, base64.b64encode(pix.tobytes("png")).decode(), w=80))
    dest = tmp_path / "out.pdf"
    export_pdf(build_job(lib, b, info_of(b), dest))
    box = dark_box(pymupdf.open(dest)[4], (90, 640, 200, 710))
    assert all(abs(a - e) < 1.5 for a, e in zip(box, (100, 650, 180, 690), strict=True))
