"""推廣用的示範動畫：實際開 NoteX 錄下「手寫算式→解出答案」與「拖過一段英文→翻譯」，存成 GIF 與 WebP。

用法：.venv\\Scripts\\python tools\\demo_clips.py [zh_TW|en ...]
輸出 promo/media/demo_<hw|translate>_<語言>.<gif|webp>。

每個語言在子行程跑（介面語言要在匯入 notex 之前決定）。辨識、計算、翻譯都是真的（翻譯會連 Google 翻譯）；
滑鼠游標是事後畫上去的（截圖不含游標）。假課本與手寫字型沿用 tools/guide_shots.py。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
OUT = ROOT / "promo" / "media"
LANGS = ("zh_TW", "en")
MAX_W = 960        # 動畫最寬幾像素（社群平台會再壓，太大只是檔案大）


def to_pil(img):
    from PIL import Image
    from PySide6.QtGui import QImage

    img = img.convertToFormat(QImage.Format.Format_RGB888)
    return Image.frombytes("RGB", (img.width(), img.height()), bytes(img.constBits()), "raw", "RGB", img.bytesPerLine())


def save_clip(frames, name: str) -> None:
    """frames：[(PIL 圖, 停留毫秒)]。GIF 給 Dcard、PTT、Discord；WebP 比較小，給網頁與 X。"""
    imgs = [f for f, _ in frames]
    durs = [d for _, d in frames]
    OUT.mkdir(parents=True, exist_ok=True)
    gif = OUT / f"{name}.gif"
    # 共用一個調色盤（介面顏色不多）：比每格各自量化小很多、也不會閃
    pal = imgs[-1].quantize(colors=255, method=2)
    q = [im.quantize(palette=pal, dither=0) for im in imgs]
    q[0].save(gif, save_all=True, append_images=q[1:], duration=durs, loop=0, optimize=True, disposal=1)
    webp = OUT / f"{name}.webp"
    imgs[0].save(webp, save_all=True, append_images=imgs[1:], duration=durs, loop=0, quality=82, method=6)
    print(f"  {gif.name} {gif.stat().st_size // 1024} KB, {webp.name} {webp.stat().st_size // 1024} KB, {len(imgs)} 格")


def run(lang: str) -> None:
    tmp = Path(tempfile.mkdtemp(prefix="notex-demo-"))
    os.environ["NOTEX_LANG"] = lang
    os.environ["NOTEX_THEME"] = "light"
    os.environ["NOTEX_PREFS"] = str(tmp / "prefs" / "prefs.json")
    os.environ["NOTEX_DATA_DIR"] = str(tmp / "data")

    from PySide6.QtCore import QPointF, QRect, Qt
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QSurfaceFormat
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QScrollArea

    from notex.ui.page_curl import default_surface_format

    QSurfaceFormat.setDefaultFormat(default_surface_format())
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication([])
    from guide_shots import COVERS, H, W, make_textbook, text_strokes

    from notex.app import MainWindow
    from notex.core.library import Library
    from notex.i18n import install_qt_translations
    from notex.ui.chrome import Toast
    from notex.ui.theme import apply_theme

    apply_theme(app)
    install_qt_translations(app)

    def pump(sec: float = 0.3, cond=None) -> bool:
        end = time.time() + sec
        while time.time() < end:
            app.processEvents()
            if cond is not None and cond():
                return True
            time.sleep(0.01)
        return cond is None

    win = None

    def grab(crop: QRect, cursor=None, kind: str = "pen"):
        if Toast._current is not None:
            try:
                Toast._current.hide()
            except RuntimeError:
                pass
        img = win.grab(crop).toImage()
        if cursor is not None:      # 截圖沒有游標：自己畫一個（筆尖或箭頭）
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            dpr = img.devicePixelRatio()
            x, y = (cursor.x() - crop.x()), (cursor.y() - crop.y())
            p.scale(1, 1)
            p.translate(x, y)
            if kind == "pen":
                p.setPen(QPen(QColor(255, 255, 255), 2.5))
                p.setBrush(QColor("#0A6CF5"))
                p.drawEllipse(QPointF(0, 0), 5.5, 5.5)
            else:
                path = QPainterPath()
                for px, py in ((0, 0), (0, 17), (4.5, 13), (7.5, 20), (10.5, 18.8), (7.5, 12), (13, 12)):
                    path.lineTo(px, py) if (px, py) != (0, 0) else path.moveTo(px, py)
                path.closeSubpath()
                p.setPen(QPen(QColor(255, 255, 255), 1.6))
                p.setBrush(QColor(20, 20, 20))
                p.drawPath(path)
            p.end()
            del dpr
        pil = to_pil(img)
        if pil.width > MAX_W:
            from PIL import Image
            pil = pil.resize((MAX_W, round(pil.height * MAX_W / pil.width)), Image.LANCZOS)
        return pil

    books_dir = tmp / "books"
    books_dir.mkdir()
    textbook = make_textbook(books_dir / "textbook.pdf", COVERS[lang][0][0])
    lib = Library(tmp / "lib")
    win = MainWindow(lib)
    win.resize(W, H)
    win.show()
    win.shelf.import_paths([str(textbook)])
    pump(0.6)
    pump(120, lambda: not win.importer.is_busy())
    tb = lib.books()[0]
    r = win.reader
    win._show_reader(tb.id)
    pump(20, lambda: r.page in r.fit_images)
    r.go_to(2)
    pump(20, lambda: r.page in r.fit_images)
    pump(1.0)

    # ---- 手寫算式 → 解 ----
    r.pencil.set_tool("hand")
    r.toggle_hw()
    pump(1.2)
    hw = r.hw
    full = text_strokes("x² − 5x + 6 = 0", "Ink Free", 36, 22, 74)
    pad_origin = hw.pad.mapTo(win, hw.pad.rect().topLeft())
    hw_tl = hw.mapTo(win, hw.rect().topLeft())     # 只錄手寫面板（直式，手機上剛好）
    crop = QRect(hw_tl.x() - 6, hw_tl.y(), hw.width() + 12, hw.height())
    frames = [(grab(crop), 700)]
    # 一筆一筆寫出來：每格多寫一小段
    total = sum(len(s) for s in full)
    step = max(3, total // 46)
    shown, done = 0, []
    for s in full:
        for i in range(1, len(s) + 1, step):
            hw.pad.set_strokes(done + [s[:i + 1]])
            shown += step
            pump(0.02)
            tip = s[min(i, len(s) - 1)]
            frames.append((grab(crop, QPointF(pad_origin.x() + tip[0], pad_origin.y() + tip[1])), 45))
        done.append(s)
    hw.pad.set_strokes(done)
    pump(0.3)
    frames.append((grab(crop), 600))
    hw.submit("solve")
    t0 = time.time()
    while not (hw.entries and hw.entries[-1]["result"] is not None) and time.time() - t0 < 60:
        pump(0.15)
        frames.append((grab(crop), 150))
    pump(0.4)
    for area in hw.findChildren(QScrollArea):
        area.verticalScrollBar().setValue(0)
    pump(0.3)
    result = hw.entries[-1]["result"] if hw.entries else None
    print("  手寫辨識：", hw.entries[-1].get("tex") if hw.entries else None, "→", result)
    frames.append((grab(crop), 3200))
    save_clip(frames, f"demo_hw_{lang}")
    r.toggle_hw()
    pump(0.6)

    # ---- 拖過一段英文 → 翻譯（真的連 Google 翻譯）----
    r.pencil.set_tool("select")
    pump(10, lambda: bool(r.textsel.words()))
    w = r.textsel.words()

    def pt(x, y):
        o, z = r.canvas.page_rect().topLeft(), r.zoom
        return QPointF(o.x() + x * z, o.y() + y * z).toPoint()

    first = next(i for i, x in enumerate(w) if x[4] == "The")
    last = next(i for i, x in enumerate(w) if x[4] == "problem.")
    page = r.canvas.page_rect()
    c0 = r.canvas.mapTo(win, page.topLeft().toPoint())
    crop = QRect(max(0, c0.x() - 40), max(0, c0.y() - 10), int(page.width() * r.zoom) + 80 if page.width() < 400 else
                 int(page.width()) + 80, int(win.height() * 0.62))
    crop = crop.intersected(win.rect())

    def win_pt(p):
        return r.canvas.mapTo(win, p)

    start = pt(w[first][0] + 1, (w[first][1] + w[first][3]) / 2)
    frames = [(grab(crop, QPointF(win_pt(start)), "arrow"), 800)]
    QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    pump(0.05)
    for i in range(first, last + 1):
        p = pt(w[i][2] - 1, (w[i][1] + w[i][3]) / 2)
        QTest.mouseMove(r.canvas, p)
        pump(0.03)
        frames.append((grab(crop, QPointF(win_pt(p)), "arrow"), 70))
    QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    t0 = time.time()
    while r.translator.result is None and time.time() - t0 < 20:
        pump(0.12)
        frames.append((grab(crop, QPointF(win_pt(p)), "arrow"), 120))
    pump(0.5)
    print("  翻譯：", getattr(r.translator.result, "text", None))
    frames.append((grab(crop, QPointF(win_pt(p)), "arrow"), 3600))
    save_clip(frames, f"demo_translate_{lang}")
    win.close()


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "--child":
        run(sys.argv[2])
        return 0
    langs = [a for a in sys.argv[1:] if a in LANGS] or list(LANGS)
    for lang in langs:
        print("錄", lang)
        subprocess.run([sys.executable, __file__, "--child", lang], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
