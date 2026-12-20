"""選字翻譯：解析 Google 翻譯的回覆、選取 PDF 文字、翻譯小窗（不連網：translate 換成假的）。"""

import io
import time
import urllib.error

import pymupdf
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from notex import translate
from notex.core.library import Library
from notex.ui.text_select import join_words, nearest, word_span

# 端點的真實回覆格式（2026-12 抓的樣本，單字含詞性與音標）
WORD_REPLY = [[["卷積", "convolution", None, None, 11], [None, None, "Juàn jī", "ˌkänvəˈlo͞oSH(ə)n"]],
              [["noun", ["回旋", "卷積", "卷旋"], [["回旋", ["convolution"]]], "convolution", 1]], "en"]
SENTENCE_REPLY = [[["拉普拉斯變換將微分方程式", "The Laplace transform converts a differential equation ", None, None, 3],
                   ["轉換為代數方程式。", "into an algebraic equation.", None, None, 3]], None, "en"]


def wait_until(cond, timeout=20.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


# ---- translate.py ------------------------------------------------------------------
def test_parse_word_and_sentence():
    r = translate.parse(WORD_REPLY, "zh-TW")
    assert r.text == "卷積" and r.phonetic == "ˌkänvəˈlo͞oSH(ə)n" and r.senses == [("noun", ["回旋", "卷積", "卷旋"])]
    r = translate.parse(SENTENCE_REPLY, "zh-TW")
    assert r.text == "拉普拉斯變換將微分方程式轉換為代數方程式。" and r.senses == [] and r.source == "en"
    with pytest.raises(translate.TranslateError):
        translate.parse({"unexpected": 1}, "en")
    with pytest.raises(translate.TranslateError):
        translate.parse([[]], "en")


def test_clean_and_targets():
    assert translate.clean("The Laplace trans-\nform of\nf(t)") == "The Laplace transform of f(t)"
    assert translate.clean("拉普拉斯\n轉換") == "拉普拉斯轉換"
    assert translate.default_target("convolution") == "zh-TW"
    assert translate.default_target("卷積") == "en"
    assert translate.is_single_word("convolution") and not translate.is_single_word("two words")
    assert translate.cambridge_url("Convolution") == \
        "https://dictionary.cambridge.org/dictionary/english-chinese-traditional/convolution"


def test_request_and_errors(monkeypatch):
    sent = {}

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(req, timeout):
        sent["url"], sent["body"] = req.full_url, req.data.decode()
        import json
        return Reply(json.dumps(WORD_REPLY).encode())

    monkeypatch.setattr(translate.urllib.request, "urlopen", fake_open)
    r = translate.translate("convolution")
    assert r.text == "卷積" and sent["url"] == translate.ENDPOINT
    assert "tl=zh-TW" in sent["body"] and "dt=bd" in sent["body"]      # 單字才要字典

    def limited(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(translate.urllib.request, "urlopen", limited)
    with pytest.raises(translate.TranslateError, match="限制"):
        translate.translate("hello world")

    def offline(req, timeout):
        raise urllib.error.URLError("no network")

    monkeypatch.setattr(translate.urllib.request, "urlopen", offline)
    with pytest.raises(translate.TranslateError, match="網路"):
        translate.translate("hello")
    with pytest.raises(translate.TranslateError):
        translate.translate("   ")
    with pytest.raises(translate.TranslateError, match="太長"):
        translate.translate("a" * (translate.MAX_CHARS + 1))


def test_join_words_and_nearest():
    words = [[0, 0, 10, 10, "Laplace", 0, 0, 0], [12, 0, 30, 10, "transform", 0, 0, 1],
             [0, 20, 10, 30, "of", 0, 1, 0], [0, 40, 5, 50, "拉普", 1, 0, 0], [5, 40, 10, 50, "拉斯", 1, 0, 1]]
    assert join_words(words[:3]) == "Laplace transform\nof"
    assert join_words(words[3:]) == "拉普拉斯"           # 中文字之間不加空白
    assert nearest(words, 15, 5) == 1                    # 在字上
    assert nearest(words, 40, 24) == 2                   # 不在字上：找最近的那一行
    assert nearest([], 0, 0) is None
    same_word = [[0, 0, 20, 10, "H(s)", 0, 0, 3], [20, 0, 30, 10, "轉", 0, 0, 3], [30, 0, 40, 10, "移", 0, 0, 3]]
    assert join_words(same_word) == "H(s)轉移"             # 同一個詞裡的幾筆直接接


def test_text_units_split_chinese_by_character():
    """中文一個字一筆（才能一個字一個字選）、英文一個單字一筆；雙擊中文選到標點為止。"""
    from notex.render.worker import text_units

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "拉普拉斯轉換，H(s)轉移函數 Laplace。", fontsize=14, fontname="china-t")
    units = text_units(page)
    doc.close()
    assert [u[4] for u in units] == ["拉", "普", "拉", "斯", "轉", "換", "，", "H(s)", "轉", "移", "函", "數",
                                     "Laplace", "。"]
    assert all(u[2] > u[0] and u[3] > u[1] for u in units)
    assert all(units[i][0] < units[i + 1][0] for i in range(len(units) - 1))   # 由左而右
    assert join_words(units) == "拉普拉斯轉換，H(s)轉移函數 Laplace。"
    assert join_words(units[2:5]) == "拉斯轉"
    assert word_span(units, 1) == (0, 5)       # 雙擊中文：到標點為止
    assert word_span(units, 9) == (8, 11)      # 轉移函數（前面的 H(s) 是英文，不算）
    assert word_span(units, 12) == (12, 12)    # 英文：那個單字
    assert word_span(units, 6) == (6, 6)       # 標點本身


# ---- 閱讀器裡選字 -------------------------------------------------------------------
@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from notex.render.client import RenderClient

    tmp = tmp_path_factory.mktemp("trans")
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "The Laplace transform converts", fontsize=14)
    page.insert_text((72, 124), "differential equations.", fontsize=14)
    doc.new_page(width=595, height=842)          # 第二頁沒有文字（像掃描版）
    pdf = tmp / "text.pdf"
    doc.save(pdf)
    doc.close()
    lib = Library(tmp / "lib")
    book = lib.add_file(pdf)
    lib.finish_import(book.id, 2)
    client = RenderClient()
    yield lib, client, book.id
    client.shutdown()
    lib.close()


