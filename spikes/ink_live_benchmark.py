"""寫字時的重畫速度：頁上已有 0／150／500／1500 筆時，筆每移動一下，放大檢視重畫一次要多久（用暫存書庫）。

比較「快取圖層」（PageCanvas._layer，現行做法）和「每次全部重畫」（以前的做法，canvas.use_layer = False），
另外量放大到 200% 後捲動時每一格的重畫時間（捲動時快取圖層每格都要重建，不能比以前慢太多）。
2026-12-18 改之前（1500×950 視窗、縮放 125%）：寫字 4.4／12.9／31.7／85.3 ms，和筆數成正比。改之後見 docs/HANDOFF.md。
用法：python spikes/ink_live_benchmark.py
"""

import random
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools"), str(ROOT / "spikes")]


def median(xs: list[float]) -> float:
    return sorted(xs)[len(xs) // 2]


def write_ms(r, app) -> float:
    """筆移動 60 次，每次重畫看得到的範圍要多久（中位數）。"""
    from PySide6.QtCore import QPointF

    r.set_zoom(r._fit_page_zoom(), allow_curl=False)
    app.processEvents()
    o, z = r.canvas.page_rect().topLeft(), r.zoom
    r.annot.press("pen", QPointF(o.x() + 100 * z, o.y() + 100 * z), o, z)
    r.scroll.viewport().grab()                # 第一次：建快取
    times = []
    for i in range(60):
        r.annot.move("pen", QPointF(o.x() + (100 + i) * z, o.y() + (100 + i * 0.5) * z), o, z)
        t = time.perf_counter()
        r.scroll.viewport().grab()            # 真的畫一次看得到的範圍（repaint 在沒露出的視窗會直接跳過）
        times.append((time.perf_counter() - t) * 1000)
    r.annot.release("pen", QPointF(o.x() + 160 * z, o.y() + 130 * z), o, z)
    r.undo()
    return median(times)


def scroll_ms(r, app) -> float:
    """放大到 200%，每格往下捲 24 px 重畫一次（中位數）。"""
    r.set_zoom(r._fit_page_zoom() * 2, allow_curl=False)
    app.processEvents()
    bar = r.scroll.verticalScrollBar()
    bar.setValue(0)
    times = []
    for _ in range(30):
        bar.setValue(bar.value() + 24)
        t = time.perf_counter()
        r.scroll.viewport().grab()
        times.append((time.perf_counter() - t) * 1000)
    return median(times)


def main() -> None:
    from ink_storage_benchmark import fake_stroke
    from make_sample_pdf import build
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
    rnd, done = random.Random(2), 0
    for n in (0, 150, 500, 1500):
        for _ in range(n - done):
            r.annot.store.add_stroke(fake_stroke("p0", rnd, 25))
        done = n
        r.annot._changed("p0")
        app.processEvents()
        row = []
        for layer in (True, False):
            r.canvas.use_layer = layer
            row.append(write_ms(r, app))
            row.append(scroll_ms(r, app))
        r.canvas.use_layer = True
        print(f"{n:5d} 筆：寫字 快取 {row[0]:5.1f} ms／全部重畫 {row[2]:5.1f} ms；"
              f"捲動(200%) 快取 {row[1]:5.1f} ms／全部重畫 {row[3]:5.1f} ms")
    r.close_book()
    r.close()
    client.shutdown()
    lib.close()
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
