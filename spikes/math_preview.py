"""計算紙預覽：真的核心跑 SymPy、畫圖、錯誤、筆記格，貼一個結果到書頁，截圖。

用法：.venv\\Scripts\\python spikes\\math_preview.py
輸出：spikes/out/math_*.png
"""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "spikes" / "out"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

CELLS = [
    ("latex", "例題 1.3：先取拉氏轉換\n$s^2Y - 1 + 4Y = \\frac{1}{s^2+1}$"),
    ("python", "# 部分分式\nY = (1/(s**2 + 1) + 1)/(s**2 + 4)\napart(Y, s)"),
    ("python", "f = inverse_laplace_transform(Y, s, t)\nsimplify(f)"),
    ("python", "ts = np.linspace(0, 10, 300)\nfig = plt.figure(figsize=(5, 2.4))\n"
               "plt.plot(ts, [float(f.subs(t, v)) for v in ts[1:]] + [0]); plt.grid(); plt.show()"),
    ("python", "for i in range(3):\n    print('第', i, '次')\n1/0"),
]


def main() -> None:
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from make_sample_pdf import build
    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui.page_curl import default_surface_format
    from notex.ui.reader import ReaderWindow

    lib_dir = OUT / "devlib_math"
    shutil.rmtree(lib_dir, ignore_errors=True)
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(sys.argv)
    from notex.ui.theme import apply_theme

    apply_theme(app)
    lib = Library(lib_dir)
    book = lib.add_file(build(OUT / "math_sample.pdf", pages=12))
    lib.finish_import(book.id, 12, title="工程數學")
    client = RenderClient()
    r = ReaderWindow(lib, client)
    r.resize(1400, 900)
    r.show()

    def pump(seconds: float, cond=lambda: False) -> None:
        end = time.time() + seconds
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.005)

    def shot(name: str) -> None:
        pump(0.5)
        r.grab().save(str(OUT / f"math_{name}.png"))

    r.open_book(lib.get(book.id))
    r.go_to(6)
    r.toggle_math()
    shot("empty")
    for kind, source in CELLS:
        r.math.run_cell(r.math.add_cell(kind, source=source))
    pump(60, lambda: not r.kernel.is_busy())
    r.paste_to_page(r.math.ordered()[1].paste_text())
    r.math.scroll.verticalScrollBar().setValue(0)
    pump(3)
    shot("cells")
    r.math.scroll.verticalScrollBar().setValue(99999)
    r.math.toggle_paper()
    shot("grid_paper")
    r.shutdown()
    client.shutdown()
    lib.close()
    print("ok")


if __name__ == "__main__":
    main()
