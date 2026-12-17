"""劃記預覽：鋼筆、螢光筆、LaTeX 文字方塊、便利貼（收合、停留展開、釘選）、捲頁合成、截圖。

用法：.venv\\Scripts\\python spikes\\annotate_preview.py
輸出：spikes/out/annot_*.png（含 annot_snip.png = 截圖功能複製到剪貼簿的那張、annot_grid_*.png = 插入的方格紙頁、
annot_night_*／cream_notes／search = 紙張顏色、筆記清單、搜尋）。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "spikes" / "out"
sys.path.insert(0, str(ROOT))


def main() -> None:
    from PySide6.QtCore import QPointF, QRect, QTimer
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from notex.core.annotations import AddStroke, Note, SaveNote, Stroke
    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui import ink
    from notex.ui.page_curl import default_surface_format
    from notex.ui.reader import ReaderWindow

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    OUT.mkdir(parents=True, exist_ok=True)
    pdf = build(OUT / "annot_sample.pdf", pages=12)
    lib_dir = OUT / "devlib_annot"
    shutil.rmtree(lib_dir, ignore_errors=True)
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(sys.argv)
    from notex.ui.theme import apply_theme

    apply_theme(app)
    lib = Library(lib_dir)
    book = lib.add_file(pdf)
    lib.finish_import(book.id, 12)
    client = RenderClient()
    r = ReaderWindow(lib, client)
    r.resize(1400, 900)
    r.show()
    r.open_book(lib.get(book.id))
    r.go_to(6)  # 印刷第 3 頁，有例題與習題

    def shot(name):
        r.grab().save(str(OUT / f"annot_{name}.png"))

    def add_content():
        a = r.annot
        k = f"p{r.page}"
        # 螢光筆標「例題 1.3」那行、鋼筆圈習題 2、手寫箭頭
        a.undo.push(AddStroke(Stroke.new(k, "highlighter", ink.HIGHLIGHT_COLORS[0], ink.HIGHLIGHT_WIDTH,
                                         [(60, 322), (200, 322)])))
        a.undo.push(AddStroke(Stroke.new(k, "highlighter", ink.HIGHLIGHT_COLORS[2], ink.HIGHLIGHT_WIDTH,
                                         [(60, 115), (330, 115)])))
        import math
        circle = [(150 + 75 * math.cos(t / 20 * math.pi), 389 + 12 * math.sin(t / 20 * math.pi)) for t in range(41)]
        a.undo.push(AddStroke(Stroke.new(k, "pen", ink.PEN_COLORS[2], ink.PEN_WIDTH, circle)))
        a.undo.push(AddStroke(Stroke.new(k, "pen", ink.PEN_COLORS[1], ink.PEN_WIDTH,
                                         [(260, 470), (300, 455), (340, 452), (360, 455)])))
        a.undo.push(SaveNote(Note.new(k, "textbox", 255, 475, "$Y(s) = \\frac{1}{(s^2+1)(s^2+4)}$ 部分分式",
                                      color=ink.PEN_COLORS[1], w=250, font_pt=10)))
        a.undo.push(SaveNote(Note.new(k, "sticky", 200, 322, "例題重點\n先取拉氏轉換：\n$s^2Y - 1 + 4Y = \\frac{1}{s^2+1}$")))
        a.undo.push(SaveNote(Note.new(k, "sticky", 150, 389,
                                      "考試範圍\n習題 2 期中考會考\n$$\\mathcal{L}\\{t^2 e^{2t}\\} = \\frac{2}{(s-2)^3}$$",
                                      color=ink.NOTE_COLORS[2], pinned=True)))
        a.undo.push(SaveNote(Note.new(k, "sticky", 300, 115, "為什麼 Re(s) > α？", color=ink.NOTE_COLORS[1])))

    def grid_content():
        a = r.annot
        k = r.page_key()
        a.undo.push(SaveNote(Note.new(k, "textbox", 60, 80,
                                      "例題 1.3 解：\n$s^2Y - 1 + 4Y = \\frac{1}{s^2+1}$\n"
                                      "$Y = \\frac{1}{s^2+4} + \\frac{1}{(s^2+1)(s^2+4)}$",
                                      color=ink.PEN_COLORS[0], w=420, font_pt=13)))
        a.undo.push(AddStroke(Stroke.new(k, "pen", ink.PEN_COLORS[2], ink.PEN_WIDTH,
                                         [(60, 200), (120, 205), (200, 202), (300, 206)])))

    def shapes_and_lasso():
        from notex.core.geometry import shape_points

        k = r.page_key()
        for kind, x in (("arrow", 60), ("box", 170), ("ellipse", 280)):
            r.annot.undo.push(AddStroke(Stroke.new(k, "pen", ink.PEN_COLORS[2], ink.PEN_WIDTH,
                                                   shape_points(kind, (x, 600), (x + 80, 650)))))
        r.pencil.set_tool("lasso")
        lasso = r.annot.lasso
        lasso.press(QPointF(150, 580), 1)
        for pt in ((390, 575), (395, 670), (155, 672)):
            lasso.move(QPointF(*pt))
        lasso.release(1)

    def hover_first():
        a = r.annot
        n = next(n for n in a.store.notes(f"p{r.page}") if n.body.startswith("例題"))
        a.hover(n)

    def snip():
        origin, zoom = r.view_geometry()
        r._snip_selected(QRect(int(origin.x() + 40 * zoom), int(origin.y() + 300 * zoom), int(360 * zoom),
                               int(200 * zoom)))

    steps = [
        (1200, add_content),
        (800, lambda: shot("curl")),              # 捲頁檢視：劃記合成進貼圖
        (10, hover_first),
        (700, lambda: shot("curl_hover")),         # 停留 0.3 秒後展開
        (10, lambda: r.annot.hover(None)),
        (800, lambda: r.pencil.set_tool("pen")),
        (900, lambda: shot("canvas_pen")),         # 書寫檢視（PageCanvas）
        (10, lambda: r.set_zoom(r._fit_width_zoom() * 1.6, QPointF(300, 500))),
        (1200, lambda: shot("zoomed")),
        (10, lambda: r.zoom_fit_page()),
        (10, snip),
        (1500, lambda: r.last_snip and r.last_snip.save(str(OUT / "annot_snip.png"))),
        (10, shapes_and_lasso),
        (700, lambda: shot("lasso")),
        (10, lambda: (r.pencil.set_tool("shape"), r.resize(1400, 560))),
        (900, lambda: shot("small_window")),
        (10, lambda: (r.resize(1400, 900), r.pencil.set_tool("hand"))),
        # 紙張顏色、筆記清單、搜尋
        (10, lambda: r.set_page_tint("night")),
        (500, lambda: shot("night_curl")),
        (10, lambda: r.pencil.set_tool("pen")),
        (900, lambda: shot("night_canvas")),
        (10, lambda: (r.pencil.set_tool("hand"), r.set_page_tint("cream"), r.toggle_drawer(), r.drawer.show_tab(2))),
        (900, lambda: shot("cream_notes")),
        (10, lambda: (r.set_page_tint("white"), r.open_search(), r.drawer.query.setText("拉氏轉換"))),
        (1800, lambda: shot("search")),
        (10, snip),
        (900, lambda: (r.drawer.show_tab(3), r._snip_action("done", r.snips.snips()[-1].id))),
        (300, lambda: shot("snip_book")),
        (10, r.toggle_drawer),
        (600, r.insert_grid_page),                  # 在第 3 頁後插入方格紙，寫一段計算
        (300, grid_content),
        (900, lambda: shot("grid_curl")),
        (10, lambda: r.pencil.set_tool("pen")),
        (900, lambda: shot("grid_canvas")),
        (200, lambda: (r.close_book(), client.shutdown(), lib.close(), app.quit())),
    ]

    def run(i=0):
        if i < len(steps):
            delay, fn = steps[i]
            QTimer.singleShot(delay, lambda: (fn(), run(i + 1)))

    run()
    app.exec()
    print("ok")


if __name__ == "__main__":
    main()
