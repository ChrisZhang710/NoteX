"""MVP 驗收情境 8 步（docs/ROADMAP.md）：用真的主視窗、450 頁的書、真的計算核心逐步跑過。

用法：.venv\\Scripts\\python spikes\\mvp_acceptance.py
每一步印 PASS／FAIL，全部通過回傳 0。截圖在 spikes/out/mvp_*.png。暫時書庫在 spikes/out/devlib_mvp。
"""

from __future__ import annotations

import os
import shutil
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "spikes" / "out"
LIB = OUT / "devlib_mvp"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))


def main() -> int:
    os.environ["NOTEX_DATA_DIR"] = str(LIB)  # 絕不碰使用者真正的書庫
    from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, Qt, QUrl
    from PySide6.QtGui import QColor, QDropEvent, QGuiApplication, QImage, QSurfaceFormat
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from make_sample_pdf import build
    from notex.app import MainWindow
    from notex.core.annotations import Note, SaveNote
    from notex.core.importer import save_cover
    from notex.ui.page_curl import default_surface_format
    from notex.ui.theme import apply_theme

    shutil.rmtree(LIB, ignore_errors=True)
    pdf = build(OUT / "工程數學驗收.pdf", pages=450)
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(sys.argv)
    apply_theme(app)
    results: list[tuple[str, bool, str]] = []
    state: dict = {}

    def wait(cond, timeout=30.0):
        end = time.time() + timeout
        while time.time() < end:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.004)
        return False

    def shot(win, name):
        wait(lambda: False, 0.3)
        win.grab().save(str(OUT / f"mvp_{name}.png"))

    def step(name, fn):
        try:
            results.append((name, True, str(fn() or "")))
        except Exception as exc:  # noqa: BLE001
            results.append((name, False, f"{exc}\n{traceback.format_exc()}"))
        print("PASS" if results[-1][1] else "FAIL", name, "-", results[-1][2], flush=True)

    win = MainWindow()
    win.show()
    r, lib = win.reader, win.library

    def s1():
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(pdf))])
        ev = QDropEvent(QPointF(200, 200), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
        t0 = time.time()
        win.shelf.dropEvent(ev)
        assert wait(lambda: lib.books() and lib.books()[0].status == "ready"), "匯入沒有完成"
        book = lib.books()[0]
        state["id"] = book.id
        assert book.page_count == 450 and not QImage(str(book.cover_path)).isNull()
        shot(win, "1_shelf")
        return f"450 頁，{time.time() - t0:.1f} 秒"

    def s2():
        img = QImage(540, 720, QImage.Format.Format_RGB32)
        img.fill(QColor("#2E4A7D"))
        book = lib.get(state["id"])
        save_cover(book, img)
        lib.cover_changed(book.id, "image")
        win.shelf.reload()
        assert QImage(str(lib.get(book.id).cover_path)).pixelColor(10, 10) == QColor("#2E4A7D")

    def s3():
        win.open_book(state["id"])
        assert wait(lambda: r.book is not None and r.page in r.fit_images), "沒有打開"
        r.go_to_key(f"p{r.nums.resolve('237')}")
        assert wait(lambda: r.page in r.fit_images)
        assert r.page_title() == "第 237 頁"
        shot(win, "3_page237")
        return f"檔案第 {r.page + 1} 頁"

    def s4():
        assert r.curl_ok, "顯示卡不支援捲頁"
        assert wait(lambda: r.page + 1 in r.fit_images)
        page = r.page
        x, y, w, h = r.curl._page_rect()
        a = QPoint(int(x + w - 8), int(y + h - 8))
        QTest.mousePress(r.curl, Qt.MouseButton.LeftButton, pos=a)
        for i in range(1, 12):
            QTest.mouseMove(r.curl, a - QPoint(int(w * 0.07 * i), int(h * 0.02 * i)))
            wait(lambda: False, 0.015)
        shot(win, "4_curl")
        QTest.mouseRelease(r.curl, Qt.MouseButton.LeftButton, pos=a - QPoint(int(w * 0.8), int(h * 0.2)))
        assert wait(lambda: r.page == page + 1 and not r.curl.isAnimating(), 5), "拖曳沒有翻頁"
        r.curl.frame_times.clear()
        for _ in range(20):
            now = r.page
            QTest.keyClick(r.curl, Qt.Key.Key_Right)
            assert wait(lambda n=now: r.page == n + 1 and not r.curl.isAnimating(), 5), "方向鍵沒有翻頁"
        worst = max(r.curl.frame_times or [0]) * 1000
        assert worst < 60, f"最慢的一幀 {worst:.0f} ms"
        return f"連翻 20 頁，最慢一幀 {worst:.1f} ms"

    def s5():
        r.go_to_key(f"p{r.nums.resolve('237')}")
        r.set_zoom(3.0 * 96 / 72)  # 300%
        assert wait(lambda: r.hires is not None and r.hires["image"] is not None), "沒有高解析度重繪"
        assert r.hires["scale"] >= 3.9, r.hires["scale"]
        shot(win, "5_zoom300")
        r.pencil.set_tool("highlighter")
        o, z = r.canvas.page_rect().topLeft(), r.zoom
        a, b = (QPoint(int(o.x() + px * z), int(o.y() + 115 * z)) for px in (80, 200))
        QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, pos=a)
        QTest.mouseMove(r.canvas, (a + b) / 2)
        QTest.mouseMove(r.canvas, b)
        QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, pos=b)
        r.annot.undo.push(SaveNote(Note.new(r.page_key(), "textbox", 80, 480, "推導：$s^2Y - 1$", color="#1A4FA0")))
        assert len(r.annot.store.strokes(r.page_key())) == 1

    def s6():
        r.pencil.set_tool("hand")
        r.zoom_fit_page()
        note = Note.new(r.page_key(), "sticky", 200, 320, "重點\n$$\\mathcal{L}\\{1\\} = \\frac{1}{s}$$")
        r.annot.undo.push(SaveNote(note))
        assert not note.pinned and not r.annot.hover_card.isVisible()
        r.annot.hover(note)
        assert wait(lambda: r.annot.hover_card.isVisible(), 3), "停留沒有展開"
        shot(win, "6_sticky")
        r.annot.hover(None)
        assert wait(lambda: not r.annot.hover_card.isVisible(), 3), "移開沒有收合"
        r.insert_grid_page()
        assert r.is_grid() and r.page_count() == 451
        state["grid"] = r.page_key()

    def s7():
        r.go_to(r.page - 1)
        assert wait(lambda: r.page in r.fit_images)
        origin, zoom = r.view_geometry()
        r.last_snip = None
        r._snip_selected(QRect(int(origin.x() + 50 * zoom), int(origin.y() + 100 * zoom), int(400 * zoom), int(90 * zoom)))
        assert wait(lambda: r.last_snip is not None)
        clip = QGuiApplication.clipboard().image()
        assert clip.width() >= 400 * 3 - 4, clip.width()
        r.last_snip.save(str(OUT / "mvp_7_snip.png"))
        if not r.math.isVisible():
            r.toggle_math()
        w = r.math.add_cell("python", source="laplace_transform(t*sin(t), t, s, noconds=True)")
        loop = r.math.add_cell("python", source="while True:\n    pass")
        r.math.run_cell(w)
        assert wait(lambda: w.cell.status == "ok", 60), "核心沒有算出結果"
        assert [b.kind for b in w.output.blocks] == ["math"]
        r.math.run_cell(loop)
        assert wait(lambda: r.kernel.running_id() == loop.cell.id)
        wait(lambda: False, 0.8)
        r.math.interrupt()
        assert wait(lambda: loop.cell.status == "error", 20), "中斷沒有作用"
        shot(win, "7_math")
        r.go_to_key(state["grid"])

    def s8():
        page_key = r.page_key()
        win.close()
        wait(lambda: False, 0.3)
        win2 = MainWindow()
        win2.show()
        r2 = win2.reader
        win2.open_book(state["id"])
        assert wait(lambda: r2.book is not None and r2.page in r2.fit_images)
        try:
            assert r2.page_key() == page_key and r2.is_grid(), "沒有停在同一頁"
            prev = r2.page_key(r2.page - 1)
            assert len(r2.annot.store.strokes(prev)) == 1 and len(r2.annot.store.notes(prev)) == 2
            assert len(r2.math.ordered()) == 2 and r2.math.ordered()[0].output.blocks
            shot(win2, "8_reopened")
        finally:
            win2.close()

    for name, fn in [("1 拖進 450 頁的書", s1), ("2 更換封面", s2), ("3 開書並跳到印刷第 237 頁", s3),
                     ("4 拖書角翻頁、連翻 20 頁", s4), ("5 放大 300% 重繪、螢光筆、打字", s5),
                     ("6 便利貼收合展開、插入方格紙", s6), ("7 截圖、計算紙、中斷無窮迴圈", s7),
                     ("8 關閉重開都還在", s8)]:
        step(name, fn)
        if not results[-1][1]:
            break
    ok = len(results) == 8 and all(x[1] for x in results)
    print("ALL PASS" if ok else "NOT PASSED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
