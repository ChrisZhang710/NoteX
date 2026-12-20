"""手寫計算板：方格紙書寫、停筆自動辨識、按「解／＝」計算、紀錄卡片、取消偵測、依書存檔。"""

import contextlib
import io
import time

import pytest
from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from notex.core.library import Library
from notex.mathx import formula_ocr
from notex.mathx.kernel import ExecResult
from notex.ui import hw_panel
from notex.ui.hw_panel import HandwritingPanel, WritingPad


def wait_until(cond, timeout=20.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


class FakeKernel(QObject):
    """hold=True：題目只排隊不算（測取消偵測）；否則像真的核心一樣下一輪事件迴圈回傳結果。"""

    finished = Signal(str, object)
    failed = Signal(str)

    def __init__(self, hold=False):
        super().__init__()
        self.hold = hold
        self.queue: list[tuple[str, str]] = []
        self.jobs: list[str] = []

    def execute(self, cell_id, code):
        self.jobs.append(cell_id)
        self.queue.append((cell_id, code))
        if not self.hold:
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, self._run_one)

    def _run_one(self):
        if not self.queue:
            return
        cell_id, code = self.queue.pop(0)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(code, {})
        self.finished.emit(cell_id, ExecResult(status="ok", outputs=[{"type": "stream", "name": "stdout",
                                                                      "text": buf.getvalue()}]))

    def running_id(self):
        return None

    def is_queued(self, cell_id):
        return any(c == cell_id for c, _ in self.queue)

    def interrupt(self):
        cancelled = [c for c, _ in self.queue]
        self.queue.clear()
        return cancelled


@pytest.fixture
def lib(tmp_path):
    before = set(QApplication.topLevelWidgets())
    library = Library(tmp_path / "lib")
    yield library
    for w in set(QApplication.topLevelWidgets()) - before:
        w.close()
        w.deleteLater()
    QApplication.processEvents()
    library.close()


def draw(pad: WritingPad, points: list[tuple[int, int]], button=Qt.MouseButton.LeftButton):
    QTest.mousePress(pad, button, Qt.KeyboardModifier.NoModifier, QPoint(*points[0]))
    for x, y in points[1:]:
        QTest.mouseMove(pad, QPoint(x, y))
    QTest.mouseRelease(pad, button, Qt.KeyboardModifier.NoModifier, QPoint(*points[-1]))


def test_pad_draw_undo_erase():
    pad = WritingPad()
    pad.resize(360, 220)
    pad.show()
    seen = []
    pad.changed.connect(lambda: seen.append(pad.version))
    draw(pad, [(20, 20), (60, 60), (100, 20)])
    draw(pad, [(150, 40), (200, 40)])
    assert len(pad.strokes) == 2 and seen
    assert pad.image() is not None
    draw(pad, [(170, 30), (175, 50)], Qt.MouseButton.RightButton)  # 右鍵擦過第二筆
    assert len(pad.strokes) == 1
    QTest.keyClick(pad, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)  # 復原擦掉的
    assert len(pad.strokes) == 2
    draw(pad, [(300, 200), (305, 205)], Qt.MouseButton.RightButton)  # 什麼都沒擦到：不留復原紀錄
    QTest.keyClick(pad, Qt.Key.Key_Delete)
    assert pad.is_empty()
    QTest.keyClick(pad, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)  # 清空也能復原
    assert len(pad.strokes) == 2
    pad.close()


