"""手寫計算板的預覽（真視窗、真的離線辨識模型與計算核心）。

用法：.venv\\Scripts\\python spikes\\hw_preview.py
輸出：spikes/out/hw_recognized.png（按「辨識」後的候選）、hw_results.png（連續算了幾題）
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


def scaled(strokes, ox, oy, k=2.6):
    return [[(ox + x * k, oy + y * k) for x, y in s] for s in strokes]


FIVE_PLUS_TWO = [[(14, 2), (4, 2), (3, 14), (10, 12), (15, 17), (14, 26), (8, 29), (2, 26)], [(4, 2), (15, 1)],
                 [(24, 15), (38, 15)], [(31, 8), (31, 22)],
                 [(45, 7), (50, 2), (57, 3), (58, 10), (46, 27), (60, 27)],
                 [(68, 12), (82, 12)], [(68, 20), (82, 20)]]
X_PLUS_ONE_IS_FOUR = [[(2, 8), (16, 28)], [(16, 8), (2, 28)],                 # x
                      [(24, 18), (38, 18)], [(31, 11), (31, 25)],             # +
                      [(45, 9), (51, 3), (51, 30)],                           # 1（有勾）
                      [(60, 13), (74, 13)], [(60, 21), (74, 21)],             # =
                      [(90, 3), (82, 20), (96, 20)], [(92, 10), (92, 31)]]    # 4


def main() -> None:
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from make_sample_pdf import build
    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui.page_curl import default_surface_format
    from notex.ui.reader import ReaderWindow
    from notex.ui.theme import apply_theme

    OUT.mkdir(parents=True, exist_ok=True)
    pdf = build(OUT / "hw_sample.pdf", pages=6)
    lib_dir = OUT / "devlib_hw"
    shutil.rmtree(lib_dir, ignore_errors=True)
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(sys.argv)
    apply_theme(app)
    lib = Library(lib_dir)
    book = lib.add_file(pdf)
    lib.finish_import(book.id, 6)
    client = RenderClient()
    r = ReaderWindow(lib, client)
    r.resize(1500, 900)
    r.show()

    def pump(sec: float) -> None:
        end = time.time() + sec
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)

    def until(cond, sec=60.0) -> bool:
        end = time.time() + sec
        while time.time() < end:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return False

    assert r.open_book(lib.get(book.id))
    until(lambda: r.page in r.fit_images)
    r.go_to(2)
    until(lambda: r.page in r.fit_images)
    r.toggle_hw()
    pump(0.5)
    hw, pad = r.hw, r.hw.pad

    def write(strokes, mode, pick=None):
        pad.set_strokes(scaled(strokes, 30, 50))
        hw.btn_recognize.click()
        until(lambda: hw.edit.text() != "")
        print("候選：", hw._cands)
        if pick and pick in hw._cands:
            hw.edit.setText(pick)
        hw.submit(mode)
        until(lambda: hw.entries and hw.entries[-1]["result"] is not None)
        print("結果：", hw.entries[-1]["result"])

    pad.set_strokes(scaled(X_PLUS_ONE_IS_FOUR, 30, 50))
    hw.btn_recognize.click()
    until(lambda: hw.edit.text() != "")
    pump(0.4)
    r.grab().save(str(OUT / "hw_recognized.png"))
    print("候選：", hw._cands)
    hw.submit("solve")
    until(lambda: hw.entries and hw.entries[-1]["result"] is not None)
    print("結果：", hw.entries[-1]["result"])
    write(FIVE_PLUS_TWO, "eval", pick="5+2=")
    hw.edit.setText("\\int_{0}^{1}x^{2}dx=")
    hw.edit.textEdited.emit(hw.edit.text())
    hw.submit("eval")
    until(lambda: hw.entries[-1]["result"] is not None)
    for tex in ("\\forall x(x \\in R, x\\times0=0)", "\\exists x\\in\\mathbb{Z}, x^{2}=2",
                "\\forall x\\in\\mathbb{R}, x^{2}>0"):           # 命題：判斷真假
        hw.edit.setText(tex)
        hw.edit.textEdited.emit(tex)
        hw.submit("truth")
        until(lambda: hw.entries[-1]["result"] is not None)
        print("真假：", hw.entries[-1]["result"].get("display"))
    pump(0.6)
    r.grab().save(str(OUT / "hw_truth.png"))
    first = hw.entries[0]
    hw.paste_entry(first)                                 # 整條算式連答案貼到書頁
    pad.set_strokes(scaled(FIVE_PLUS_TWO[:4], 30, 50))   # 寫到一半的下一題（不會自動辨識）
    pump(0.8)
    r.grab().save(str(OUT / "hw_results.png"))
    print("輸出：", *(p.name for p in OUT.glob("hw_*.png")))
    r.close_book()
    r.shutdown()
    client.shutdown()
    lib.close()


if __name__ == "__main__":
    main()
