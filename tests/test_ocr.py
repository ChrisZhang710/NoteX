"""圖片文字辨識（選字翻譯的框選）：合併中英文辨識器的結果（一個字一個字）、直的框轉 90 度重認、
語言包檢查、呼叫 PowerShell 的錯誤處理，以及這台電腦真的跑 Windows 的文字辨識（沒有辨識語言就略過）。"""

import io
import json
import subprocess
import sys

import pytest

from notex import ocr


@pytest.fixture(autouse=True)
def fresh_cache():
    ocr._available = None
    yield
    ocr._available = None


def W(text, box):
    return {"text": text, "box": list(box)}


def L(text, box, words=None):
    return {"text": text, "box": list(box), "words": words or [W(text, box)]}


def chars(text, x0, y0, step, h=34):
    """中文辨識器的一行：一個字一個「字」，每個字 step 寬。"""
    return [W(ch, (x0 + i * step, y0, x0 + i * step + step - 4, y0 + h)) for i, ch in enumerate(text)]


# ---- 合併 -----------------------------------------------------------------------------
def test_pick_lines_merges_chinese_and_english():
    results = {
        "zh-Hant-TW": [
            L("圖 2 · 3 各 元 件 的 能 量 損 耗 比 較", (50, 10, 600, 40),
              [W("圖", (50, 10, 80, 40)), W("2", (90, 12, 100, 40)), W("·", (101, 20, 104, 24)),
               W("3", (106, 12, 116, 40))] + chars("各元件的能量損耗比較", 130, 10, 40, 30)),
            L("電 感 幾 乎 不 消 耗 功 率", (300, 60, 520, 85), chars("電感幾乎不消耗功率", 300, 60, 24, 25)),
            L("冖 一 呱 …", (5, 100, 30, 300)),               # 轉了 90 度的 y 軸標題：又高又窄的亂碼
            L("4", (40, 120, 50, 135)),                        # 座標軸數字
            L("Figure6.4 Response ofa second-ordersystem", (50, 400, 600, 430)),
        ],
        "en-US": [
            L("2.3", (88, 12, 118, 40)),                       # 英文辨識器認中文那行只認出數字
            L("Figure 6.4 Response of a second-order system", (50, 400, 600, 430)),
            L("0.4", (40, 200, 60, 215)),
        ],
    }
    texts = [ln.text for ln in ocr.pick_lines(results)]
    assert texts == ["圖 2.3 各元件的能量損耗比較", "電感幾乎不消耗功率", "Figure 6.4 Response of a second-order system"]


def test_mixed_chinese_english_line_keeps_both():
    """中英混雜的一行：中文用中文辨識器的，英文換成英文辨識器同位置認的字（拼得比較準）。"""
    zh_words = (chars("拉普拉斯轉換", 42, 50, 40) + [W("LapIace", (294, 52, 430, 94)), W("transform", (443, 52, 623, 84))]
                + chars("的定義", 640, 50, 40))
    results = {
        "zh-Hant-TW": [L("拉 普 拉 斯 轉 換 LapIace transform 的 定 義", (42, 50, 760, 94), zh_words),
                       L("這 是 - 個 句 子 。", (42, 150, 330, 184),
                         chars("這是", 42, 150, 40) + [W("-", (122, 165, 158, 170))] + chars("個句子", 162, 150, 40)
                         + [W("。", (290, 150, 300, 184))])],
        "en-US": [L("Laplace transform", (294, 52, 623, 94),
                    [W("Laplace", (294, 52, 430, 94)), W("transform", (443, 52, 623, 84))]),
                  L("0", (288, 150, 302, 184))],                # 英文辨識器把「。」認成 0
    }
    texts = [ln.text for ln in ocr.pick_lines(results)]
    assert texts == ["拉普拉斯轉換 Laplace transform 的定義", "這是一個句子。"]


def test_japanese_and_chinese_engines_pick_by_own_script():
    """中文、日文辨識器都有時：日文那行（有假名）用日文辨識器的，中文那行用中文辨識器的。"""
    results = {
        "zh-Hant-TW": [L("ラ 普 ラ ス 変 換", (0, 0, 300, 30), chars("ラ普ラス変換", 0, 0, 50, 30)),
                       L("傅 立 葉 級 數", (0, 60, 250, 90), chars("傅立葉級數", 0, 60, 50, 30))],
        "ja-JP": [L("ラ プ ラ ス 変 換", (0, 0, 300, 30), chars("ラプラス変換", 0, 0, 50, 30)),
                  L("傅 立 葉 級 数", (0, 60, 250, 90), chars("傅立葉級数", 0, 60, 50, 30))],
        "en-US": [],
    }
    texts = [ln.text for ln in ocr.pick_lines(results)]
    assert texts == ["ラプラス変換", "傅立葉級數"]