def test_panel_flow(lib, monkeypatch):
    calls = []

    def fake_ocr(png, handwritten=True, cancelled=None, memory=None):
        calls.append(png)
        return ["x^{2}-5x+6=0", "x^{2}-5x+b=0"]

    monkeypatch.setattr(formula_ocr, "recognize_png", fake_ocr)
    kernel = FakeKernel()
    panel = HandwritingPanel(lib, kernel, lambda key: f"p.{key}", lambda: "P3")
    panel.resize(400, 700)
    panel.show()
    panel.set_book("b1")
    # 1) 停筆不會自動辨識（使用者可能還在寫）；按「辨識」才辨識，候選與 LaTeX 出現，方格紙位置不動
    pad_geo = panel.pad.geometry()
    draw(panel.pad, [(20, 40), (80, 90), (140, 40)])
    QTest.qWait(300)
    assert not calls and panel.edit.text() == ""
    panel.btn_recognize.click()
    assert wait_until(lambda: panel.edit.text() == "x^{2}-5x+6=0")
    assert panel.cand_box.count() == 2 and len(calls) == 1
    QApplication.processEvents()
    assert panel.pad.geometry() == pad_geo
    panel.btn_recognize.click()                        # 已經辨識過這份筆跡：不再辨識一次
    assert len(calls) == 1
    panel.btn_solve.click()
    assert panel.pad.is_empty() and panel.edit.text() == ""
    assert wait_until(lambda: panel.entries[0]["result"] is not None)
    e = panel.entries[0]
    assert e["result"]["paste"] == "$x = 2,\\; 3$" and e["page"] == "P3" and kernel.jobs[0].startswith("hw:")
    assert e["result"]["full"] == "$x^{2}-5x+6=0$ ⇒ $x = 2,\\; 3$"
    card = panel.cards[e["id"]]
    assert card.tag.text() == "p.P3" and card.btn_paste.isEnabled()
    # 2) 寫完馬上按「＝」（還沒辨識）：辨識好後自動接著算
    n = len(calls)
    draw(panel.pad, [(30, 30), (90, 30)])
    panel.btn_eval.click()
    assert wait_until(lambda: len(panel.entries) == 2 and panel.entries[1]["result"] is not None)
    assert len(calls) == n + 1  # 不會辨識兩次
    assert panel.entries[1]["mode"] == "eval"
    # 3) 卡片上的「也可能是」：同一張卡改用那個式子重算
    first = panel.entries[0]
    panel.recompute(first, "x^{2}-5x+4=0")
    assert wait_until(lambda: first["result"] is not None)
    assert first["result"]["paste"] == "$x = 1,\\; 4$" and len(panel.entries) == 2
    # 4) 沒有筆跡時直接打 LaTeX，Enter＝自動
    panel.edit.setText("5 \\times 4=")
    panel.edit.textEdited.emit(panel.edit.text())
    QTest.keyClick(panel.edit, Qt.Key.Key_Return)
    assert wait_until(lambda: len(panel.entries) == 3 and panel.entries[2]["result"] is not None)
    assert panel.entries[2]["result"]["paste"] == "$20$"
    # 5) 貼到書頁（整條算式連答案）、只貼答案、複製、改（筆跡放回板子）
    pasted = []
    panel.pasteRequested.connect(pasted.append)
    panel.cards[first["id"]].btn_paste.click()
    panel.cards[first["id"]].btn_answer.click()
    assert pasted == ["$x^{2}-5x+4=0$ ⇒ $x = 1,\\; 4$", "$x = 1,\\; 4$"]
    panel.cards[first["id"]].btn_copy.click()
    assert QApplication.clipboard().text() == "$x^{2}-5x+4=0$ ⇒ $x = 1,\\; 4$"
    assert hw_panel.full_text({"ok": True, "paste": "$7$"}) == "$7$"  # 舊紀錄沒有 full
    panel.edit_entry(first)
    assert len(panel.pad.strokes) == 1 and panel.edit.text() == "x^{2}-5x+4=0"
    panel.submit("solve")                                  # 放回來的 LaTeX 直接用，不用再辨識
    assert wait_until(lambda: len(panel.entries) == 4 and panel.entries[3]["result"] is not None)
    # 6) 換書再回來：紀錄還在（筆跡不存）
    panel.remove_entry(panel.entries[3])
    panel.set_book("b2")
    assert not panel.entries and not panel.cards
    panel.set_book("b1")
    assert [x["tex"] for x in panel.entries] == ["x^{2}-5x+4=0", "x^{2}-5x+6=0", "5 \\times 4="]
    assert all(x["strokes"] == [] for x in panel.entries)
    panel.shutdown()


def test_panel_detects_cancelled_jobs(lib, monkeypatch):
    monkeypatch.setattr(hw_panel, "CANCEL_CHECK_MS", 20)
    kernel = FakeKernel(hold=True)
    panel = HandwritingPanel(lib, kernel)
    panel._cancel_timer.setInterval(20)
    panel.set_book("b1")
    panel.edit.setText("1+1=")
    panel.submit("eval")
    entry = panel.entries[0]
    assert entry["job"] and kernel.is_queued(entry["job"])
    QTest.qWait(80)
    assert entry["job"]                                    # 還在排隊：不是取消
    kernel.interrupt()                                     # 計算紙按了中斷：排隊的被清掉而不通知
    assert wait_until(lambda: entry["job"] is None, 3)
    assert "取消" in entry["result"]["error"]
    assert panel.cards[entry["id"]].error.isVisibleTo(panel.cards[entry["id"]])
    panel.shutdown()


