"""寫字時的重畫速度：頁上已有 0／150／500／1500 筆時，筆每移動一下，放大檢視重畫一次要多久（用暫存書庫）。

2026-12-18 的結果（1500×950 視窗、縮放 125%）：4.4／12.9／31.7／85.3 ms，和筆數成正比。見 docs/HANDOFF.md 已知問題。
用法：python spikes/ink_live_benchmark.py
"""

import random
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools"), str(ROOT / "spikes")]


def main() -> None:
    from ink_storage_benchmark import fake_stroke
    from make_sample_pdf import build
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QApplication

    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui import style
    from notex.ui.reader import ReaderWindow

    app = QApplication(sys.argv)
    style.install(app)
    tmp = ROOT / "spikes" / "out" / "livebench"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    lib = Library(tmp / "lib")
    book = lib.add_file(build(tmp / "a.pdf", pages=4))
    lib.finish_import(book.id, 4)
    client = RenderClient()
    r = ReaderWindow(lib, client)
    r.resize(1500, 950)
    r.show()
    r.open_book(lib.get(book.id))
    while r.page not in r.fit_images:
        app.processEvents()
    r.pencil.set_tool("pen")
    r.set_zoom(r._fit_page_zoom(), allow_curl=False)
    app.processEvents()
    rnd, done = random.Random(2), 0
    for n in (0, 150, 500, 1500):
        for _ in range(n - done):
            r.annot.store.add_stroke(fake_stroke("p0", rnd, 25))
        done = n
        r.annot._changed("p0")
        app.processEvents()
        o, z = r.canvas.page_rect().topLeft(), r.zoom
        r.annot.press("pen", QPointF(o.x() + 100 * z, o.y() + 100 * z), o, z)
        times = []
        for i in range(60):
            r.annot.move("pen", QPointF(o.x() + (100 + i) * z, o.y() + (100 + i * 0.5) * z), o, z)
            t = time.perf_counter()
            r.scroll.viewport().grab()       # 真的畫一次看得到的範圍（repaint 在沒露出的視窗會直接跳過）
            times.append((time.perf_counter() - t) * 1000)
        r.annot.release("pen", QPointF(o.x() + 160 * z, o.y() + 130 * z), o, z)
        r.undo()
        times.sort()
        print(f"{n:5d} 筆：每次移動重畫 中位數 {times[30]:.1f} ms，最慢 {times[-1]:.1f} ms")
    r.close_book()
    r.close()
    client.shutdown()
    lib.close()
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
