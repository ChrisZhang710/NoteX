"""使用說明書與安裝檔要用的截圖：真的 NoteX 介面（淺色），跑在暫時的資料夾，不動到使用者的書庫。

由 tools/build_guide.py 用子行程呼叫（介面語言要在 import notex 之前決定）：
    python tools/guide_shots.py zh_TW <輸出資料夾>

輸出 <輸出資料夾>/*.png：shelf、notes、picker、hw、translate、reading、search、math、settings。
示範用的書（彩色封面的幾本課本、一本英文的工程數學）也在這裡產生。
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

W, H = 1280, 800   # 截圖的視窗大小（邏輯像素）

COVERS = {
    "zh_TW": [("工程數學", "Engineering Mathematics", "#1F4E79"), ("電路學", "第十版", "#8C1C13"),
              ("線性代數", "及其應用", "#2E6B3A"), ("訊號與系統", "Signals & Systems", "#5B3A8C"),
              ("熱力學", "工程觀點", "#C46A1B"), ("材料力學", "Mechanics of Materials", "#245C73"),
              ("微積分", "Calculus", "#7A2E5A"), ("普通物理", "Physics", "#3A5A8C"), ("資料結構", "C++ 版", "#4A6B2E"),
              ("機率與統計", "給工程師", "#8C6A1C"), ("控制系統", "Control Systems", "#2E5E6B"),
              ("計算機概論", "第三版", "#5E4A8C")],
    "en": [("Engineering Mathematics", "10th edition", "#1F4E79"), ("Electric Circuits", "Tenth edition", "#8C1C13"),
           ("Linear Algebra", "and its applications", "#2E6B3A"), ("Signals & Systems", "2nd edition", "#5B3A8C"),
           ("Thermodynamics", "An engineering approach", "#C46A1B"), ("Mechanics of Materials", "8th edition", "#245C73"),
           ("Calculus", "Early transcendentals", "#7A2E5A"), ("Physics", "for Scientists and Engineers", "#3A5A8C"),
           ("Data Structures", "in C++", "#4A6B2E"), ("Probability & Statistics", "for engineers", "#8C6A1C"),
           ("Control Systems", "Engineering", "#2E5E6B"), ("Intro to Computing", "3rd edition", "#5E4A8C")],
}

TEXT = {
    "zh_TW": {
        "note": "期中考必考!", "sticky": "為什麼要 s > a？\n收斂條件，下次問老師",
        "box": "$Y=\\frac{1}{s^2+4}+\\frac{1}{(s^2+1)(s^2+4)}$",
        "translation": "拉氏轉換把常係數線性微分方程式，轉換成 s 的代數方程式。"
                       "解出代數方程式再取反轉換，就得到原問題的解。",
        "folder": "工程數學",
    },
    "en": {
        "note": "On the midterm!", "sticky": "Why s > a?\nConvergence - ask in class",
        "box": "$Y=\\frac{1}{s^2+4}+\\frac{1}{(s^2+1)(s^2+4)}$",
        "translation": "拉氏轉換把常係數線性微分方程式，轉換成 s 的代數方程式。"
                       "解出代數方程式再取反轉換，就得到原問題的解。",
        "folder": "Engineering Mathematics",
    },
}

PARA1 = ("The Laplace transform converts a linear differential equation with constant coefficients into an "
         "algebraic equation in s. Solving the algebraic equation and taking the inverse transform gives the "
         "solution of the original problem.")
PARA2 = ("If f(t) is piecewise continuous on every finite interval and of exponential order a, the transform "
         "F(s) exists for s > a. Derivatives become multiplications by s:")


def _rgb(hex_: str) -> tuple[float, float, float]:
    return tuple(int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5))


def make_textbook(out: Path, title: str) -> Path:
    """英文的工程數學示範課本：封面、目錄、三頁內文（有公式、例題、一張步階響應圖）。"""
    import pymupdf

    doc = pymupdf.open()
    cover = doc.new_page(width=595, height=842)
    _cover(cover, title, "Laplace Transforms · Fourier Series · Linear Algebra", "#1F4E79")
    chapters = ["6.1 Definition and Basic Properties", "6.2 Transforms of Derivatives", "6.3 Unit Step Function"]
    for i, sec in enumerate(chapters):
        page = doc.new_page(width=595, height=842)
        html = (f"<p style='color:#1F4E79;font-size:11px;letter-spacing:1px'>CHAPTER 6 · LAPLACE TRANSFORMS</p>"
                f"<h2 style='font-size:21px;margin:4px 0 10px 0'>{sec}</h2>"
                f"<p style='font-size:12.5px;line-height:1.55'>{PARA1}</p>"
                f"<p style='font-size:12.5px;line-height:1.55'>{PARA2}</p>"
                "<p style='font-size:13px;text-align:center;margin:10px 0'>"
                "<i>L</i>{<i>f′</i>} = <i>s F</i>(<i>s</i>) − <i>f</i>(0),&nbsp;&nbsp;&nbsp;"
                "<i>L</i>{<i>f″</i>} = <i>s</i><sup>2</sup><i>F</i>(<i>s</i>) − <i>s f</i>(0) − <i>f′</i>(0)</p>"
                "<p style='font-size:12.5px;line-height:1.55'><b>Example 6.4</b>&nbsp; Solve "
                "<i>y″</i> + 4<i>y</i> = sin <i>t</i>, &nbsp;<i>y</i>(0) = 0, &nbsp;<i>y′</i>(0) = 1.</p>"
                "<p style='font-size:12.5px;line-height:1.55'><b>Solution.</b> Taking the transform of both sides "
                "gives <i>s</i><sup>2</sup><i>Y</i> − 1 + 4<i>Y</i> = 1/(<i>s</i><sup>2</sup> + 1). "
                "Solve for <i>Y</i> and use partial fractions to find <i>y</i>(<i>t</i>).</p>")
        page.insert_htmlbox(pymupdf.Rect(64, 60, 531, 470), html)
        _figure(page, pymupdf.Rect(110, 480, 485, 700), f"Figure 6.{4 + i}  Step response of a second-order system")
        page.insert_htmlbox(pymupdf.Rect(64, 735, 531, 800),
                            "<p style='font-size:12px'><b>Problems</b>&nbsp; 1. Find <i>L</i>{<i>t e</i><sup>2<i>t</i></sup>}."
                            "&nbsp; 2. Solve <i>y′</i> + 3<i>y</i> = 0, <i>y</i>(0) = 2.</p>")
        page.insert_text((290, 820), str(184 + i), fontsize=9)
    doc.set_toc([[1, "6 Laplace Transforms", 2]] + [[2, c, i + 2] for i, c in enumerate(chapters)])
    doc.set_metadata({"title": title})
    doc.save(out)
    doc.close()
    return out


def _figure(page, r, caption: str) -> None:
    """步階響應圖：座標軸、格線、兩條曲線、圖例、直的 y 軸標題（給框選翻譯用）。"""
    import pymupdf

    x0, y0, x1, y1 = r.x0 + 40, r.y0 + 10, r.x1 - 10, r.y1 - 40
    for k in range(6):
        x = x0 + (x1 - x0) * k / 5
        page.draw_line((x, y0), (x, y1), color=(0.85, 0.85, 0.85), width=0.5)
        page.insert_text((x - 3, y1 + 12), str(k * 2), fontsize=8)
    for k in range(5):
        y = y1 - (y1 - y0) * k / 4
        page.draw_line((x0, y), (x1, y), color=(0.85, 0.85, 0.85), width=0.5)
        page.insert_text((x0 - 18, y + 3), f"{k * 0.5:.1f}", fontsize=8)
    page.draw_rect(pymupdf.Rect(x0, y0, x1, y1), color=(0.3, 0.3, 0.3), width=0.7)

    def curve(zeta, color):
        pts = []
        wn = 1.6
        for k in range(121):
            t = 10 * k / 120
            if zeta < 1:
                wd = wn * math.sqrt(1 - zeta ** 2)
                v = 1 - math.exp(-zeta * wn * t) * (math.cos(wd * t) + zeta / math.sqrt(1 - zeta ** 2) * math.sin(wd * t))
            else:
                v = 1 - math.exp(-wn * t) * (1 + wn * t)
            pts.append((x0 + (x1 - x0) * t / 10, y1 - (y1 - y0) * v / 2))
        page.draw_polyline(pts, color=color, width=1.4)

    curve(0.25, _rgb("#1A4FA0"))
    curve(1.0, _rgb("#C62828"))
    page.draw_line((x1 - 118, y0 + 12), (x1 - 100, y0 + 12), color=_rgb("#1A4FA0"), width=1.4)
    page.insert_text((x1 - 95, y0 + 15), "Underdamped", fontsize=8)
    page.draw_line((x1 - 118, y0 + 26), (x1 - 100, y0 + 26), color=_rgb("#C62828"), width=1.4)
    page.insert_text((x1 - 95, y0 + 29), "Critically damped", fontsize=8)
    page.insert_text(((x0 + x1) / 2 - 24, y1 + 25), "Time t (s)", fontsize=9)
    page.insert_text((r.x0 + 8, (y0 + y1) / 2 + 36), "Output voltage v(t)", fontsize=9, rotate=90)
    page.insert_htmlbox(pymupdf.Rect(r.x0, r.y1 - 4, r.x1, r.y1 + 26),
                        f"<p style='font-size:10.5px;text-align:center;color:#333'><b>{caption}</b></p>")


def cover_png(title: str, sub: str, color: str) -> bytes:
    """課本封面（QPainter 畫，595×842 的兩倍大）：底色、斜的淡色帶、金色細條、書名、副標。"""
    from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen

    w, h = 1190, 1684
    img = QImage(w, h, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    base = QColor(color)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, base.lighter(118))
    g.setColorAt(1, base.darker(125))
    p.fillRect(0, 0, w, h, g)
    p.setPen(QPen(QColor(255, 255, 255, 34), 26))
    for k in range(7):
        y = 1000 + k * 70
        p.drawLine(0, y + 180, w, y - 140)
    p.fillRect(QRectF(96, 300, 14, 330), QColor("#FFD15A"))
    f = QFont("Microsoft JhengHei UI")
    f.setPixelSize(118 if len(title) <= 6 else 84)
    f.setBold(True)
    p.setFont(f)
    p.setPen(Qt.GlobalColor.white)
    p.drawText(QRectF(150, 280, w - 230, 520), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, title)
    f2 = QFont("Microsoft JhengHei UI")
    f2.setPixelSize(40)
    p.setFont(f2)
    p.setPen(QColor(255, 255, 255, 210))
    p.drawText(QRectF(152, 820, w - 230, 200), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, sub)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _cover(page, title: str, sub: str, color: str) -> None:
    page.insert_image(page.rect, stream=cover_png(title, sub, color))


def make_cover_book(out: Path, title: str, sub: str, color: str) -> Path:
    import pymupdf

    doc = pymupdf.open()
    _cover(doc.new_page(width=595, height=842), title, sub, color)
    for _ in range(3):
        page = doc.new_page(width=595, height=842)
        page.insert_htmlbox(pymupdf.Rect(64, 64, 531, 780), f"<h2>{title}</h2><p>{PARA1}</p><p>{PARA2}</p>")
    doc.set_metadata({"title": title})
    doc.save(out)
    doc.close()
    return out


# ---- 手寫筆跡：用手寫風格的字型輪廓當筆畫 -------------------------------------------------
def text_strokes(text: str, family: str, size: float, x: float, y: float, slant: float = 0.0):
    from PySide6.QtGui import QFont, QPainterPath, QTransform

    font = QFont(family)
    font.setPixelSize(max(1, int(size)))
    path = QPainterPath()
    path.addText(0, 0, font, text)
    path = QTransform(1, 0, -slant, 1, 0, 0).map(path)
    return [[(x + p.x(), y + p.y()) for p in poly] for poly in path.toSubpathPolygons() if len(poly) > 1]


def main() -> None:
    lang, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="notex-guide-"))
    os.environ["NOTEX_LANG"] = lang
    os.environ["NOTEX_THEME"] = "light"
    os.environ["NOTEX_PREFS"] = str(tmp / "prefs" / "prefs.json")
    os.environ["NOTEX_DATA_DIR"] = str(tmp / "data")

    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from notex.ui.page_curl import default_surface_format

    QSurfaceFormat.setDefaultFormat(default_surface_format())
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication([])
    from notex import translate
    from notex.app import MainWindow
    from notex.core.annotations import AddStroke, Note, SaveNote, Stroke
    from notex.core.library import Library
    from notex.i18n import install_qt_translations
    from notex.ui import ink
    from notex.ui.settings import SettingsDialog
    from notex.ui.theme import apply_theme

    apply_theme(app)
    install_qt_translations(app)
    t = TEXT[lang]

    def pump(sec: float = 0.3, cond=None) -> bool:
        end = time.time() + sec
        while time.time() < end:
            app.processEvents()
            if cond is not None and cond():
                return True
            time.sleep(0.01)
        return cond is None

    from notex.ui.chrome import Toast

    def shot(widget, name: str) -> None:
        pump(0.5)
        if Toast._current is not None:
            try:
                Toast._current.hide()
            except RuntimeError:
                pass
        widget.grab().save(str(out / f"{name}.png"))
        print("  ", name)

    # 書
    books_dir = tmp / "books"
    books_dir.mkdir()
    files = [make_cover_book(books_dir / f"{i}.pdf", ti, sub, col) for i, (ti, sub, col) in enumerate(COVERS[lang][1:])]
    textbook = make_textbook(books_dir / "textbook.pdf", COVERS[lang][0][0])
    lib = Library(tmp / "lib")
    win = MainWindow(lib)
    win.resize(W, H)
    win.show()
    win.shelf.import_paths([str(p) for p in [textbook, *files]])
    pump(0.6)
    pump(120, lambda: not win.importer.is_busy())
    pump(0.5)
    books = {b.title: b for b in lib.books()}
    tb = books[COVERS[lang][0][0]]
    lib.set_color(tb.id, "blue")
    lib.set_color(books[COVERS[lang][3][0]].id, "yellow")
    lib.set_color(books[COVERS[lang][1][0]].id, "red")
    lib.record_reading(books[COVERS[lang][2][0]].id, "p2", 0.45)
    lib.record_reading(tb.id, "p3", 0.6)
    win.shelf.reload()
    shot(win, "shelf")
    menu = win.shelf.build_shelves_menu()      # 書櫃名稱的下拉選單（說明書的小圖）
    menu.popup(win.shelf.btn_title.mapToGlobal(win.shelf.btn_title.rect().bottomLeft()))
    pump(0.6)
    shot(menu, "shelves")
    menu.close()

    # 筆記
    r = win.reader
    win._show_reader(tb.id)
    pump(20, lambda: r.page in r.fit_images)
    r.go_to(2)
    pump(20, lambda: r.page in r.fit_images)
    r.pencil.set_tool("pen")
    pump(1.0)
    a = r.annot
    k = r.page_key()
    hl = ink.HIGHLIGHT_COLORS
    import pymupdf

    with pymupdf.open(textbook) as d:
        pg = d[2]
        lines = [(pymupdf.Rect(ln["bbox"]), "".join(s["text"] for s in ln["spans"]))
                 for blk in pg.get_text("dict")["blocks"] for ln in blk.get("lines", [])]

        def line(prefix):
            return next(rect for rect, text in lines if text.startswith(prefix))

        l1 = line("The Laplace")
        l2 = line("coe") & pymupdf.Rect(0, 0, pg.search_for("equation in s.")[0].x1, 842)
        ex = pg.search_for("exists for s > a")[0]
        formula = line("L{f")
        example = line("Example 6.4")
    for rect, c in ((l1, hl[0]), (l2, hl[0]), (ex, hl[1])):
        yc = (rect.y0 + rect.y1) / 2 + 0.5
        a.undo.push(AddStroke(Stroke.new(k, "highlighter", c, ink.HIGHLIGHT_WIDTH, [(rect.x0 - 1, yc), (rect.x1 + 1, yc)])))
    # 公式外面一個手畫的圈
    cx, cy = (formula.x0 + formula.x1) / 2, (formula.y0 + formula.y1) / 2 + 1
    rx, ry = formula.width / 2 + 16, 14
    ring = [(cx + rx * math.cos(u / 36 * 2 * math.pi - 2.6) * (1 + 0.03 * u / 36),
             cy + ry * math.sin(u / 36 * 2 * math.pi - 2.6) * (1 + 0.05 * u / 36)) for u in range(39)]
    a.undo.push(AddStroke(Stroke.new(k, "pen", ink.PEN_COLORS[1], 1.3, ring)))
    # 例題底下畫波浪線、後面手寫一句
    y = example.y1 - 1
    wave = [(example.x0 + 70 + i * 2.0, y + 1.3 * math.sin(i * 0.9)) for i in range(int((example.width - 70) / 2) + 1)]
    a.undo.push(AddStroke(Stroke.new(k, "pen", ink.PEN_COLORS[2], 1.1, wave)))
    font = "DFKai-SB" if lang == "zh_TW" else "Ink Free"
    for s in text_strokes(t["note"], font, 18, example.x1 + 14, example.y1 - 2, slant=0.1):
        a.undo.push(AddStroke(Stroke.new(k, "pen", ink.PEN_COLORS[2], 0.6, s)))
    below = line("Solve for Y").y1 + 14
    a.undo.push(SaveNote(Note.new(k, "textbox", 64, below, t["box"], color=ink.PEN_COLORS[1], w=330, font_pt=14)))
    a.undo.push(SaveNote(Note.new(k, "sticky", 536, line("Solution").y0, t["sticky"], color=ink.NOTE_COLORS[0])))
    pump(1.2)
    shot(win, "notes")
    pc = r.pencil
    pc._pick_color(ink.PEN_COLORS[1])
    pc.open_picker()
    pump(0.8)
    if getattr(pc, "picker", None) is not None:
        shot(pc.picker, "picker")
        pc.picker.close()
    shot(pc, "pencil")

    # 手寫計算
    r.pencil.set_tool("hand")
    r.toggle_hw()
    pump(1.0)
    hw = r.hw
    for tex, mode in (("x^{2}-5x+6=0", "solve"), ("\\begin{cases}x+y=3\\\\x-y=1\\end{cases}", "solve"),
                      ("\\int_{0}^{\\pi}\\sin x\\,dx", "eval"), ("e^{i\\pi}+1", "eval")):
        hw.edit.setText(tex)
        hw.edit.textEdited.emit(tex)
        hw.submit(mode)
        pump(60, lambda: hw.entries and hw.entries[-1]["result"] is not None)
    strokes = text_strokes("2x + 3 = 11", "Ink Free", 34, 24, 70)
    hw.pad.set_strokes(strokes)
    pump(1.0)
    from PySide6.QtWidgets import QScrollArea

    for area in hw.findChildren(QScrollArea):   # 卡片捲回最上面：看得到二次方程式和聯立
        area.verticalScrollBar().setValue(0)
    pump(0.3)
    shot(win, "hw")
    r.toggle_hw()

    # 選字翻譯
    def fake(text, target=None, timeout=0, source="auto"):
        time.sleep(0.1)
        return translate.Result(t["translation"], "en", target or "zh-TW")

    translate.translate = fake
    r.pencil.set_tool("select")
    pump(10, lambda: bool(r.textsel.words()))
    w = r.textsel.words()

    def pt(x, y):
        o, z = r.canvas.page_rect().topLeft(), r.zoom
        return QPointF(o.x() + x * z, o.y() + y * z).toPoint()

    first = next(i for i, x in enumerate(w) if x[4] == "The")
    last = next(i for i, x in enumerate(w) if x[4] == "problem.")
    QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     pt(w[first][0] + 1, (w[first][1] + w[first][3]) / 2))
    QTest.mouseMove(r.canvas, pt(w[last][2] - 1, (w[last][1] + w[last][3]) / 2))
    QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       pt(w[last][2] - 1, (w[last][1] + w[last][3]) / 2))
    pump(5, lambda: r.translator.result is not None)
    shot(win, "translate")
    r.translator.hide()
    r.textsel.clear()

    # 閱讀：目錄側欄＋參考小窗停靠在下方
    r.pencil.set_tool("hand")
    r.go_to(1)
    pump(10, lambda: r.page in r.fit_images)
    r.toggle_drawer()
    r.drawer.show_tab(0)
    r.library.set_setting("ref_docked", True)
    r.go_to(3)
    pump(10, lambda: r.page in r.fit_images)
    r.pin_reference()
    pump(10, lambda: bool(r.refs))
    pump(0.5)
    r.refs[0].fit_width()
    pump(0.3)
    r.refs[0].scroll.verticalScrollBar().setValue(int(r.refs[0].scroll.verticalScrollBar().maximum() * 0.62))
    r.go_to(2)
    pump(10, lambda: r.page in r.fit_images)
    shot(win, "reading")
    for ref in list(r.refs):
        ref.close()
    r.toggle_drawer()

    # 搜尋
    r.finder.bar.open("Laplace")
    pump(3, lambda: "/" in r.finder.bar.count.text())
    shot(win, "search")
    r.finder.bar.close_bar()

    # 計算紙
    r.toggle_math()
    cells = [("latex", "$\\mathcal{L}\\{\\sin t\\} = \\frac{1}{s^2+1}$"),
             ("python", "Y = (1/(s**2 + 1) + 1)/(s**2 + 4)\napart(Y, s)"),
             ("python", "inverse_laplace_transform(Y, s, t)")]
    for kind, source in cells:
        r.math.run_cell(r.math.add_cell(kind, source=source))
    pump(90, lambda: not r.kernel.is_busy())
    pump(2)
    shot(win, "math")
    r.toggle_math()

    # 設定
    d = SettingsDialog(win, "translate")
    d.show()
    shot(d, "settings")
    d.close()

    r.close_book()
    win.close()
    print("ok", lang)


if __name__ == "__main__":
    main()
