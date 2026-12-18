"""筆跡多的時候：資料庫多大、存一筆多久、翻到一頁讀多久、畫一頁多久。用暫存書庫，不碰真的書庫。

模擬「每頁寫滿」：手寫字一筆約 25 點（滑鼠／筆每移動 1.5 像素取一點），重畫用和閱讀器一樣的 ink.paint_page_ink。
用法：python spikes/ink_storage_benchmark.py
"""

import json
import math
import random
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "spikes" / "out"


def fake_stroke(page_key, rnd, n_points):
    from notex.core.annotations import Stroke

    x, y = rnd.uniform(40, 550), rnd.uniform(40, 800)
    angle, pts = rnd.uniform(0, 6.28), []
    for _ in range(n_points):
        angle += rnd.uniform(-0.6, 0.6)
        x, y = x + math.cos(angle) * 1.2, y + math.sin(angle) * 1.2
        pts.append((x, y))
    color = "#%06X" % rnd.randrange(1 << 24)            # 任意顏色
    return Stroke.new(page_key, "pen", color, rnd.uniform(0.5, 6.0), pts)


def main() -> None:
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication

    from notex.core.annotations import AnnotationStore
    from notex.core.library import Library
    from notex.ui import ink

    QApplication(sys.argv)
    root = OUT / "inkbench"
    shutil.rmtree(root, ignore_errors=True)
    lib = Library(root / "lib")
    pdf = root / "書.pdf"
    pdf.write_bytes(b"%PDF fake")
    book = lib.add_file(pdf)
    store = AnnotationStore(lib, book.id)
    rnd = random.Random(1)
    result = {}

    # 1. 一本 500 頁的書，每頁 150 筆（大約寫滿半頁字），共 75,000 筆
    pages, per_page = 500, 150
    t0 = time.perf_counter()
    times = []
    for p in range(pages):
        for _ in range(per_page):
            s = fake_stroke(f"p{p}", rnd, rnd.randint(10, 40))
            t = time.perf_counter()
            store.add_stroke(s)
            times.append(time.perf_counter() - t)
    total = time.perf_counter() - t0
    lib._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db = root / "lib" / "library.db"
    times.sort()
    result["書寫滿"] = {"筆數": pages * per_page, "資料庫 MB": round(db.stat().st_size / 1e6, 1),
                       "每筆 KB": round(db.stat().st_size / (pages * per_page) / 1024, 2),
                       "存一筆 ms（中位數／99%）": [round(times[len(times) // 2] * 1000, 3),
                                              round(times[int(len(times) * 0.99)] * 1000, 3)],
                       "總共秒": round(total, 1)}

    # 2. 翻到一頁：讀出這頁的筆跡
    t = time.perf_counter()
    for p in range(0, pages, 5):
        store.strokes(f"p{p}")
    result["翻頁讀一頁 ms（150 筆）"] = round((time.perf_counter() - t) / (pages / 5) * 1000, 2)

    # 3. 一頁寫到非常滿：2,000 筆；讀與畫各要多久（畫的是放大檢視一張 1100×1550 的圖）
    for _ in range(2000):
        store.add_stroke(fake_stroke("heavy", rnd, 30))
    t = time.perf_counter()
    heavy = store.strokes("heavy")
    read_ms = (time.perf_counter() - t) * 1000
    img = QImage(1100, 1550, QImage.Format.Format_RGB32)
    for n in (150, 500, 2000):
        img.fill(0xFFFFFF)
        p = QPainter(img)
        t = time.perf_counter()
        ink.paint_page_ink(p, heavy[:n], [], QPointF(0, 0), (595, 842), 1.85)
        p.end()
        result[f"畫一頁 ms（{n} 筆）"] = round((time.perf_counter() - t) * 1000, 1)
    result["讀一頁 ms（2,000 筆）"] = round(read_ms, 1)

    # 4. 刪掉一半再看檔案大小（SQLite 刪除後不會自動縮小）
    lib._db.execute("DELETE FROM strokes WHERE rowid % 2 = 0")
    lib._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    result["刪一半後 MB"] = round(db.stat().st_size / 1e6, 1)
    lib._db.execute("VACUUM")
    result["VACUUM 後 MB"] = round(db.stat().st_size / 1e6, 1)
    lib.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
