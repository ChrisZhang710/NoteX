"""不開視窗的整體自我檢查：`python -m notex --selftest` 或 `NoteX.exe --selftest`。

主要用途是驗證「打包後的 EXE」裡每個關鍵零件都還能動：
渲染行程與匯出行程（multiprocessing）、PyMuPDF、LaTeX 排版、計算核心（同一支 EXE 以 --kernel 啟動）。
結果以 JSON 印出，並寫到 %LOCALAPPDATA%\\NoteX\\selftest.json；全部通過回傳 0。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import traceback
from pathlib import Path


def _check(results: dict, name: str, fn) -> None:
    t0 = time.perf_counter()
    try:
        detail = fn()
        results[name] = {"ok": True, "seconds": round(time.perf_counter() - t0, 2), "detail": detail}
    except Exception as exc:
        results[name] = {"ok": False, "seconds": round(time.perf_counter() - t0, 2),
                         "error": f"{exc}", "traceback": traceback.format_exc()}


def run_selftest() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    results: dict = {}

    def pdf_render():
        import pymupdf

        from .render.client import RenderClient

        path = Path(tempfile.gettempdir()) / "notex_selftest.pdf"
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 100), "NoteX selftest 自我檢查 F(s) = 1/(s^2+1)", fontname="china-t", fontsize=14)
        doc.save(path)
        client = RenderClient()
        try:
            info = client.open(path).result(timeout=60)
            res = client.render(info["doc"], 0, 2.0).result(timeout=60)
            return {"pages": info["page_count"], "image": [res.image.width(), res.image.height()], "ms": round(res.ms, 1)}
        finally:
            client.shutdown()

    def qt_translations():
        # 打包後 Qt 自己的中文翻譯（是／否、取消）要在：不然中文介面的對話框按鈕是英文
        from PySide6.QtCore import QLibraryInfo, QTranslator

        path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        t = QTranslator()
        if not t.load("qtbase_zh_TW", path):
            raise RuntimeError(f"找不到 qtbase_zh_TW.qm：{path}")
        cancel = t.translate("QPlatformTheme", "Cancel")
        if cancel != "取消":
            raise RuntimeError(f"翻譯不對：{cancel!r}")
        return cancel

    def latex():
        from .mathx.latex import render_latex

        img = render_latex(r"A = \begin{bmatrix} 2 & 1 \\ 1 & 3 \end{bmatrix},\ \int_0^\infty e^{-st}dt", size=20)
        return [img.width(), img.height()]

    def kernel():
        from .mathx.kernel import KernelSession

        k = KernelSession()
        try:
            startup = k.start()
            res = k.execute("laplace_transform(sin(t), t, s, noconds=True)")
            latex_out = res.first("text/latex")
            # 打包後最容易漏的：scipy 子模組、matplotlib 輸出圖、pint 單位、標準函式庫
            extra = k.execute(
                "import scipy.signal, scipy.integrate, fractions, statistics\n"
                "plt.plot([0, 1], [0, 1]); plt.show()\n"
                "print((5 * ureg.kiloohm * 2 * ureg.milliampere).to(ureg.volt))"
            )
            if extra.status != "ok" or not extra.first("image/png"):
                raise RuntimeError(f"套件檢查失敗：{extra.text()}")
            timer = threading.Timer(1.0, k.interrupt)
            timer.start()
            stopped = k.execute("while True:\n    pass", timeout=20)
            alive = k.execute("1 + 1").text().strip()
            from .mathx import hw_compute

            hw = hw_compute.parse_output(k.execute(hw_compute.kernel_code("x^{2}-5x+6=0", "solve")).outputs)
            if not hw or hw.get("paste") != "$x = 2,\\; 3$":
                raise RuntimeError(f"手寫算式計算失敗：{hw}")
            # 數值掃描（scipy.optimize）與微分方程（sympy.solvers.ode）打包後也要在
            for tex, want in (("e^{x}=3x", "$x \\approx 0.61906129,\\; 1.5121346$"), ("\\frac{dy}{dx}=y", "$y = C_{1} e^{x}$")):
                hw = hw_compute.parse_output(k.execute(hw_compute.kernel_code(tex, "solve")).outputs)
                if not hw or hw.get("paste") != want:
                    raise RuntimeError(f"手寫算式計算失敗：{hw}")
            truth = hw_compute.parse_output(k.execute(hw_compute.kernel_code(
                "\\forall x\\in\\mathbb{R}, x^{2}>0", "truth")).outputs)
            if not truth or truth.get("paste") != "F":
                raise RuntimeError(f"命題真假判定失敗：{truth}")
            return {"startup_s": round(startup, 2), "laplace": latex_out, "packages": extra.text().strip(),
                    "interrupt": stopped.status, "after_interrupt": alive}
        finally:
            k.shutdown()

    def export():
        """匯出用的子行程（另一個 multiprocessing 進入點，打包後也要能起來）。"""
        import multiprocessing as mp

        from .render.export import export_main

        path = Path(tempfile.gettempdir()) / "notex_selftest.pdf"
        dest = path.with_name("notex_selftest_out.pdf")
        page = {"source": 0, "size": (595, 842), "label": "", "notes": [], "images": [], "extend": (200, 0),
                "strokes": [{"tool": "pen", "color": "#1A3C8B", "width": 2, "points": [(50, 50), (90, 60)]}]}
        job = {"src": str(path), "dest": str(dest), "pages": [page],
               "grid": {"step": 14.2, "paper": "#F0F8EC", "minor": "#B0D8A8", "major": "#80C078"}}
        ctx = mp.get_context("spawn")
        q = ctx.Queue()
        proc = ctx.Process(target=export_main, args=(job, q))
        proc.start()
        try:
            while (msg := q.get(timeout=60))[0] == "progress":
                pass
        finally:
            proc.join(timeout=5)
        if msg[0] != "done":
            raise RuntimeError(msg[1])
        size = dest.stat().st_size
        dest.unlink()
        return {"bytes": size}

    def formula_ocr():
        """M6：內建的離線公式辨識模型（onnxruntime）與計算核心裡的 hw_compute。"""
        from PySide6.QtGui import QColor, QImage, QPainter

        from .mathx import formula_ocr as ocr
        from .mathx.latex import render_latex

        m = render_latex(r"\frac{1}{2}+x^{2}", size=28, inline=False)
        img = QImage(m.width() + 40, m.height() + 40, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        p.drawImage(20, 20, m)
        p.end()
        path = Path(tempfile.gettempdir()) / "notex_selftest_formula.png"
        img.save(str(path))
        cands = ocr.recognize_png(path.read_bytes(), handwritten=False)
        path.unlink()
        if not cands or cands[0].replace(" ", "") != r"\frac{1}{2}+x^{2}":
            raise RuntimeError(f"辨識結果不對：{cands[:3]}")
        return {"model": str(ocr.model_path()), "top": cands[0]}

    def text_ocr():
        """選字翻譯的框選：winocr.ps1 打包進去了（UTF-8 含 BOM），這台有辨識語言的話真的認一次。"""
        if os.name != "nt":
            return {"skipped": "Windows 專用（Windows.Media.Ocr）"}
        from PySide6.QtGui import QColor, QImage, QPainter

        from . import ocr
        from .mathx.latex import render_latex

        script = ocr.script_path()
        if script.read_bytes()[:3] != b"\xef\xbb\xbf":
            raise RuntimeError("winocr.ps1 不是 UTF-8 含 BOM（PowerShell 5.1 會讀壞）")
        # offscreen 模式的 QPainter 沒有系統字型，用 matplotlib 畫字
        m = render_latex(r"\mathrm{Laplace\ transform}", size=40, inline=False)
        img = QImage(m.width() + 80, m.height() + 80, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        p.drawImage(40, 40, m)
        p.end()
        path = Path(tempfile.gettempdir()) / "notex_selftest_ocr.png"
        img.save(str(path))
        try:
            raw = ocr.run_script(str(path))
        finally:
            path.unlink(missing_ok=True)
        languages = raw.get("available") or []
        if not languages:   # 看電腦裝了哪些語言，不算打包錯誤
            return {"script": str(script), "languages": [], "note": "這台 Windows 沒有文字辨識語言"}
        text = ocr.to_text(ocr.pick_lines(raw["images"][0] if raw["images"] else {}))
        if "Laplace" not in text:
            raise RuntimeError(f"辨識結果不對：{text!r}")
        return {"languages": languages, "text": text}

    def handwriting():
        """手寫轉文字（搜尋手寫）：winink.ps1 打包進去了（UTF-8 含 BOM），這台有手寫辨識的話認一次「中口」。"""
        if os.name != "nt":
            return {"skipped": "Windows 專用（Windows.UI.Input.Inking）"}
        from . import inkocr

        script = inkocr.script_path()
        if script.read_bytes()[:3] != b"\xef\xbb\xbf":
            raise RuntimeError("winink.ps1 不是 UTF-8 含 BOM（PowerShell 5.1 會讀壞）")
        names = inkocr.recognizers()
        if not names:   # 看電腦裝了哪些手寫辨識，不算打包錯誤
            return {"script": str(script), "recognizers": [], "note": "這台 Windows 沒有手寫辨識"}

        def line(a, b):
            n = 20
            return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]

        def kou(x, y, w, h):  # 口：左直、橫折、底橫
            return [line((x, y), (x, y + h)), line((x, y), (x + w, y)) + line((x + w, y), (x + w, y + h))[1:],
                    line((x, y + h), (x + w, y + h))]

        # 寫「中口」：只有一個「口」會被當成畫的方框（圖），不是字
        strokes = kou(20, 28, 28, 16) + [line((34, 20), (34, 54))] + kou(70, 26, 22, 22)
        words = inkocr.recognize({"p": strokes}).get("p", [])
        candidates = [t for w in words for t in w["t"]]
        if "口" not in candidates and "中" not in candidates:
            raise RuntimeError(f"辨識結果不對：{candidates[:5]}")
        return {"recognizers": names, "top": candidates[0]}

    def ai_clients():
        """三家 AI 的套件與 Windows 認證管理員（keyring）在打包後都載得到（不連網）。"""
        import anthropic
        import keyring
        import ollama
        from google import genai

        backend = type(keyring.get_keyring()).__name__
        if "fail" in backend.lower() or "null" in backend.lower():
            raise RuntimeError(f"keyring 沒有可用的後端：{backend}")
        return {"anthropic": anthropic.__version__, "genai": genai.__version__ if hasattr(genai, "__version__")
                else "ok", "ollama": "ok" if ollama.Client else "", "keyring": backend}

    def icons():
        """工具列的 SVG 圖示打包進去了、QtSvg 載得到，而且真的畫得出東西。"""
        from PySide6.QtGui import QColor

        from .ui import icons as ic
        from .ui.pencil_case import ICONS

        blank = []
        for name in ICONS.values():
            img = ic.pixmap(name, QColor("#1D1D1F"), 24).toImage()
            if not any(img.pixelColor(x, y).alpha() for x in range(24) for y in range(24)):
                blank.append(name)
        if blank:
            raise RuntimeError(f"圖示畫不出來：{blank}")
        return {"count": len(ICONS)}

    def guide():
        """使用說明書（中英兩本）打包進去了，而且是完整的 PDF。"""
        from .guide import guide_path

        sizes = {}
        for lang in ("zh_TW", "en"):
            path = guide_path(lang)
            if path is None or path.name != f"guide_{lang}.pdf":
                raise RuntimeError(f"沒有 {lang} 的說明書")
            data = path.read_bytes()
            if not data.startswith(b"%PDF") or b"%%EOF" not in data[-1024:]:
                raise RuntimeError(f"{path.name} 不完整")
            sizes[lang] = len(data) // 1024
        return {"kb": sizes}

    _check(results, "pdf_render", pdf_render)
    _check(results, "guide", guide)
    _check(results, "export", export)
    _check(results, "latex", latex)
    _check(results, "kernel", kernel)
    _check(results, "formula_ocr", formula_ocr)
    _check(results, "text_ocr", text_ocr)
    _check(results, "handwriting", handwriting)
    _check(results, "ai_clients", ai_clients)
    _check(results, "icons", icons)
    _check(results, "qt_translations", qt_translations)

    ok = all(r["ok"] for r in results.values())
    results["all_ok"] = ok
    text = json.dumps(results, ensure_ascii=False, indent=2)
    print(text)
    try:
        from .paths import local_app_dir

        (local_app_dir() / "selftest.json").write_text(text, encoding="utf-8")
    except Exception:
        pass
    return 0 if ok else 1
