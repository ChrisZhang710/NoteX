"""鉛筆盒（顏色、粗細、選項）在一般與矮視窗、淺色與深色的樣子，以及編輯器的色塊。
輸出 spikes/out/pencil_<模式>_<工具>_<高>.png、pencil_<模式>_editor.png。用法：NOTEX_THEME=dark python spikes/pencil_preview.py
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "spikes" / "out"


def main() -> None:
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication

    from notex.core.annotations import Note
    from notex.ui import style
    from notex.ui.notes import NoteEditor
    from notex.ui.pencil_case import PencilCase

    app = QApplication(sys.argv)
    style.install(app)
    mode = os.environ.get("NOTEX_THEME", "light")
    pc = PencilCase()
    pc.show()
    shots = []
    for tool in ("pen", "highlighter", "shape"):
        pc.set_tool(tool)
        pc.set_widths({"pen": 2, "highlighter": 0}, notify=False)
        pc.colors[tool] = {"pen": "#7B1FA2", "highlighter": "#7FD3FF", "shape": "#E8710A"}[tool]
        for h in (820, 450):
            pc.resize(pc.width(), h)
            app.processEvents()
            shots.append(pc.grab().toImage())
    # 六張排成一列，比較好看
    w = sum(s.width() + 12 for s in shots)
    h = max(s.height() for s in shots)
    sheet = QImage(w, h, QImage.Format.Format_ARGB32)
    sheet.fill(style.c("bg"))
    p = QPainter(sheet)
    x = 0
    for s in shots:
        p.drawImage(x, 0, s)
        x += s.width() + 12
    p.end()
    sheet.save(str(OUT / f"pencil_{mode}.png"))
    for kind in ("textbox", "sticky"):
        dlg = NoteEditor(Note.new("p0", kind, 0, 0, "例子 $x^2$"), None, is_new=True)
        dlg.show()
        app.processEvents()
        dlg.grab().save(str(OUT / f"pencil_{mode}_{kind}.png"))
        dlg.reject()
    print("ok")


if __name__ == "__main__":
    main()
