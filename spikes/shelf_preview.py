"""書櫃畫面預覽：建一個暫時書庫、匯入幾本假書、截圖各種狀態。

用法：.venv\\Scripts\\python spikes\\shelf_preview.py
輸出：spikes/out/shelf_*.png（書櫃、編輯模式、封面編輯器、閱讀器）
暫時書庫在 spikes/out/devlib，每次執行會清空重建。
"""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "spikes" / "out"
sys.path.insert(0, str(ROOT))

BOOKS = [
    ("工程數學", "#1F4E79", "Kreyszig 原著"),
    ("電路學", "#8C1C13", "第十版"),
    ("線性代數", "#2E6B3A", "及其應用"),
    ("訊號與系統", "#5B3A8C", "Oppenheim"),
    ("熱力學", "#C46A1B", "工程觀點"),
    ("材料力學", "#245C73", "Hibbeler"),
    ("機率與統計", "#7A6A1F", "給工程師"),
]


def make_books(folder: Path) -> list[Path]:
    import pymupdf

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, (title, color, sub) in enumerate(BOOKS):
        body = folder / f"_body{i}.pdf"
        build(body, pages=20)
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.draw_rect(page.rect, color=None, fill=pymupdf.utils.getColor("white"))
        rgb = tuple(int(color[j:j + 2], 16) / 255 for j in (1, 3, 5))
        page.draw_rect(pymupdf.Rect(0, 0, 595, 842), fill=rgb, color=None)
        page.draw_rect(pymupdf.Rect(0, 560, 595, 600), fill=(1, 1, 1), color=None, fill_opacity=0.85)
        page.insert_htmlbox(pymupdf.Rect(40, 200, 555, 420),
                            f"<div style='text-align:center;color:white;font-size:64px;font-weight:bold'>{title}</div>"
                            f"<div style='text-align:center;color:#eee;font-size:28px'>{sub}</div>")
        doc.insert_pdf(pymupdf.open(body))
        doc.set_metadata({"title": f"{title}" if i % 2 == 0 else "Microsoft Word - draft.docx"})
        out = folder / f"{title}.pdf"
        doc.save(out)
        body.unlink()
        paths.append(out)
    bad = folder / "壞掉的檔案.pdf"
    bad.write_bytes(b"this is not a pdf")
    paths.append(bad)
    return paths


def main() -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from notex.app import MainWindow
    from notex.core.library import Library
    from notex.ui.page_curl import default_surface_format

    lib_dir = OUT / "devlib"
    shutil.rmtree(lib_dir, ignore_errors=True)
    files = make_books(OUT / "devbooks")
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(sys.argv)
    from notex.ui.theme import apply_theme

    apply_theme(app)
    lib = Library(lib_dir)
    win = MainWindow(lib)
    win.resize(1180, 820)
    win.show()
    win.shelf.import_paths([str(p) for p in files])

    def wait_import(then):
        def check():
            if win.importer.is_busy():
                QTimer.singleShot(200, check)
            else:
                then()
        QTimer.singleShot(500, check)

    def step_shelf():
        books = lib.books()
        ready = [b for b in books if b.status == "ready"]
        lib.record_reading(ready[2].id, "p5", 0.35)
        lib.record_reading(ready[4].id, "p18", 0.8)
        win.shelf.reload()
        win.shelf.import_paths([str(files[0])])  # 重複匯入 → 閃爍 + 提示
        QTimer.singleShot(900, lambda: (win.grab().save(str(OUT / "shelf_main.png")), step_edit()))

    def step_edit():
        win.shelf.set_editing(True)
        QTimer.singleShot(400, lambda: (win.grab().save(str(OUT / "shelf_edit.png")), step_cover()))

    def step_cover():
        from notex.ui.cover_editor import CoverEditor

        win.shelf.set_editing(False)
        book = lib.books()[0]
        dlg = CoverEditor(lib, book, win.client, win)
        dlg.show()
        dlg.group.button(3).setChecked(True)
        QTimer.singleShot(600, lambda: (dlg.grab().save(str(OUT / "shelf_cover_editor.png")),
                                        dlg._apply(), step_reader()))

    def step_reader():
        win.shelf.reload()
        target = next(b for b in lib.books() if b.status == "ready" and b.last_page_key == "p5")
        win.open_book(target.id)
        QTimer.singleShot(1500, lambda: (win.grab().save(str(OUT / "shelf_reader.png")), step_back()))

    def step_back():
        win.reader.next_page()
        QTimer.singleShot(1200, lambda: (win.reader.close_book(),
                                         QTimer.singleShot(500, finish)))

    def finish():
        win.grab().save(str(OUT / "shelf_after.png"))
        b = next(b for b in lib.books() if b.last_page_key in ("p6", "p5"))
        print("reading position saved:", b.title, b.last_page_key, round(b.progress, 3))
        print("books:", [(b.title, b.status) for b in lib.books()])
        win.close()

    wait_import(step_shelf)
    t0 = time.time()
    app.exec()
    print(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