@pytest.mark.skipif(not formula_ocr.available(), reason="沒有公式辨識模型（tools/fetch_models.py）")
def test_pad_image_is_recognized():
    """板子上用滑鼠大小寫的「1+1=」（有勾的 1）：辨識圖的比例要和書頁一樣，正確答案在前 3 個。"""
    from notex.ui.ai_panel import image_png

    pad = WritingPad()

    def line(x0, y0, x1, y1, k=3):
        return [((x0 + (x1 - x0) * t / 10) * k, (y0 + (y1 - y0) * t / 10) * k) for t in range(11)]

    pad.strokes = [line(4, 17, 10, 10), line(10, 10, 10, 40), line(25, 25, 45, 25), line(35, 15, 35, 35),
                   line(54, 17, 60, 10), line(60, 10, 60, 40), line(75, 20, 95, 20), line(75, 30, 95, 30)]
    cands = formula_ocr.recognize_png(image_png(pad.image()))
    assert any(c.replace(" ", "") == "1+1=" for c in cands[:3]), cands


def test_stop_and_user_edit_guard(lib, monkeypatch):
    monkeypatch.setattr(formula_ocr, "recognize_png", lambda png, handwritten=True, cancelled=None, memory=None: ["c+2=", "5+2="])
    kernel = FakeKernel(hold=True)
    panel = HandwritingPanel(lib, kernel)
    panel.set_book("b1")
    # 使用者在辨識結果回來前自己打了 LaTeX：結果回來不蓋掉，只更新候選
    panel.pad.set_strokes([[(10, 10), (40, 40)]])
    panel.edit.setText("5+2=")
    panel.edit.textEdited.emit("5+2=")
    panel._recognize()
    assert wait_until(lambda: panel.cand_box.count() == 2)
    assert panel.edit.text() == "5+2="
    # 排隊中的題目按「停止」：不再等結果，之後回來的結果也不會寫進去
    panel.submit("eval")
    entry = panel.entries[0]
    card = panel.cards[entry["id"]]
    assert card.btn_stop.isVisibleTo(card)
    card.btn_stop.click()
    assert entry["job"] is None and entry["result"]["error"] == "已停止"
    assert not card.btn_stop.isVisibleTo(card)
    kernel._run_one()
    QApplication.processEvents()
    assert entry["result"]["error"] == "已停止"
    panel.shutdown()


def test_reader_panel(monkeypatch, tmp_path):
    """閱讀器：Ctrl+K 的面板、板子上的單鍵不觸發閱讀器快捷鍵、結果貼到書頁、下次開書記得開著。"""
    import sys
    from pathlib import Path

    from notex.render.client import RenderClient
    from notex.ui.reader import ReaderWindow

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from make_sample_pdf import build

    pdf = build(tmp_path / "書.pdf", pages=3)
    library = Library(tmp_path / "lib")
    book = library.add_file(pdf)
    library.finish_import(book.id, 3)
    client = RenderClient()
    r = ReaderWindow(library, client)
    try:
        r.resize(1300, 820)
        r.show()
        assert r.open_book(library.get(book.id))
        assert wait_until(lambda: r.page in r.fit_images)
        r.toggle_hw()
        assert r.hw.isVisible() and r.btn_hw.kind == "done"
        sizes = r.splitter.sizes()
        assert len(sizes) == 4 and sizes[0] >= 320 and sizes[2] > 0
        tool = r.pencil.tool
        r.hw.pad.setFocus()
        QTest.keyClick(r.hw.pad, Qt.Key.Key_P)             # 閱讀器的 P＝鋼筆，不該被觸發
        assert r.pencil.tool == tool
        r.hw.pasteRequested.emit("$x = 3$")
        _, notes = r.annot.page_data(r.page)
        assert any(n.kind == "textbox" and n.body == "$x = 3$" for n in notes)
        r.close_book()
        assert r.open_book(library.get(book.id))
        assert r.hw.isVisibleTo(r)                          # 記得上次開著
        r.toggle_hw()
        assert not r.hw.isVisible() and library.setting("hw_open") is False
    finally:
        r.pencil.set_tool("hand")
        r.close_book()
        r.shutdown()
        r.close()
        r.deleteLater()
        QApplication.processEvents()
        client.shutdown()
        library.close()


