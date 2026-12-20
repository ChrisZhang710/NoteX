"""v1 內建 AI 問答與 M6 手寫算式：離線公式辨識、SymPy 計算、確認小窗、AI 面板（AI 服務用假的，不連網）。"""

import time

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from notex.ai import providers
from notex.ai.providers import AiConfig
from notex.core.library import Library
from notex.mathx import formula_ocr, hw_compute
from notex.mathx.kernel import ExecResult


def wait_until(cond, timeout=20.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def lib(tmp_path):
    before = set(QApplication.topLevelWidgets())
    library = Library(tmp_path / "lib")
    yield library
    for w in set(QApplication.topLevelWidgets()) - before:  # 不要留下視窗影響後面的測試（滑鼠懸停）
        w.close()
        w.deleteLater()
    QApplication.processEvents()
    library.close()


# ---- 計算 -------------------------------------------------------------------
@pytest.mark.parametrize("tex, paste", [
    ("5 \\times 4=", "$20$"),
    ("5+2=", "$7$"),
    ("x^{2}-5x+6=0", "$x = 2,\\; 3$"),
    ("2x+3=11", "$x = 4$"),
    ("\\int_{0}^{1}x^{2}d x=", "$\\frac{1}{3}$"),
    ("\\int_{0}^{\\infty}e^{-2 t}d t", "$= \\frac{1}{2}$"),
    ("\\operatorname*{l i m}_{x \\to 0}\\frac{\\operatorname{s i n}x}{x}=", "$1$"),
    ("\\begin{cases}x+y=3\\\\x-y=1\\end{cases}", "$x = 2,\\; y = 1$"),
    ("\\frac{-4 \\pm \\sqrt{16-12}}{2}", "$= -1,\\; -3$"),
    ("\\sin(\\pi/6)", "$= \\frac{1}{2}$"),
    ("2+2=4", "T"),
    ("2+2=5", "F"),
    ("x^{2}-4<0", "$x \\in \\left(-2, 2\\right)$"),        # 不等式解出範圍
    ("\\sum_{k=1}^{10}k=", "$55$"),                      # 下標裡的 = 不是等號
    ("\\sum_{k=1}^{n}k=n", "$n = 0,\\; 1$"),
])
def test_compute(tex, paste):
    r = hw_compute.compute(tex)
    assert r["ok"], r
    assert r["paste"] == paste
    answer = paste.strip("$").removeprefix("= ")
    assert r["full"].rstrip("$").endswith(answer) and r["full"].count("$") % 2 == 0  # 整條：算式在前、答案在後
    assert len(r["full"]) > len(r["paste"])


_M = r"[\begin{matrix}2 & 4\\1 & 3\end{matrix}][\begin{matrix}1 & 4\\2 & 8\end{matrix}]"  # 手寫 [ ] 的辨識結果


@pytest.mark.parametrize("tex, paste", [
    (r"e^{i\pi}+1", "$= 0$"),                                     # i 是虛數單位
    (r"l i m_{x \rightarrow \infty} \frac{2 x}{x}", "$= 2$"),       # 沒有反斜線的 lim 不能變成 l·i·m
    (r"s i n ( \pi / 2 )+l n e^{2}", "$= 3$"),
    (r"l o g_{2} 8", "$= 3$"),
    (r"e^{i \pi}+1=0", "T"),
    (r"i^{2}=", "$-1$"),
    (r"\sum_{i=1}^{3}i", "$= 6$"),                                # 被 \sum 綁住的 i 照樣是變數
    (_M, r"$= \left[\begin{matrix}10 & 40\\7 & 28\end{matrix}\right]$"),
    (r"\left[ \begin{matrix} 2 \\ 1 \end{matrix} \right] \cdot \left[ \begin{matrix} 4 \\ 2 \end{matrix} \right]",
     "$= 10$"),                                                   # 向量內積
    (r"[\begin{matrix}2 \\ 1 \end{matrix}].[\begin{matrix}4 \\ 2 \end{matrix}]", "$= 10$"),  # · 被認成句點
    (r"\begin{bmatrix}1\\0\\0\end{bmatrix}\times\begin{bmatrix}0\\1\\0\end{bmatrix}",
     r"$= \left[\begin{matrix}0\\0\\1\end{matrix}\right]$"),       # 外積
    (r"\begin{bmatrix}1&2\\3&4\end{bmatrix}^{-1}=",
     r"$\left[\begin{matrix}-2 & 1\\\frac{3}{2} & - \frac{1}{2}\end{matrix}\right]$"),
    (r"\begin{vmatrix}1&2\\3&4\end{vmatrix}", "$= -2$"),
    (r"\left|\begin{array}{cc}a&b\\c&d\end{array}\right|", "$= a d - b c$"),
    (r"\det\begin{pmatrix}1&2\\3&4\end{pmatrix}", "$= -2$"),
    (r"\begin{bmatrix}1&2\\3&4\end{bmatrix}^{T}\begin{bmatrix}1\\1\end{bmatrix}",
     r"$= \left[\begin{matrix}4\\6\end{matrix}\right]$"),
    (r"2\begin{bmatrix}1&2\\3&4\end{bmatrix}-\begin{bmatrix}1&0\\0&1\end{bmatrix}",
     r"$= \left[\begin{matrix}1 & 4\\6 & 7\end{matrix}\right]$"),
])
def test_compute_complex_and_matrices(tex, paste):
    r = hw_compute.compute(tex)
    assert r["ok"], r
    assert r["paste"] == paste


def test_matrix_product_keeps_order():
    a, b = r"\begin{bmatrix}0&1\\1&0\end{bmatrix}", r"\begin{bmatrix}1&2\\3&4\end{bmatrix}"
    assert hw_compute.compute(a + b)["paste"] == r"$= \left[\begin{matrix}3 & 4\\1 & 2\end{matrix}\right]$"
    assert hw_compute.compute(b + a)["paste"] == r"$= \left[\begin{matrix}2 & 1\\4 & 3\end{matrix}\right]$"
    both = hw_compute.compute(a + r"\left(" + b + "+" + a + r"\right)")
    assert both["paste"] == r"$= \left[\begin{matrix}4 & 4\\1 & 3\end{matrix}\right]$"


def test_matrix_errors_are_readable():
    col = r"\begin{bmatrix}2\\1\end{bmatrix}"
    assert "內積" in hw_compute.compute(col + col)["error"]
    assert "行列式是 0" in hw_compute.compute(r"\begin{bmatrix}1&2\\2&4\end{bmatrix}^{-1}")["error"]
    assert "相加" in hw_compute.compute(col + "+1")["error"]
    assert "不一樣" in hw_compute.compute(r"\begin{bmatrix}1&2\\3\end{bmatrix}")["error"]


@pytest.mark.parametrize("tex, paste", [
    # 手寫的聯立大括號，模型實際認出來的樣子（scratchpad 實測）：不能被當成矩陣
    (r"\{\begin{matrix}x+y=3 \\ x-y=1 \end{matrix}", "$x = 2,\\; y = 1$"),
    (r"\{\begin{matrix}2 x+3 y=8 \\ x-y=-1 \end{matrix}\}", "$x = 1,\\; y = 2$"),
    (r"\{\begin{matrix}x+y+z &=6 \\ x-y &=0 \\ z &=3 \end{matrix}", "$x = \\frac{3}{2},\\; y = \\frac{3}{2},\\; z = 3$"),
    (r"\left\{\begin{array}{l}x+y=3\\x-y=1\end{array}\right.", "$x = 2,\\; y = 1$"),
    (r"\left\{\begin{cases}2x+3y=8\\x-y=-1\end{cases}\right.", "$x = 1,\\; y = 2$"),
    (r"\lbrace\begin{matrix}{x+y=3}\\{x-y=1}\end{matrix}", "$x = 2,\\; y = 1$"),   # 每列又包一層 { }
    (r"\{\begin{matrix}x^{2}+y^{2}=25\\x+y=7\end{matrix}", "$x = 3,\\; y = 4\\quad / \\quad x = 4,\\; y = 3$"),
])
def test_compute_systems(tex, paste):
    r = hw_compute.compute(tex)
    assert r["ok"] and r["kind"] == "solve", r
    assert r["paste"] == paste
    assert r["display"].startswith("$\\begin{cases}")  # 確認小窗畫成大括號


def test_system_without_solution_explains_why():
    r = hw_compute.compute(r"\{\begin{matrix}5 x+2=6 \\ 4 x-3=2 \end{matrix}")
    assert r["ok"] and r["paste"] == "無解"
    assert "第 1 條 $x = \\frac{4}{5}$" in r["display"] and "第 2 條 $x = \\frac{5}{4}$" in r["display"]
    r = hw_compute.compute(r"\{\begin{matrix}x+y=3\\x+y=4\end{matrix}")
    assert r["paste"] == "無解" and "第 1 條" not in r["display"]  # 一條有兩個未知數：不各自解
    # 真的矩陣（格子裡沒有等號）照樣當矩陣
    assert hw_compute.compute(r"\begin{matrix}1&2\\3&4\end{matrix}")["paste"].startswith("$= \\left[")


def test_quantified_i_is_a_variable():
    from notex.mathx import logic

    assert logic.evaluate(r"\forall i\in\mathbb{Z}, i^{2}\geq 0")["paste"] == "T"
    assert hw_compute._imaginary_i[0]  # 判斷完要恢復


def test_compute_errors_are_readable():
    assert not hw_compute.compute("3x+")["ok"]
    assert "沒寫完" in hw_compute.compute("5\\times")["error"]
    assert not hw_compute.compute("")["ok"]


def test_kernel_round_trip_format(capsys):
    hw_compute.run("5+2=", "auto")
    out = capsys.readouterr().out
    got = hw_compute.parse_output([{"type": "stream", "name": "stdout", "text": out}])
    assert got["paste"] == "$7$"
    assert hw_compute.parse_output([{"type": "error", "ename": "KeyboardInterrupt", "evalue": ""}])["error"] == "已中斷"


# ---- 離線辨識 -------------------------------------------------------------------
def test_clean_and_rank():
    assert formula_ocr.clean_latex(r"x \,=\,\frac { a } { b }") == r"x=\frac{a}{b}"
    assert formula_ocr.clean_latex(r"5 \times 4 =") == r"5 \times 4="
    ranked = formula_ocr.rank({r"\varsigma+2=": -0.3, "5+2=": -0.9, r"z_{+b}": -0.1})
    assert ranked[0] == "5+2="


needs_model = pytest.mark.skipif(not formula_ocr.available(), reason="沒有模型檔（tools/fetch_models.py）")


@needs_model
def test_recognize_printed_formula():
    from notex.mathx.latex import render_latex

    m = render_latex(r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}", size=28, inline=False)
    img = QImage(m.width() + 40, m.height() + 40, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.drawImage(20, 20, m)
    p.end()
    from notex.ui.ai_panel import image_png

    cands = formula_ocr.recognize_png(image_png(img), handwritten=False)
    assert cands and cands[0].replace(" ", "") == r"x=\frac{-b\pm\sqrt{b^{2}-4ac}}{2a}"


@needs_model
def test_recognize_drawn_strokes():
    """用程式畫的「1+1=」筆跡（像滑鼠寫的）：正確答案要在前 3 個候選裡。"""
    from notex.core.annotations import Stroke
    from notex.ui import ink
    from notex.ui.ai_panel import image_png

    def line(x0, y0, x1, y1):
        return Stroke.new("p0", "pen", "#2050C0", 1.2, [(x0 + (x1 - x0) * t / 10, y0 + (y1 - y0) * t / 10)
                                                         for t in range(11)])

    strokes = [line(4, 17, 10, 10), line(10, 10, 10, 40),                 # 1（有勾，像手寫）
               line(25, 25, 45, 25), line(35, 15, 35, 35),                # +
               line(54, 17, 60, 10), line(60, 10, 60, 40),                # 1
               line(75, 20, 95, 20), line(75, 30, 95, 30)]                # =
    img = ink.strokes_image(strokes)
    assert img.pixelColor(img.width() // 2, 2) == QColor("white")
    cands = formula_ocr.recognize_png(image_png(img))
    assert any(c.replace(" ", "") == "1+1=" for c in cands[:3]), cands


# ---- AI 服務層 --------------------------------------------------------------------
def test_ai_config_roundtrip(lib):
    cfg = AiConfig.load(lib)
    assert cfg.provider == "claude" and cfg.model() == "claude-opus-5-5"
    cfg.provider = "ollama"
    cfg.models["ollama"] = "llama3.2-vision:11b"
    cfg.key_override["gemini"] = "不該存檔"
    cfg.save(lib)
    again = AiConfig.load(lib)
    assert again.provider == "ollama" and again.model() == "llama3.2-vision:11b"
    assert again.key_override == {}
    assert "不該存檔" not in str(lib.setting("ai"))


def test_claude_request_shape(monkeypatch):
    """Claude：圖片用 base64 區塊、有 effort、opus 5.5 開啟伺服器端備援；拒答要翻成中文錯誤。"""
    import anthropic

    calls = {}

    class FakeStream:
        def __init__(self, stop="end_turn"):
            self.text_stream = iter(["你", "好"])
            self.stop = stop

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_final_message(self):
            return type("M", (), {"stop_reason": self.stop})()

    class FakeClient:
        def __init__(self, api_key=None):
            calls["key"] = api_key
            self.beta = type("B", (), {"messages": type("M", (), {"stream": self._stream})()})()
            self.messages = type("M", (), {"stream": self._stream})()

        def _stream(self, **kw):
            calls.update(kw)
            return FakeStream(calls.get("stop", "end_turn"))

    monkeypatch.setattr(anthropic, "Anthropic", FakeClient)
    monkeypatch.setattr(providers, "get_key", lambda p: "")
    cfg = AiConfig(key_override={"claude": "sk-test"})
    text = "".join(providers.stream_chat(cfg, [{"role": "user", "text": "hi", "images": [b"PNG"]}], "系統"))
    assert text == "你好"
    assert calls["key"] == "sk-test" and calls["model"] == "claude-opus-5-5"
    assert calls["fallbacks"] == "default" and calls["betas"] == ["server-side-fallback-2026-07-01"]
    assert calls["output_config"]["effort"] == "medium"
    block = calls["messages"][0]["content"][0]
    assert block["type"] == "image" and block["source"]["media_type"] == "image/png"
    calls["stop"] = "refusal"
    with pytest.raises(providers.AiError, match="拒絕"):
        "".join(providers.stream_chat(cfg, [{"role": "user", "text": "hi"}]))


def test_ollama_not_running_message(monkeypatch):
    cfg = AiConfig(provider="ollama", ollama_host="http://127.0.0.1:9")  # 沒有人在聽的埠
    with pytest.raises(providers.AiError, match="Ollama"):
        "".join(providers.stream_chat(cfg, [{"role": "user", "text": "hi"}]))


# ---- 面板與小窗 ---------------------------------------------------------------------
def test_ai_panel_streams_and_pastes(lib, monkeypatch):
    from notex.ui.ai_panel import AiPanel, to_rich

    seen = {}

    def fake_stream(cfg, messages, system="", **kw):
        seen["messages"], seen["system"] = messages, system
        yield "答案是 \\("
        yield "x^2\\)。"

    monkeypatch.setattr(providers, "stream_chat", fake_stream)
    panel = AiPanel(lib, context=lambda: "《測試書》的第 3 頁")
    panel.resize(420, 600)
    panel.show()
    pasted = []
    panel.pasteRequested.connect(pasted.append)
    img = QImage(40, 30, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    panel.attach_image(img)
    panel.input.setPlainText("這是什麼？")
    panel.send()
    assert wait_until(lambda: panel.task is None and panel.history)
    assert "第 3 頁" in seen["system"]
    assert seen["messages"][-1]["images"] and seen["messages"][-1]["images"][0].startswith(b"\x89PNG")
    assert panel.history[-1]["text"] == "答案是 \\(x^2\\)。"
    assert to_rich(panel.history[-1]["text"]) == "答案是 $x^2$。"
    assert not panel.attached
    from notex.ui.ai_panel import AnswerActions

    actions = panel.findChildren(AnswerActions)[-1]
    [b for b in actions.findChildren(type(panel.btn_send)) if b.text() == "貼到書頁"][0].click()
    assert pasted == ["答案是 $x^2$。"]
    panel.clear()
    assert not panel.history and not panel.findChildren(AnswerActions)


def test_ai_panel_error_shown(lib, monkeypatch):
    from notex.ui.ai_panel import AiPanel, Bubble

    def broken(*a, **k):
        raise providers.AiError("還沒設定 Gemini 金鑰")
        yield  # pragma: no cover

    monkeypatch.setattr(providers, "stream_chat", broken)
    panel = AiPanel(lib)
    panel.show()
    panel.input.setPlainText("hi")
    panel.send()
    assert wait_until(lambda: panel.task is None)
    bubble = panel.findChildren(Bubble)[-1]
    assert bubble.error and "金鑰" in bubble.text
    assert not panel.history


class FakeKernel(QObject):
    finished = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.jobs = []

    def is_started(self):
        return True

    def running_id(self):
        return None

    def interrupt(self):
        return []

    def execute(self, cell_id, code):
        self.jobs.append(cell_id)
        ns = {}
        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(code, ns)
        result = ExecResult(status="ok", outputs=[{"type": "stream", "name": "stdout", "text": buf.getvalue()}])
        self.finished.emit(cell_id, result)


def test_formula_dialog_flow(lib, monkeypatch):
    from notex.ui.formula_dialog import FormulaDialog

    monkeypatch.setattr(formula_ocr, "recognize_png", lambda png, handwritten=True, cancelled=None, memory=None: ["c+2=", "5+2="])
    placed = []
    img = QImage(60, 30, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    kernel = FakeKernel()
    dlg = FormulaDialog(b"png", img, True, kernel, lib, placed.append)
    dlg.show()
    assert wait_until(lambda: dlg.edit.text() == "c+2=")
    assert dlg.cand_row.count() >= 2
    dlg.cand_row.itemAt(1).widget().click()           # 選第 2 個候選
    assert dlg.edit.text() == "5+2="
    dlg.btn_eval.click()
    assert wait_until(lambda: dlg.btn_paste.isEnabled())
    assert kernel.jobs[0].startswith("hw:")
    dlg.btn_paste.click()
    assert placed == ["$7$"]
    # 修改 LaTeX 後舊結果作廢
    dlg2 = FormulaDialog(b"png", img, True, kernel, lib, placed.append)
    assert wait_until(lambda: dlg2.edit.text() == "c+2=")
    dlg2.edit.setText("x^2=4")
    dlg2.btn_solve.click()
    assert wait_until(lambda: dlg2.btn_paste.isEnabled())
    dlg2.edit.setText("x^2=9")
    assert not dlg2.btn_paste.isEnabled()
    dlg2.reject()


def test_reader_handwriting_and_ai(monkeypatch, tmp_path):
    """閱讀器：套索圈手寫 → 確認小窗；Ctrl+J 開 AI 面板；AI 回答存成便利貼。"""
    import sys
    from pathlib import Path

    from notex.core.annotations import AddStroke, Stroke
    from notex.render.client import RenderClient
    from notex.ui import formula_dialog
    from notex.ui.reader import ReaderWindow

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from make_sample_pdf import build

    pdf = build(tmp_path / "書.pdf", pages=4)
    library = Library(tmp_path / "lib")
    book = library.add_file(pdf)
    library.finish_import(book.id, 4)
    client = RenderClient()
    r = ReaderWindow(library, client)
    try:
        r.resize(1200, 820)
        r.show()
        assert r.open_book(library.get(book.id))
        assert wait_until(lambda: r.page in r.fit_images)
        opened = {}

        def fake_exec(self):
            opened["handwritten"] = self.handwritten
            self.place("$7$")
            return 1

        monkeypatch.setattr(formula_dialog.FormulaDialog, "exec", fake_exec)
        monkeypatch.setattr(formula_ocr, "recognize_png", lambda *a, **k: ["5+2="])
        r.recognize_handwriting()                         # 沒有圈選：換成套索並提示
        assert r.pencil.tool == "lasso" and not opened
        stroke = Stroke.new(r.page_key(), "pen", "#000000", 1.5, [(100, 100), (120, 120), (140, 100)])
        r.annot.undo.push(AddStroke(stroke))
        r.annot.lasso._select([stroke], [])
        r.recognize_handwriting()
        assert opened == {"handwritten": True}
        _, notes = r.annot.page_data(r.page)
        assert any(n.kind == "textbox" and n.body == "$7$" for n in notes)
        assert r.annot.lasso.box is None                  # 貼上後取消選取

        r.toggle_ai()
        assert r.ai.isVisible() and r.btn_ai.kind == "done"
        sizes = r.splitter.sizes()
        assert len(sizes) == 4 and sizes[0] >= 320 and sizes[3] > 0
        r.add_sticky_to_page("AI 說：$E=mc^2$")
        _, notes = r.annot.page_data(r.page)
        assert any(n.kind == "sticky" and "mc^2" in n.body for n in notes)
        assert "第" in r._ai_context() and r._page_image_for_ai() is not None
        r.toggle_ai()
        assert not r.ai.isVisible()
    finally:
        r.pencil.set_tool("hand")
        r.close_book()
        r.shutdown()
        r.close()
        r.deleteLater()
        QApplication.processEvents()
        client.shutdown()
        library.close()
