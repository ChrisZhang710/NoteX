"""AI 問答面板與手寫算式辨識的預覽（真視窗、真的離線辨識模型與計算核心；AI 回答用假的，不連網）。

用法：.venv\\Scripts\\python spikes\\ai_preview.py
輸出：spikes/out/ai_panel.png、ai_formula_candidates.png、ai_formula_result.png、ai_pasted.png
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

FAKE_ANSWER = ("這題是二階常係數微分方程。先取拉氏轉換：\n"
               "$$s^2Y(s) - s y(0) - y'(0) + 4Y(s) = \\frac{1}{s^2+1}$$\n"
               "代入初始條件 \\(y(0)=0, y'(0)=1\\)，整理得 "
               "$Y(s) = \\frac{s^2+2}{(s^2+1)(s^2+4)}$。\n"
               "**部分分式**後再做反轉換即可。")


def strokes_for(page_key: str, point_lists):
    from notex.core.annotations import Stroke

    return [Stroke.new(page_key, "pen", "#1F4FB5", 1.4, pts) for pts in point_lists]


def handwriting(ox: float, oy: float):
    """「5+2=」：像滑鼠寫的（不完全工整）。"""
    def seg(*pts):
        return [(ox + x, oy + y) for x, y in pts]

    five = [seg((14, 2), (4, 2), (3, 14), (10, 12), (15, 17), (14, 26), (8, 29), (2, 26)), seg((4, 2), (15, 1))]
    plus = [seg((24, 15), (38, 15)), seg((31, 8), (31, 22))]
    two = [seg((45, 7), (50, 2), (57, 3), (58, 10), (46, 27), (60, 27))]
    eq = [seg((68, 12), (82, 12)), seg((68, 20), (82, 20))]
    return five + plus + two + eq


def main() -> None:
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from make_sample_pdf import build
    from notex.ai import providers
    from notex.core.annotations import AddStroke
    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui import formula_dialog
    from notex.ui.page_curl import default_surface_format
    from notex.ui.reader import ReaderWindow
    from notex.ui.theme import apply_theme

    OUT.mkdir(parents=True, exist_ok=True)
    pdf = build(OUT / "ai_sample.pdf", pages=6)
    lib_dir = OUT / "devlib_ai"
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

    def until(cond, sec=30.0) -> bool:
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
    pump(0.5)

    # ---- AI 面板（假回答，逐段串流）----
    def fake_stream(cfg, messages, system="", **kw):
        for i in range(0, len(FAKE_ANSWER), 12):
            time.sleep(0.02)
            yield FAKE_ANSWER[i:i + 12]

    providers.stream_chat = fake_stream
    r.toggle_ai()
    pump(0.3)
    img = r.fit_images[r.page][0].copy(0, 0, 500, 260)
    r.ai.attach_image(img)
    r.ai.input.setPlainText("y'' + 4y = sin t，y(0)=0、y'(0)=1，這題怎麼解？")
    r.ai.send()
    until(lambda: r.ai.task is None)
    pump(0.5)
    r.grab().save(str(OUT / "ai_panel.png"))

    # ---- 手寫辨識：在方格紙頁寫 5+2=，套索選起來 ----
    r.toggle_ai()
    r.pencil.set_tool("lasso")
    pump(0.3)
    strokes = strokes_for(r.page_key(), handwriting(120, 160))
    for s in strokes:
        r.annot.undo.push(AddStroke(s))
    r.annot.lasso._select(strokes, [])
    pump(0.3)
    shots = {}

    def exec_and_shoot(self):
        self.show()
        until(lambda: self.edit.text() != "", 30)
        pump(0.4)
        shots["cands"] = self.grab()
        # 選「5+2=」這個候選（不在第一個時）
        for i in range(self.cand_row.count()):
            w = self.cand_row.itemAt(i).widget()
            if w is not None and w.toolTip().replace(" ", "") == "5+2=":
                w.click()
        print("候選：", [self.cand_row.itemAt(i).widget().toolTip() for i in range(self.cand_row.count())
                       if self.cand_row.itemAt(i).widget()])
        self.btn_eval.click()
        until(lambda: self.btn_paste.isEnabled(), 60)
        pump(0.4)
        shots["result"] = self.grab()
        self.btn_paste.click()
        return 1

    formula_dialog.FormulaDialog.exec = exec_and_shoot
    r.recognize_handwriting()
    shots["cands"].save(str(OUT / "ai_formula_candidates.png"))
    shots["result"].save(str(OUT / "ai_formula_result.png"))
    pump(0.5)
    r.grab().save(str(OUT / "ai_pasted.png"))
    print("輸出：", *(p.name for p in OUT.glob("ai_*.png")))
    r.close_book()
    r.shutdown()
    client.shutdown()
    lib.close()


if __name__ == "__main__":
    main()
