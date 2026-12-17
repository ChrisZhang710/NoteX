"""書內連結的截圖：停留時的預覽小窗、跳頁後的「返回」鈕。

用法：.venv\\Scripts\\python spikes\\links_preview.py   輸出：spikes/out/link_popup.png、link_back.png
"""

import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "spikes" / "out"
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]


def main() -> None:
    import pymupdf
    from make_sample_pdf import build
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui.page_curl import default_surface_format
    from notex.ui.reader import ReaderWindow
    from notex.ui.theme import apply_theme

    OUT.mkdir(parents=True, exist_ok=True)
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    app = QApplication(sys.argv)
    apply_theme(app)
    shutil.rmtree(OUT / "devlib_links", ignore_errors=True)
    doc = pymupdf.open(build(OUT / "links_raw.pdf", pages=12))
    doc[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(60, 300, 200, 340), "page": 8,
                        "to": pymupdf.Point(0, 300)})
    doc.save(OUT / "links.pdf")
    doc.close()
    lib = Library(OUT / "devlib_links")
    book = lib.add_file(OUT / "links.pdf")
    lib.finish_import(book.id, 12)
    client = RenderClient()
    r = ReaderWindow(lib, client)
    r.resize(1200, 850)
    r.show()
    r.open_book(lib.get(book.id))

    def wait(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)

    wait(1.5)
    r.links.hover(r.links._links[0][0], r.mapToGlobal(QPoint(400, 300)))
    wait(1.0)
    r.links.popup.grab().save(str(OUT / "link_popup.png"))
    r.go_to_key("p8")
    wait(1.0)
    r.grab().save(str(OUT / "link_back.png"))
    r.shutdown()
    client.shutdown()
    lib.close()


if __name__ == "__main__":
    main()