@pytest.fixture
def reader(env, monkeypatch):
    from notex.ui.reader import ReaderWindow

    calls = []

    def fake(text, target=None, timeout=0, source="auto"):
        calls.append((text, target, source))
        return translate.Result(f"[{target}] {translate.clean(text)}", "en", target or "zh-TW")

    monkeypatch.setattr(translate, "translate", fake)
    lib, client, book_id = env
    r = ReaderWindow(lib, client)
    r.calls = calls
    r.resize(1100, 820)
    r.show()
    assert r.open_book(lib.get(book_id))
    assert wait_until(lambda: r.page in r.fit_images)
    r.go_to(0)                     # 書會打開在上次讀到的頁
    yield r
    r.pencil.set_tool("hand")
    r.close_book()
    r.close()
    r.deleteLater()


def point(r, x, y) -> QPoint:
    o, z = r.canvas.page_rect().topLeft(), r.zoom
    return QPointF(o.x() + x * z, o.y() + y * z).toPoint()


def test_drag_selects_and_translates(reader):
    r = reader
    r.pencil.set_tool("select")
    assert r.mode == "canvas"
    assert wait_until(lambda: r.textsel.words())
    words = r.textsel.words()
    assert [w[4] for w in words][:2] == ["The", "Laplace"]
    first, last = words[0], words[-1]
    start = point(r, first[0] + 1, (first[1] + first[3]) / 2)
    end = point(r, last[2] - 1, (last[1] + last[3]) / 2)
    QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(r.canvas, end)
    QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    assert r.textsel.text() == "The Laplace transform converts\ndifferential equations."
    assert wait_until(lambda: r.translator.result is not None)
    assert r.calls[-1][0] == r.textsel.text()
    assert r.translator.isVisible() and "Laplace transform converts differential" in r.translator.output.text()
    assert not r.translator.btn_cambridge.isVisible()        # 不是單字
    # 複製
    r.copy_selected_text()
    assert QApplication.clipboard().text() == r.textsel.text()
    # 自動挑「英文 → 繁體中文」；手動換成「繁體中文 → 英文」再翻一次（連來源語言一起告訴 Google）
    box = r.translator.pair_box
    assert box.currentText() == "英文 → 繁體中文" and r.calls[-1][1:] == ("zh-TW", "auto")
    box.setCurrentIndex(box.findData(1))
    box.activated.emit(box.currentIndex())
    assert wait_until(lambda: r.calls[-1][1:] == ("en", "zh-TW") and r.translator.result is not None
                      and r.translator.result.target == "en")
    # 存成便利貼
    before = len(r.annot.store.notes(r.page_key()))
    r.translator.btn_sticky.click()
    notes = r.annot.store.notes(r.page_key())
    assert len(notes) == before + 1 and "[en]" in notes[-1].body
    for n in notes:
        r.annot.store.delete_note(n)