def test_pick_lines_with_one_language_and_unwrapped_json():
    # PowerShell 5.1 把只有一個元素的陣列攤平成物件
    only_en = {"en-US": {"text": "Time t (seconds)", "box": [0, 0, 200, 20],
                         "words": {"text": "Time", "box": [0, 0, 40, 20]}}}
    assert [ln.text for ln in ocr.pick_lines(only_en)] == ["Time t (seconds)"]
    only_zh = {"zh-Hant-TW": [L("時 間 （ 秒 ）", (0, 0, 120, 20)), L("Timet(seconds)", (0, 40, 200, 60))]}
    assert [ln.text for ln in ocr.pick_lines(only_zh)] == ["時間（秒）", "Timet(seconds)"]
    assert ocr.pick_lines({}) == []
    # 全部都是數字：還是留著（總比什麼都沒有好）
    assert [ln.text for ln in ocr.pick_lines({"en-US": [L("1.0", (0, 0, 30, 15))]})] == ["1.0"]


def test_reading_order_and_paragraphs():
    lines = [ocr.Line("right", (300, 100, 380, 120)), ocr.Line("left", (10, 102, 80, 122)),
             ocr.Line("top", (10, 10, 90, 30))]
    assert [ln.text for ln in ocr.reading_order(lines)] == ["top", "left", "right"]
    para = [ocr.Line("The Laplace transform converts a linear", (0, 0, 400, 20)),
            ocr.Line("differential equation into an algebraic", (0, 26, 390, 46)),
            ocr.Line("equation.", (0, 52, 80, 72)),
            ocr.Line("Figure 1", (0, 150, 80, 170)),
            ocr.Line("Step response", (0, 176, 120, 196))]
    assert ocr.to_text(para) == ("The Laplace transform converts a linear\ndifferential equation into an algebraic\n"
                                 "equation.\n\nFigure 1\n\nStep response")
    assert ocr.to_text([]) == ""


def test_quality_prefers_real_words():
    assert ocr.quality("Output voltage v(t)") > ocr.quality("e6e110A 冖一 lnchno 一 >") * 1.5 + 3
    assert ocr.quality("輸出電壓（伏特）") == 6
    assert ocr.quality("1.4 0.2 >") == 0


def test_language_tags_and_missing():
    available = ["en-US", "zh-Hant-TW"]
    assert ocr.tag_for("zh-TW", available) == "zh-Hant-TW"
    assert ocr.tag_for("en", available) == "en-US"
    assert ocr.tag_for("ja", available) is None and ocr.tag_for("zh-CN", available) is None
    assert ocr.missing(["auto", "ja", "zh-TW", "ja", "ko"], available) == ["ja", "ko"]
    assert ocr.engines_for(["ja", "zh-TW"], available) == ["zh-Hant-TW", "en-US"]
    assert ocr.engines_for(["ja"], ["ja-JP", "en-US", "zh-Hant-TW"]) == ["ja-JP", "en-US"]


# ---- 呼叫 PowerShell -------------------------------------------------------------------
class _Proc:
    def __init__(self, out=b"", err=b""):
        self.stdout, self.stderr = out, err


def _reply(available, images):
    return _Proc(b"WARNING: something\r\n" + json.dumps({"available": available, "images": images}).encode() + b"\r\n")


