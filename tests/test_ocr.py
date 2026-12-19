"""圖片文字辨識（選字翻譯的框選）：合併中英文辨識器的結果、接成要翻譯的文字、呼叫 PowerShell 的錯誤處理，
以及這台電腦真的跑一次 Windows 的文字辨識（沒有辨識語言就略過）。"""

import io
import subprocess
import sys

import pytest

from notex import ocr


def L(text, box):
    return {"text": text, "box": list(box)}


def test_pick_lines_merges_chinese_and_english():
    results = {
        "zh-Hant-TW": [
            L("圖 2 · 3 各 元 件 的 能 量 損 耗 比 較", (50, 10, 600, 40)),
            L("電 感 幾 乎 不 消 耗 功 率", (300, 60, 520, 85)),
            L("冖 一 呱 …", (5, 100, 30, 300)),               # 轉了 90 度的 y 軸標題：又高又窄的亂碼
            L("4", (40, 120, 50, 135)),                        # 座標軸數字
            L("Figure6.4 Response ofa second-ordersystem", (50, 400, 600, 430)),
        ],
        "en-US": [
            L("Ki 2.3 BQ#%", (50, 10, 600, 40)),               # 英文辨識器認中文：亂碼，跟中文那行重疊
            L("Figure 6.4 Response of a second-order system", (50, 400, 600, 430)),
            L("0.4", (40, 200, 60, 215)),
        ],
    }
    texts = [ln.text for ln in ocr.pick_lines(results)]
    assert texts == ["圖 2 · 3 各元件的能量損耗比較", "電感幾乎不消耗功率", "Figure 6.4 Response of a second-order system"]


def test_pick_lines_with_one_language_and_unwrapped_json():
    # PowerShell 5.1 把只有一個元素的陣列攤平成物件
    only_en = {"en-US": L("Time t (seconds)", (0, 0, 200, 20))}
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


class _Proc:
    def __init__(self, out=b"", err=b""):
        self.stdout, self.stderr = out, err


def test_run_script_parses_last_line_and_reports_errors(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return _Proc(b'WARNING: something\r\n{"available":["en-US"],"results":{"en-US":[{"text":"Hello world",'
                     b'"box":[0,0,100,20]}]}}\r\n')
    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    assert ocr.recognize_png(b"png") == "Hello world"
    assert calls[0][-2] == "-Path" and calls[0][calls[0].index("-File") + 1].endswith("winocr.ps1")

    monkeypatch.setattr(ocr.subprocess, "run", lambda cmd, **kw: _Proc(b"", "例外：壞掉了\n第二行".encode()))
    with pytest.raises(ocr.OcrError, match="壞掉了"):
        ocr.recognize_png(b"png")

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    monkeypatch.setattr(ocr.subprocess, "run", slow)
    with pytest.raises(ocr.OcrError, match="太久"):
        ocr.recognize_png(b"png")

    monkeypatch.setattr(ocr.subprocess, "run", lambda cmd, **kw: _Proc(b'{"available":[],"results":{}}'))
    with pytest.raises(ocr.OcrError, match="語言"):
        ocr.recognize_png(b"png")

    monkeypatch.setattr(ocr.subprocess, "run",
                        lambda cmd, **kw: _Proc(b'{"available":["en-US"],"results":{"en-US":[]}}'))
    with pytest.raises(ocr.OcrError, match="沒有認出"):
        ocr.recognize_png(b"png")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 的文字辨識")
def test_real_windows_ocr():
    """真的跑一次：英文一定要認得；這台有繁中辨識語言的話，中文也要認得。"""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1400, 260), "white")
    d = ImageDraw.Draw(img)
    d.text((30, 30), "Response of a second-order system", fill="black",
           font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 48))
    d.text((30, 150), "各元件的能量損耗比較", fill="black", font=ImageFont.truetype("C:/Windows/Fonts/msjh.ttc", 52))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    import tempfile
    from pathlib import Path
    tmp = Path(tempfile.mkdtemp()) / "probe.png"
    tmp.write_bytes(buf.getvalue())
    try:
        raw = ocr.run_script(str(tmp))
    except ocr.OcrError as exc:
        pytest.skip(f"這台電腦不能跑 Windows 文字辨識：{exc}")
    available = raw.get("available") or []
    if not any(str(a).lower().startswith("en") for a in available):
        pytest.skip("這台電腦沒有英文的辨識語言")
    text = ocr.recognize_png(buf.getvalue())
    assert "second-order system" in text
    if any(str(a).lower().startswith("zh") for a in available):
        assert "能量損耗" in text


def test_script_is_utf8_with_bom():
    """PowerShell 5.1 讀沒有 BOM 的 UTF-8 會把中文註解讀壞、連帶弄壞程式碼。"""
    assert ocr.script_path().read_bytes()[:3] == b"\xef\xbb\xbf"