def test_panel_learns_corrections(lib, monkeypatch):
    """改了辨識結果再算：記進書庫的 ocr_memory（模型原本的第一名 → 使用者用的、筆跡），之後同樣的錯會自動改。"""
    import hashlib

    from notex.mathx import ocr_memory

    def fake_ocr(png, handwritten=True, cancelled=None, memory=None):
        formula_ocr._last = (hashlib.sha1(png).hexdigest(), None, r"2\bar{5}")
        cands = [r"2\bar{5}", "2^{5}"]
        return memory.rerank(cands, None) if memory is not None else cands

    monkeypatch.setattr(formula_ocr, "recognize_png", fake_ocr)
    monkeypatch.setattr(ocr_memory, "_last_learned", None)
    ocr_memory.for_library(lib).clear()
    panel = HandwritingPanel(lib, FakeKernel(), lambda key: key, lambda: "P1")
    panel.resize(400, 700)
    panel.show()
    panel.set_book("b1")
    for i in range(2):
        draw(panel.pad, [(20, 40 + i), (80, 90), (140, 40)])
        panel.btn_recognize.click()
        assert wait_until(lambda: panel.edit.text() == r"2\bar{5}")
        panel.edit.setText("25")                       # 使用者改掉
        panel.btn_eval.click()
    rows = lib._db.execute("SELECT top, tex, ink FROM ocr_memory").fetchall()
    assert len(rows) == 2 and rows[0][:2] == (r"2\bar{5}", "25") and rows[0][2].startswith("[[")
    draw(panel.pad, [(20, 60), (80, 90), (140, 40)])
    panel.btn_recognize.click()
    assert wait_until(lambda: panel.edit.text() == "25")   # 改過兩次：之後自動改好
    panel.close()
    ocr_memory.for_library(lib).clear()


def test_learn_menu(lib):
    """「學習」選單列出學會的改法、開關會存進設定。"""
    from notex.mathx import ocr_memory

    mem = ocr_memory.for_library(lib)
    mem.clear()
    for _ in range(2):
        mem.remember(None, r"\times=1", "x=1")
    panel = HandwritingPanel(lib, FakeKernel(), lambda key: key, lambda: "P1")
    panel._fill_learn_menu()
    texts = [a.text() for a in panel.learn_menu.actions()]
    assert any("學會自動改 1 種" in t for t in texts) and any("\\times  →  x" in t for t in texts)
    toggle = panel.learn_menu.actions()[0]
    toggle.setChecked(False)
    assert lib.setting("ocr_learn") is False
    panel.close()
    mem.clear()


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_buttons_fit_narrow_panel(lib, lang):
    """面板窄或英文字長時，按鈕分兩列，不會被擠到字被切掉；寬的時候一列。"""
    from notex import i18n

    try:
        i18n.set_language(lang)
        panel = HandwritingPanel(lib, FakeKernel(), lambda key: key, lambda: "P1")
        buttons = [panel.btn_undo, panel.btn_clear, panel.btn_recognize, panel.btn_eval, panel.btn_solve,
                   panel.btn_truth]
        for width in (300, 360, 480, 760):
            panel.resize(width, 760)
            panel.show()
            for _ in range(5):
                QApplication.processEvents()
            for b in buttons:
                go = b in (panel.btn_eval, panel.btn_solve, panel.btn_truth)
                pad = (6 if b.property("compact") else 16) if go else 12   # 樣式表的左右內距
                text = b.fontMetrics().horizontalAdvance(b.text())
                border = 0 if go else 2   # 綠色按鈕沒有框線
                assert b.width() - 2 * pad - border >= text, (lang, width, b.text(), b.width(), text)  # 字沒有被切掉
                assert b.mapTo(panel, b.rect().topRight()).x() <= panel.width()
        assert not panel.buttons.two_rows and panel.btn_eval.y() == panel.btn_undo.y()   # 760 寬：一列
        panel.resize(300, 760)
        QApplication.processEvents()
        assert panel.buttons.two_rows
        panel.close()
    finally:
        i18n.set_language("zh_TW")

