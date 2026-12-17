"""清單檢視、參考小窗、裁掉白邊、頁邊延伸、便利貼「+N」的截圖（spikes/out/b4_*.png）。用暫存書庫，不碰真的書庫。"""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
OUT = ROOT / "spikes" / "out"


def main() -> None:
    from make_sample_pdf import build
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from notex.app import MainWindow
    from notex.core.annotations import Note
    from notex.core.library import Library
    from notex.ui.page_curl import default_surface_format
    from notex.ui.theme import apply_theme

    shutil.rmtree(OUT / "b4lib", ignore_errors=True)
    files = []
    for i, name in enumerate(("工程數學", "電路學", "電磁學")):
        files.append(OUT / f"{name}.pdf")
        build(files[-1], pages=12 + i)
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(sys.argv)
    apply_theme(app)
    lib = Library(OUT / "b4lib")
    win = MainWindow(lib)
    win.resize(1180, 780)
    win.show()
    win.shelf.import_paths([str(f) for f in files])
    r = win.reader

    def shot(name, widget=None):
        (widget or win).grab().save(str(OUT / f"b4_{name}.png"))

    def open_book():
        shot("list")
        win.shelf._toggle_list(False)
        win.shelf._open(lib.books()[0].id)

    def add_notes():
        key = f"p{r.page}"
        for i in range(30):
            r.annot.store.save_note(Note.new(key, "sticky", 120, 100 + i * 20, f"第 {i + 1} 則註解"))
        r.annot._changed(key)

    steps = [(3500, lambda: win.shelf._toggle_list(True)), (500, open_book), (2500, lambda: r.go_to(5)),
             (1500, add_notes), (500, lambda: shot("more")), (100, r.pin_reference), (1200, lambda: shot("ref", r.refs[0])),
             (100, r.toggle_trim), (1200, lambda: shot("trim")), (200, lambda: r.go_to(7)),
             (800, lambda: r.toggle_extension("right")), (1500, lambda: shot("extend")),
             (100, lambda: r.next_page()), (220, lambda: shot("extend_turn")), (800, app.quit)]

    def run(i=0):
        if i < len(steps):
            QTimer.singleShot(steps[i][0], lambda: (steps[i][1](), run(i + 1)))

    run()
    app.exec()
    win.close()
    print("ok")


if __name__ == "__main__":
    main()
