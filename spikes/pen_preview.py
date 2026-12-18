"""形狀校正、便利貼手寫、上下頁按鈕的預覽（真視窗）。

用法：.venv\\Scripts\\python spikes\\pen_preview.py
輸出：spikes/out/pen_snap.png（鉛筆盒開關＋校正過的圖形＋手寫便利貼＋底部按鈕）、pen_note_editor.png
"""

from __future__ import annotations

import math
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "spikes" / "out"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))


def main() -> None:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from make_sample_pdf import build
    from notex.core.annotations import Note, SaveNote
    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui import notes as notes_mod
    from notex.ui.page_curl import default_surface_format
    from notex.ui.reader import ReaderWindow
    from notex.ui.theme import apply_theme

    OUT.mkdir(parents=True, exist_ok=True)
    pdf = build(OUT / "pen_sample.pdf", pages=6)
    lib_dir = OUT / "devlib_pen"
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

    def pump(sec):
        end = time.time() + sec
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)

    def until(cond, timeout=20):
        end = time.time() + timeout
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.02)

    r.open_book(lib.get(book.id))
    r.go_to(1)
    until(lambda: r.page in r.fit_images)
    r.pencil.set_tool("pen")
    r.pencil.set_snap({"line", "circle", "ellipse", "rect"})
    pump(0.5)

    def draw(pts, wobble=2.0):
        o, z = r.canvas.page_rect().topLeft(), r.zoom
        pts = [(x + wobble * math.sin(i * 0.7), y + wobble * math.cos(i * 0.5)) for i, (x, y) in enumerate(pts)]
        to = [QPointF(o.x() + x * z, o.y() + y * z) for x, y in pts]
        r.annot.press("pen", to[0], o, z)
        for q in to[1:]:
            r.annot.move("pen", q, o, z)
        r.annot.release("pen", to[-1], o, z)

    draw([(120 + 60 * math.cos(t), 420 + 55 * math.sin(t)) for t in (6.5 * i / 60 for i in range(61))])
    draw([(260 + 80 * math.cos(t), 420 + 38 * math.sin(t)) for t in (6.4 * i / 60 for i in range(61))])
    corners = [(390, 370), (520, 372), (518, 470), (392, 468), (390, 370)]
    draw([(a[0] + (b[0] - a[0]) * k / 15, a[1] + (b[1] - a[1]) * k / 15)
          for a, b in zip(corners, corners[1:], strict=False) for k in range(15)])
    draw([(90 + k * 15, 520 + (k % 3)) for k in range(30)])
    note = Note.new(r.page_key(), "sticky", 300, 300, "手寫筆記", pinned=True)
    note.ink = notes_mod.ink_json([
        {"c": "#1A4FA0", "w": 1.8, "p": [(10 + 50 * math.cos(t) + 50, 10 + 25 * math.sin(t) + 25)
                                          for t in (6.3 * i / 40 for i in range(41))]},
        {"c": "#C62828", "w": 1.8, "p": [(130, 20), (150, 45), (175, 10), (190, 40), (220, 25)]}])
    r.annot.undo.push(SaveNote(note))
    pump(1.0)
    r.grab().save(str(OUT / "pen_snap.png"))

    blank = Note.new(r.page_key(), "sticky", 100, 100, "")
    dlg = notes_mod.NoteEditor(blank, r, is_new=True, snap=r.pencil.snap)
    dlg.show()
    pump(0.3)
    pad = dlg.pad
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, pos=QPoint(30, 50))
    for k in range(40):
        QTest.mouseMove(pad, QPoint(int(80 + 50 * math.cos(k / 6)), int(70 + 30 * math.sin(k / 6))))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, pos=QPoint(130, 70))
    dlg.edit.setPlainText("拉氏轉換\n$\\mathcal{L}\\{1\\} = \\frac{1}{s}$")
    pump(0.8)
    dlg.grab().save(str(OUT / "pen_note_editor.png"))
    dlg.reject()
    print("輸出：", *(p.name for p in OUT.glob("pen_*.png")))
    r.close_book()
    r.shutdown()
    client.shutdown()
    lib.close()


if __name__ == "__main__":
    main()
