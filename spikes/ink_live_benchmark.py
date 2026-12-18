"""筆跡多時的重畫速度：頁上已有 0／150／500／1500 筆時，各種動作每一格重畫要多久（用暫存書庫）。

量的動作：
- 寫字：筆每移動一下（中位數）
- 放下筆：寫完一筆後的第一格（筆跡變了，快取圖層要更新）
- 擦除：整筆橡皮擦、局部橡皮擦拖過去，每一格（中位數／最慢）
- 套索搬動：方形選一塊再拖著走，每一格（中位數／最慢）
- 捲動：放大到 200% 每格往下捲 24 px（中位數／最慢；最慢通常是捲出快取範圍那一格）

`--direct` 量「每次全部重畫」（以前的做法，canvas.use_layer = False）做對照。結果記在 docs/HANDOFF.md。
用法：python spikes/ink_live_benchmark.py [--direct]
"""

import random
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools"), str(ROOT / "spikes")]


def grab_ms(r) -> float:
    t = time.perf_counter()
    r.scroll.viewport().grab()       # 真的畫一次看得到的範圍（repaint 在沒露出的視窗會直接跳過）
    return (time.perf_counter() - t) * 1000


def stats(xs: list[float]) -> tuple[float, float]:
    xs = sorted(xs)
    return xs[len(xs) // 2], xs[-1]


def fit(r, app):
    r.set_zoom(r._fit_page_zoom(), allow_curl=False)
    app.processEvents()
    r.scroll.viewport().grab()       # 建好快取，量的是之後的每一格
    return r.canvas.page_rect().topLeft(), r.zoom


def at(o, z, x, y):
    from PySide6.QtCore import QPointF

    return QPointF(o.x() + x * z, o.y() + y * z)


def write_and_pen_up(r, app) -> tuple[float, float]:
    """寫一筆：移動時每格中位數、放開後第一格。量完還原。"""
    o, z = fit(r, app)
    r.pencil.set_tool("pen")
    r.annot.press("pen", at(o, z, 100, 100), o, z)
    times = []
    for i in range(60):
        r.annot.move("pen", at(o, z, 100 + i, 100 + i * 0.5), o, z)
        times.append(grab_ms(r))
    r.annot.release("pen", at(o, z, 160, 130), o, z)
    up = grab_ms(r)
    r.undo()
    grab_ms(r)
    return stats(times)[0], up


def erase(r, app, mode: str) -> tuple[float, float]:
    """橡皮擦拖過頁面中間（整筆或局部），每格中位數／最慢。量完還原。"""
    o, z = fit(r, app)
    r.pencil.set_tool("eraser")
    r.pencil.options["eraser"] = mode
    r.annot.press("eraser", at(o, z, 150, 400), o, z)
    times = []
    for i in range(40):
        r.annot.move("eraser", at(o, z, 150 + i * 6, 400 + i * 2), o, z)
        times.append(grab_ms(r))
    r.annot.release("eraser", at(o, z, 390, 480), o, z)
    grab_ms(r)
    r.undo()
    grab_ms(r)
    r.pencil.options["eraser"] = "stroke"
    return stats(times)


def lasso_move(r, app) -> tuple[float, float]:
    """方形選一塊（約 1/16 頁）再拖著走，每格中位數／最慢。量完還原。"""
    o, z = fit(r, app)
    r.pencil.set_tool("lasso")
    r.pencil.options["lasso"] = "rect"
    r.annot.press("lasso", at(o, z, 200, 300), o, z)
    r.annot.move("lasso", at(o, z, 340, 500), o, z)
    r.annot.release("lasso", at(o, z, 340, 500), o, z)
    grab_ms(r)
    r.annot.press("lasso", at(o, z, 270, 400), o, z)
    times = []
    for i in range(40):
        r.annot.move("lasso", at(o, z, 270 + i * 3, 400 + i * 2), o, z)
        times.append(grab_ms(r))
    r.annot.release("lasso", at(o, z, 390, 480), o, z)
    grab_ms(r)
    r.annot.lasso.clear()
    r.undo()
    grab_ms(r)
    r.pencil.options["lasso"] = "free"
    return stats(times)


def scroll(r, app) -> tuple[float, float]:
    """放大到 200%，每格往下捲 24 px，中位數／最慢。"""
    r.set_zoom(r._fit_page_zoom() * 2, allow_curl=False)
    app.processEvents()
    bar = r.scroll.verticalScrollBar()
    bar.setValue(0)
    grab_ms(r)
    times = []
    for _ in range(60):
        bar.setValue(bar.value() + 24)
        times.append(grab_ms(r))
    return stats(times)


def main() -> None:
    from ink_storage_benchmark import fake_stroke
    from make_sample_pdf import build
    from PySide6.QtWidgets import QApplication

    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui import style
    from notex.ui.reader import ReaderWindow

    direct = "--direct" in sys.argv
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
    r.canvas.use_layer = not direct
    print("每次全部重畫（以前的做法）" if direct else "快取圖層")
    print(" 筆數 | 寫字 | 放下筆 | 整筆擦 中/最慢 | 局部擦 中/最慢 | 套索搬 中/最慢 | 捲動200% 中/最慢   (ms)")
    rnd, done = random.Random(2), 0
    for n in (0, 150, 500, 1500):
        for _ in range(n - done):
            r.annot.store.add_stroke(fake_stroke("p0", rnd, 25))
        done = n
        r.annot._changed("p0")
        app.processEvents()
        w, up = write_and_pen_up(r, app)
        e1, e2, l1, sc = erase(r, app, "stroke"), erase(r, app, "part"), lasso_move(r, app), scroll(r, app)
        print(f"{n:5d} | {w:4.1f} | {up:6.1f} | {e1[0]:5.1f}/{e1[1]:5.1f} | {e2[0]:5.1f}/{e2[1]:5.1f} | "
              f"{l1[0]:5.1f}/{l1[1]:5.1f} | {sc[0]:5.1f}/{sc[1]:5.1f}")
    r.close_book()
    r.close()
    client.shutdown()
    lib.close()
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