def test_recognize_png_calls_script_and_reports_errors(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if "-List" in cmd:
            return _Proc(b'{"available":["en-US","zh-Hant-TW"]}')
        n = len(cmd[cmd.index("-Path") + 1].split("|"))
        return _reply(["en-US", "zh-Hant-TW"], [{"en-US": [L("Hello world", (0, 0, 100, 20))]}] * n)
    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    assert ocr.recognize_png(b"png", codes=["ja", "zh-TW"]) == "Hello world"
    script = calls[-1]
    assert script[script.index("-File") + 1].endswith("winocr.ps1")
    assert script[script.index("-Languages") + 1] == "zh-Hant-TW|en-US"       # 日文沒裝：只用有的
    paths = script[script.index("-Path") + 1].split("|")
    assert len(paths) == 1 and "\\" in paths[0]                              # 完整、反斜線的路徑
    list_calls = sum("-List" in c for c in calls)
    ocr.recognize_png(b"png")
    assert sum("-List" in c for c in calls) == list_calls                    # 能辨識的語言記住了

    monkeypatch.setattr(ocr.subprocess, "run", lambda cmd, **kw: _Proc(b"", "例外：壞掉了\n第二行".encode()))
    with pytest.raises(ocr.OcrError, match="壞掉了"):
        ocr.run_script(["a.png"])

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    monkeypatch.setattr(ocr.subprocess, "run", slow)
    with pytest.raises(ocr.OcrError, match="太久"):
        ocr.run_script(["a.png"])


def test_recognize_png_no_languages_or_no_text(monkeypatch):
    monkeypatch.setattr(ocr.subprocess, "run", lambda cmd, **kw: _Proc(b'{"available":[]}'))
    with pytest.raises(ocr.OcrError, match="語言"):
        ocr.recognize_png(b"png")
    ocr._available = None

    def empty(cmd, **kw):
        if "-List" in cmd:
            return _Proc(b'{"available":["en-US"]}')
        return _reply(["en-US"], [{"en-US": []}])
    monkeypatch.setattr(ocr.subprocess, "run", empty)
    with pytest.raises(ocr.OcrError, match="沒有認出") as err:
        ocr.recognize_png(b"png", codes=["en", "ja"])
    assert "日文" in str(err.value)        # 告訴使用者缺日文的辨識


def test_vertical_box_tries_rotations(monkeypatch):
    """直的框：送三張圖（原圖、轉 90、轉 270），轉過的明顯比較像正常文字才用。"""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage

    img = QImage(40, 200, QImage.Format.Format_RGB32)
    img.fill(0xFFFFFF)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    seen = {}

    def fake_run(cmd, **kw):
        if "-List" in cmd:
            return _Proc(b'{"available":["en-US","zh-Hant-TW"]}')
        paths = cmd[cmd.index("-Path") + 1].split("|")
        seen["sizes"] = [QImage(p).size().toTuple() for p in paths]
        return _reply(["en-US", "zh-Hant-TW"], [
            {"zh-Hant-TW": [L("冖 一 一 > e6e110A lnchno", (5, 10, 35, 190))], "en-US": []},
            {"zh-Hant-TW": [], "en-US": [L("Output voltage v(t)", (10, 5, 190, 35))]},
            {"zh-Hant-TW": [], "en-US": [L("e6e110A Indlno", (10, 5, 190, 35))]},
        ])
    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    assert ocr.recognize_png(bytes(buf.data()), rotate=True) == "Output voltage v(t)"
    assert seen["sizes"] == [(40, 200), (200, 40), (200, 40)]
    assert ocr.recognize_png(bytes(buf.data()), rotate=False) == "冖 一 一 > e6e110A lnchno"


def test_script_is_utf8_with_bom():
    """PowerShell 5.1 讀沒有 BOM 的 UTF-8 會把中文註解讀壞、連帶弄壞程式碼。"""
    assert ocr.script_path().read_bytes()[:3] == b"\xef\xbb\xbf"


# ---- 真的跑 Windows 的文字辨識 ----------------------------------------------------------
def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def real_languages():
    if sys.platform != "win32":
        pytest.skip("Windows 的文字辨識")
    try:
        available = ocr.available_languages()
    except ocr.OcrError as exc:
        pytest.skip(f"這台電腦不能跑 Windows 文字辨識：{exc}")
    if not any(a.lower().startswith("en") for a in available):
        pytest.skip("這台電腦沒有英文的辨識語言")
    return available


def test_real_windows_ocr(real_languages):
    """英文一定要認得；有繁中辨識語言的話：中文、中英混雜的一行、直排的字都要認得。"""
    from PIL import Image, ImageDraw, ImageFont

    arial = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 48)
    jh = ImageFont.truetype("C:/Windows/Fonts/msjh.ttc", 44)
    img = Image.new("RGB", (1400, 340), "white")
    d = ImageDraw.Draw(img)
    d.text((30, 30), "Response of a second-order system", fill="black", font=arial)
    d.text((30, 140), "各元件的能量損耗比較", fill="black", font=jh)
    d.text((30, 240), "拉普拉斯轉換 Laplace transform 的定義", fill="black", font=jh)
    text = ocr.recognize_png(_png(img))
    assert "second-order system" in text
    if any(a.lower().startswith("zh") for a in real_languages):
        assert "能量損耗" in text
        assert "拉普拉斯轉換 Laplace transform" in text        # 中英混雜：中文沒有被丟掉
    # 直排的 y 軸標題（逆時針轉 90 度）
    label = Image.new("RGB", (700, 110), "white")
    ImageDraw.Draw(label).text((30, 25), "Output voltage v(t)", fill="black", font=jh)
    vertical = _png(label.rotate(90, expand=True))
    assert "Output voltage" in ocr.recognize_png(vertical, rotate=True)