def test_click_does_not_translate_but_double_click_does(reader):
    r = reader
    r.pencil.set_tool("select")
    assert wait_until(lambda: r.textsel.words())
    w = r.textsel.words()[1]   # Laplace
    pos = point(r, (w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
    n = len(r.calls)
    QTest.mouseClick(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    QApplication.processEvents()
    assert len(r.calls) == n and r.textsel.text() == "" and not r.translator.isVisible()
    QTest.mouseDClick(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    assert r.textsel.text() == "Laplace"
    assert wait_until(lambda: r.translator.result is not None)
    assert r.translator.btn_cambridge.isVisible()             # 英文單字：可以查劍橋
    r.go_to(1)                                                 # 換頁：選取與小窗都清掉
    assert r.textsel.text() == "" and not r.translator.isVisible()


def drag(r, a, b):
    QTest.mousePress(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(r.canvas, b)
    QTest.mouseRelease(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)


@pytest.fixture
def fake_ocr(monkeypatch):
    from notex import ocr

    seen = []

    def recognize(png, timeout=0, **kw):
        seen.append(png)
        seen.kw = kw
        if seen.fail:
            raise ocr.OcrError("框裡沒有認出文字")
        return "Step response\n\nTime t (seconds)"

    seen = type("Seen", (list,), {"fail": False})()
    monkeypatch.setattr(ocr, "recognize_png", recognize)
    return seen


def test_page_without_text_layer(reader, fake_ocr):
    r = reader
    r.go_to(1)
    r.pencil.set_tool("select")
    assert wait_until(lambda: r.textsel.words() == [])
    # 只點一下（沒拖）：什麼都不做
    QTest.mouseClick(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(r, 100, 100))
    assert r.textsel.text() == "" and not r.translator.isVisible() and not fake_ocr
    # 拖一個框：渲染那塊、辨識、翻譯
    drag(r, point(r, 100, 200), point(r, 400, 320))
    area = r.textsel.area
    assert area is not None and abs(area.width() - 300) < 2 and abs(area.height() - 120) < 2
    assert wait_until(lambda: r.translator.result is not None)
    from PySide6.QtGui import QImage
    img = QImage.fromData(fake_ocr[-1])
    # 小框放大 6 倍、往外多 2 point、四周補 32 像素白邊再認
    assert abs(img.width() - (304 * 6 + 64)) <= 6 and abs(img.height() - (124 * 6 + 64)) <= 6
    assert r.calls[-1][0] == "Step response\n\nTime t (seconds)"
    assert r.translator.output.text() == "[zh-TW] Step response\nTime t (seconds)"
    assert r.translator.btn_source.isVisible() and r.translator.isVisible()
    r.copy_selected_text()                                     # Ctrl+C：認出來的字
    assert QApplication.clipboard().text() == "Step response\n\nTime t (seconds)"
    r.translator.btn_source.click()                            # 複製原文：整理過的
    assert QApplication.clipboard().text() == "Step response\nTime t (seconds)"
    r.go_to(0)
    assert r.textsel.area is None and not r.translator.isVisible()


def test_box_from_blank_area_or_box_option(reader, fake_ocr):
    r = reader
    r.pencil.set_tool("select")
    assert wait_until(lambda: r.textsel.words())
    # 游標：字上 I 形、空白處十字
    w0 = r.textsel.words()[0]
    QTest.mouseMove(r.canvas, point(r, (w0[0] + w0[2]) / 2, (w0[1] + w0[3]) / 2))
    assert r.canvas.cursor().shape() == Qt.CursorShape.IBeamCursor
    QTest.mouseMove(r.canvas, point(r, 300, 400))
    assert r.canvas.cursor().shape() == Qt.CursorShape.CrossCursor
    # 從空白處開始拖：拉框
    drag(r, point(r, 300, 400), point(r, 500, 500))
    assert r.textsel.area is not None
    assert wait_until(lambda: r.translator.result is not None)
    n = len(fake_ocr)
    # 從字上開始拖：選字，不辨識
    w = r.textsel.words()
    drag(r, point(r, w[0][0] + 1, (w[0][1] + w[0][3]) / 2), point(r, w[2][2] - 1, (w[2][1] + w[2][3]) / 2))
    assert r.textsel.area is None and r.textsel.text() == "The Laplace transform"
    assert wait_until(lambda: r.translator.result is not None)
    assert len(fake_ocr) == n
    # 鉛筆盒選「框選」：從字上開始拖也是拉框
    r.pencil.options["select"] = "area"
    try:
        drag(r, point(r, w[0][0] + 1, (w[0][1] + w[0][3]) / 2), point(r, w[2][2] - 1, w[2][3] + 20))
        assert r.textsel.area is not None
        assert wait_until(lambda: len(fake_ocr) == n + 1 and r.translator.result is not None)
    finally:
        r.pencil.options["select"] = "auto"


def test_box_recognition_failure_and_retry(reader, fake_ocr):
    r = reader
    r.go_to(1)
    r.pencil.set_tool("select")
    assert wait_until(lambda: r.textsel.words() == [])
    fake_ocr.fail = True
    drag(r, point(r, 100, 200), point(r, 300, 300))
    assert wait_until(lambda: r.translator.err.isVisible())
    assert "沒有認出" in r.translator.err.text() and r.translator.btn_retry.isVisible()
    assert not r.translator.btn_copy.isVisible() and not r.translator.btn_source.isVisible()
    fake_ocr.fail = False
    r.translator.btn_retry.click()
    assert wait_until(lambda: r.translator.result is not None)
    assert len(fake_ocr) == 2 and not r.translator.err.isVisible()


def test_ctrl_c_in_text_fields_is_not_stolen(reader):
    """閱讀器的 Ctrl+C（複製選到的 PDF 文字）不能搶走搜尋框、計算紙這些輸入框自己的複製。"""
    r = reader
    r.pencil.set_tool("select")
    assert wait_until(lambda: r.textsel.words())
    w = r.textsel.words()[1]
    QTest.mouseDClick(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      point(r, (w[0] + w[2]) / 2, (w[1] + w[3]) / 2))
    assert r.textsel.text() == "Laplace"
    r.open_search()
    box = QApplication.focusWidget()
    box.setText("abc def")
    box.selectAll()
    QTest.keyClick(box, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text() == "abc def"


def test_vertical_box_asks_to_rotate(reader, fake_ocr):
    r = reader
    r.go_to(1)
    r.pencil.set_tool("select")
    assert wait_until(lambda: r.textsel.words() == [])
    drag(r, point(r, 100, 200), point(r, 400, 260))             # 橫的框
    assert wait_until(lambda: r.translator.result is not None)
    assert fake_ocr.kw["rotate"] is False and fake_ocr.kw["codes"] == ["en", "zh-TW"]
    drag(r, point(r, 100, 200), point(r, 130, 400))             # 直的框（y 軸標題）
    assert wait_until(lambda: len(fake_ocr) == 2 and r.translator.result is not None)
    assert fake_ocr.kw["rotate"] is True


# ---- 語言組合 -------------------------------------------------------------------------
def test_pairs_and_pick_pair():
    from notex import prefs

    assert translate.pairs() == [("en", "zh-TW"), ("zh-TW", "en")]
    items = [("ja", "zh-TW"), ("en", "zh-TW"), ("zh-TW", "ja"), ("auto", "en")]
    assert translate.pick_pair("ラプラス変換", items) == 0          # 假名＝日文
    assert translate.pick_pair("Laplace transform", items) == 1
    assert translate.pick_pair("拉普拉斯轉換", items) == 2
    assert translate.pick_pair("Преобразование", items) == 3       # 俄文：沒有俄文來源，用自動偵測的
    assert translate.pick_pair("123", items) == 0
    assert translate.pair_languages(items) == ["ja", "zh-TW", "en"]
    translate.set_pairs(items + [("en", "en"), ("xx", "en"), ["ja", "zh-TW"]])   # 壞掉、重複的丟掉
    try:
        assert translate.pairs() == items
        assert translate.default_target("拉普拉斯") == "ja"
    finally:
        prefs.set("translate_pairs", None)
    assert translate.pair_label(("auto", "ja")) == "自動偵測 → 日文"


def test_popup_lists_pairs_and_opens_settings(reader):
    from notex import prefs

    r = reader
    translate.set_pairs([("en", "zh-TW"), ("ja", "zh-TW"), ("zh-TW", "ja")])
    try:
        r.translator.run("拉普拉斯")
        assert wait_until(lambda: r.translator.result is not None)
        box = r.translator.pair_box
        labels = [box.itemText(i) for i in range(box.count())]
        assert labels[:3] == ["英文 → 繁體中文", "日文 → 繁體中文", "繁體中文 → 日文"] and labels[-1] == "編輯語言組合…"
        assert box.currentText() == "繁體中文 → 日文" and r.calls[-1][1:] == ("ja", "auto")
        opened = []
        r.translator.editPairsRequested.disconnect()
        r.translator.editPairsRequested.connect(lambda: opened.append(True))
        box.setCurrentIndex(box.count() - 1)
        box.activated.emit(box.count() - 1)
        assert opened and box.currentText() == "繁體中文 → 日文"      # 選單回到原本的組合
    finally:
        prefs.set("translate_pairs", None)


def test_drag_selects_chinese_character_by_character(env, tmp_path, monkeypatch):
    """中文句子中間沒有空白：拖過去要能只選其中幾個字，不是整句。"""
    from notex.ui.reader import ReaderWindow

    monkeypatch.setattr(translate, "translate", lambda text, target=None, timeout=0, source="auto":
                        translate.Result(text, "zh-TW", target or "en"))
    _, client, _ = env
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "拉普拉斯轉換將微分方程式變成代數方程式", fontsize=16, fontname="china-t")
    pdf = tmp_path / "中文.pdf"
    doc.save(pdf)
    doc.close()
    lib = Library(tmp_path / "lib")
    book = lib.add_file(pdf)
    lib.finish_import(book.id, 1)
    r = ReaderWindow(lib, client)
    r.resize(1100, 820)
    r.show()
    try:
        assert r.open_book(lib.get(book.id))
        assert wait_until(lambda: r.page in r.fit_images)
        r.pencil.set_tool("select")
        assert wait_until(lambda: r.textsel.words())
        w = r.textsel.words()
        assert len(w) == 19 and w[2][4] == "拉"
        drag(r, point(r, (w[2][0] + w[2][2]) / 2, (w[2][1] + w[2][3]) / 2),
             point(r, (w[5][0] + w[5][2]) / 2, (w[5][1] + w[5][3]) / 2))
        assert r.textsel.text() == "拉斯轉換"
        QTest.mouseDClick(r.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                          point(r, (w[8][0] + w[8][2]) / 2, (w[8][1] + w[8][3]) / 2))
        assert wait_until(lambda: r.textsel.text() == "拉普拉斯轉換將微分方程式變成代數方程式")  # 雙擊：整串
    finally:
        r.pencil.set_tool("hand")
        r.close_book()
        r.close()
        r.deleteLater()
        lib.close()

