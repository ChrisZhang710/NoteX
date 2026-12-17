"""M0 量測：渲染放主行程 vs 獨立行程，介面計時器會被卡多久。

做法：主執行緒跑一個每 10 ms 觸發的 QTimer（模擬 100 fps 的動畫／筆跡更新），
記錄相鄰兩次觸發的最大間隔。同時渲染 N 頁（scale 2.0，約等於 150% 縮放的高 DPI 螢幕）。
- A：在主執行緒直接用 PyMuPDF 渲染
- B：交給渲染行程，主執行緒只收結果

用法：python spikes/render_jitter.py [pdf] [頁數]
"""

from __future__ import annotations

import os
import statistics
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QCoreApplication, QTimer  # noqa: E402


class GapMeter:
    def __init__(self):
        self.last = None
        self.gaps: list[float] = []
        self.timer = QTimer()
        self.timer.setInterval(10)
        self.timer.timeout.connect(self.tick)

    def tick(self):
        now = time.perf_counter()
        if self.last is not None:
            self.gaps.append((now - self.last) * 1000)
        self.last = now

    def start(self):
        self.last, self.gaps = None, []
        self.timer.start()

    def stop(self):
        self.timer.stop()
        g = sorted(self.gaps)
        return {"max_gap_ms": round(g[-1], 1), "p95_gap_ms": round(g[int(len(g) * 0.95)], 1), "ticks": len(g)}


def run(pdf: Path, pages: int) -> dict:
    import pymupdf

    from notex.render.client import RenderClient

    app = QCoreApplication.instance() or QCoreApplication([])
    meter = GapMeter()
    results: dict = {}

    # ---- A：主執行緒渲染 ----
    doc = pymupdf.open(pdf)
    times: list[float] = []
    state = {"i": 0}

    def step_a():
        if state["i"] >= pages:
            results["main_thread"] = {**meter.stop(), "render_ms_median": round(statistics.median(times), 1),
                                      "render_ms_max": round(max(times), 1)}
            QTimer.singleShot(0, start_b)
            return
        t0 = time.perf_counter()
        doc[state["i"] % doc.page_count].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
        times.append((time.perf_counter() - t0) * 1000)
        state["i"] += 1
        QTimer.singleShot(0, step_a)

    # ---- B：渲染行程 ----
    client = RenderClient()
    b_times: list[float] = []

    def start_b():
        t0 = time.perf_counter()
        info = client.open(pdf).result(timeout=30)
        results["worker_open_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        meter.start()
        done = {"n": 0}

        def on_rendered(req_id, image):
            done["n"] += 1
            if done["n"] == pages:
                results["worker"] = {**meter.stop(), "render_ms_median": round(statistics.median(b_times), 1),
                                     "render_ms_max": round(max(b_times), 1)}
                client.shutdown()
                app.quit()

        client.rendered.connect(on_rendered)
        for p in range(pages):
            fut = client.render(info["doc"], p % info["page_count"], 2.0)
            fut.add_done_callback(lambda f: b_times.append(f.result().ms))

    meter.start()
    QTimer.singleShot(0, step_a)
    app.exec()
    return results


if __name__ == "__main__":
    pdf = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "samples" / "engineering_math.pdf"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    import json

    print(json.dumps(run(pdf, n), ensure_ascii=False, indent=2))
