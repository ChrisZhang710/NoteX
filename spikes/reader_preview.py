"""閱讀器預覽：開書動畫、目錄抽屜、書籤、跳頁、放大（含超大倍率的 clip 渲染），各截一張圖。

用法：.venv\\Scripts\\python spikes\\reader_preview.py
輸出：spikes/out/reader_*.png 與一段 JSON 狀態摘要。暫時書庫在 spikes/out/devlib_reader。
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "spikes" / "out"
sys.path.insert(0, str(ROOT))


def main() -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from notex.app import MainWindow
    from notex.core.library import Library
    from notex.ui.page_curl import default_surface_format

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    pdf = OUT / "reader_sample.pdf"
    OUT.mkdir(parents=True, exist_ok=True)
    build(pdf, pages=40)
    lib_dir = OUT / "devlib_reader"
    shutil.rmtree(lib_dir, ignore_errors=True)
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(sys.argv)
    from notex.ui.theme import apply_theme

    apply_theme(app)
    lib = Library(lib_dir)
    win = MainWindow(lib)
    win.resize(1280, 860)
    win.show()
    win.shelf.import_paths([str(pdf)])
    report: dict = {}
    r = win.reader

    def shot(name):
        win.grab().save(str(OUT / f"reader_{name}.png"))

    steps = []

    def run_steps():
        if not steps:
            return
        delay, fn = steps.pop(0)

        def go():
            fn()
            run_steps()
        QTimer.singleShot(delay, go)

    def wait_import():
        if win.importer.is_busy() or not lib.books() or lib.books()[0].status != "ready":
            QTimer.singleShot(200, wait_import)
            return
        win.shelf.reload()
        book = lib.books()[0]
        steps.extend([
            (300, lambda: win.open_book(book.id)),
            (250, lambda: shot("opening")),               # 開書動畫中途
            (1200, lambda: shot("fit")),
            (10, lambda: r.toggle_drawer()),
            (500, lambda: shot("drawer")),
            (10, lambda: r.toggle_drawer()),
            (10, lambda: r.go_to(r.nums.resolve("3"))),
            (10, lambda: r.toggle_bookmark()),
            (600, lambda: (shot("bookmark"), report.update(page_after_goto=r.page, label=r.nums.label(r.page)))),
            (10, lambda: r.zoom_by(2.2)),
            (900, lambda: (shot("zoom"), report.update(zoom_mode=r.mode, hires_clip=r.hires and r.hires["clip"],
                                                       hires_size=r.hires and [r.hires["image"].width(),
                                                                               r.hires["image"].height()]))),
            (10, lambda: r.set_zoom(r._fit_width_zoom() * 7.5)),
            (1200, lambda: (shot("zoom_max"), report.update(max_clip=r.hires and r.hires["clip"]))),
            (10, lambda: r.zoom_fit_page()),
            (400, lambda: r.next_page()),
            (700, lambda: r.next_page()),
            (700, lambda: (shot("after_turns"), report.update(page_after_turns=r.page, mode=r.mode))),
            (10, lambda: r.close_book()),
            (400, lambda: (shot("back_on_shelf"), finish())),
        ])
        run_steps()

    def finish():
        b = lib.books()[0]
        report.update(saved_page=b.last_page_key, saved_progress=round(b.progress, 3),
                      bookmarks=lib.bookmarks(b.id), toc_entries=r.drawer.toc.topLevelItemCount())
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        win.close()

    QTimer.singleShot(500, wait_import)
    app.exec()


if __name__ == "__main__":
    main()
