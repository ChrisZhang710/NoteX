"""M0 量測：捲頁動畫幀率。會真的開一個視窗跑幾秒，自動連續翻頁後關閉。

輸出：
- 平均 fps、每幀時間中位數 / p99 / 最慢
- spikes/out/curl_mid.png：翻頁中途截圖
- spikes/out/curl_static.png：固定拉到某個位置的截圖（用來檢查著色效果）

用法：python spikes/curl_benchmark.py [--no-vsync] [--seconds 6]
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, QTimer  # noqa: E402
from PySide6.QtGui import QImage, QSurfaceFormat  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from notex.ui.page_curl import PageCurlWidget, default_surface_format  # noqa: E402


def render_pages(pdf: Path, first: int, count: int, height_px: int) -> list[QImage]:
    import pymupdf

    doc = pymupdf.open(pdf)
    out = []
    for i in range(first, first + count):
        page = doc[i % doc.page_count]
        scale = height_px / page.rect.height
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        out.append(QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy())
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-vsync", action="store_true")
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--pdf", default=str(ROOT / "samples" / "engineering_math.pdf"))
    args = ap.parse_args()

    QSurfaceFormat.setDefaultFormat(default_surface_format(vsync=not args.no_vsync))
    app = QApplication(sys.argv)
    w = PageCurlWidget()
    from notex.ui import skin

    w.paint_background = lambda p, area, page: skin.paint_desk(p, area, page, 0.4)  # 和閱讀器一樣的背景
    w.resize(1100, 900)
    w.setWindowTitle("NoteX 捲頁量測")
    dpr = app.primaryScreen().devicePixelRatio()
    pages = render_pages(Path(args.pdf), 4, 12, int(860 * dpr))
    state = {"i": 0, "turns": 0, "gl_error": None}
    w.glFailed.connect(lambda msg: state.__setitem__("gl_error", msg))
    w.setPages(pages[0], pages[1], 0, 1)
    out_dir = ROOT / "spikes" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    def next_turn(_direction=1):
        state["i"] += 1
        state["turns"] += 1
        i = state["i"] % (len(pages) - 1)
        w.setPages(pages[i], pages[i + 1], i, i + 1)  # 給 key：貼圖快取，翻過的頁不重新上傳
        QTimer.singleShot(120, w.turnForward)  # 像真人一樣翻完停一下（新頁貼圖在這段靜止時上傳）

    w.turnFinished.connect(next_turn)

    def snapshot_mid():
        state["snap_frame"] = len(w.frame_times)  # 截圖本身約 65 ms，這一幀不算進統計
        w.grabFramebuffer().save(str(out_dir / "curl_mid.png"))

    def finish():
        w.turnFinished.disconnect(next_turn)
        snap = state.get("snap_frame")
        # grabFramebuffer 會自己呼叫一次 paintGL，所以截圖那幀和下一幀都排除
        frames = [t * 1000 for i, t in enumerate(w.frame_times) if i >= 5 and i not in (snap, (snap or 0) + 1)]
        slow = [(i, round(t, 1)) for i, t in enumerate(frames) if t > 20]
        frames.sort()
        stats = {
            "vsync": not args.no_vsync,
            "refresh_hz": round(app.primaryScreen().refreshRate(), 1),
            "frames": len(frames),
            "turns": state["turns"],
            "avg_fps": round(1000 / statistics.mean(frames), 1) if frames else 0,
            "frame_ms_median": round(statistics.median(frames), 2) if frames else None,
            "frame_ms_p99": round(frames[int(len(frames) * 0.99)], 2) if frames else None,
            "frame_ms_worst": round(max(frames), 2) if frames else None,
            "slow_frames_over_20ms": slow,  # (第幾幀, 毫秒)；只有第一次翻頁的話是驅動暖機，可忽略
            "gl_error": state["gl_error"],
            "gl_version": w.context().format().version() if w.context() else None,
        }
        # 固定姿勢截圖
        pw, ph = w._page_size()
        w.setPages(pages[2], pages[3])
        w._corner, w._mouse, w._curling = QPointF(pw, ph), QPointF(pw * 0.42, ph * 0.62), True
        w.repaint()
        w.grabFramebuffer().save(str(out_dir / "curl_static.png"))
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        app.quit()

    w.show()
    QTimer.singleShot(300, w.turnForward)
    QTimer.singleShot(int(300 + w.turn_duration * 1000 * 0.55), snapshot_mid)
    QTimer.singleShot(int(args.seconds * 1000), finish)
    app.exec()


if __name__ == "__main__":
    main()
