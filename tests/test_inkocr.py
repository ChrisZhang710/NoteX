"""手寫轉文字（notex/inkocr.py）：解析、搜尋、排成文字；有 Windows 手寫辨識時實際認一次。"""

import json
import sys

import pytest

from notex import inkocr
from notex.core.annotations import Stroke


def W(text, box, line=0):
    return {"t": text if isinstance(text, list) else [text], "b": box, "l": line}


def test_script_is_utf8_with_bom():
    """PowerShell 5.1 讀沒有 BOM 的 UTF-8 會把中文註解讀壞、連帶弄壞程式碼。"""
    assert inkocr.script_path().read_bytes()[:3] == b"\xef\xbb\xbf"


def test_find_checks_every_candidate_and_ignores_case_and_spaces():
    words = [W(["Laplsce", "Laplace"], [10, 10, 60, 30]), W(["transfom", "trans form"], [70, 10, 140, 30])]
    assert inkocr.find(words, "laplace") == [([10, 10, 60, 30], "Laplace")]
    assert inkocr.find(words, "TRANSFORM") == [([70, 10, 140, 30], "trans form")]
    assert inkocr.find(words, "  ") == []


def test_find_joins_words_on_the_same_line_only():
    words = [W("拉", [10, 10, 30, 30]), W("氏", [32, 10, 52, 30]), W("轉", [54, 10, 74, 30]),
             W("換", [10, 50, 30, 70], 1)]
    assert inkocr.find(words, "拉氏") == [([10, 10, 52, 30], "拉氏")]
    assert inkocr.find(words, "轉換") == []  # 不同行不接起來


def test_as_text_orders_lines_and_spaces_latin_words():
    words = [W("world", [80, 10, 130, 30]), W("hello", [10, 10, 60, 30]),
             W("s", [60, 50, 70, 70], 1), W("氏", [32, 50, 52, 70], 1), W("拉", [10, 50, 30, 70], 1),
             W("1", [75, 50, 80, 70], 1)]
    assert inkocr.as_text(words) == "hello world\n拉氏s 1"
    assert inkocr.as_text([]) == ""


def test_signature_follows_pen_strokes_only():
    pen = Stroke("a", "p0", "pen", "#000", 1, [(0, 0), (5, 5)])
    marker = Stroke("h", "p0", "highlighter", "#ff0", 8, [(0, 0), (9, 9)])
    base = inkocr.signature([pen])
    assert inkocr.signature([marker, pen]) == base
    assert inkocr.signature([]) != base
    assert inkocr.signature([Stroke("a", "p0", "pen", "#000", 1, [(1, 0), (5, 5)])]) != base  # 搬動過
    assert inkocr.pen_points([marker, pen]) == [[(0, 0), (5, 5)]]


def test_recognize_converts_points_and_reads_powershell_json(monkeypatch):
    sent = {}

    def fake_run(args, timeout):
        assert args[0] == "-Json"
        with open(args[1], encoding="utf-8") as f:
            sent["jobs"] = json.load(f)
        s = inkocr.SCALE  # PowerShell 把只有一個元素的陣列寫成元素本身
        return {"pages": {"key": "p0", "words": {"t": "拉", "b": [10 * s, 20 * s, 30 * s, 40 * s], "l": 0}}}

    monkeypatch.setattr(inkocr, "_run", fake_run)
    out = inkocr.recognize({"p0": [[(3, 6), (9, 12)]], "p1": []})
    assert sent["jobs"][0] == {"key": "p0", "strokes": [[[4.0, 8.0], [12.0, 16.0]]]}  # point → DIP
    assert out == {"p0": [{"t": ["拉"], "b": [10, 20, 30, 40], "l": 0}], "p1": []}
    assert inkocr.recognize({}) == {}


def _line(a, b, step=2.0):
    (x0, y0), (x1, y1) = a, b
    n = max(2, int(max(abs(x1 - x0), abs(y1 - y0)) / step))
    return [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n + 1)]


def _kou(x, y, w, h):
    """「口」：左直、橫折、底橫（照筆順）。"""
    return [_line((x, y), (x, y + h)), _line((x, y), (x + w, y)) + _line((x + w, y), (x + w, y + h))[1:],
            _line((x, y + h), (x + w, y + h))]


def _zhong(x, y):
    """「中」：扁的口加中間一直。"""
    return _kou(x, y + 8, 28, 16) + [_line((x + 14, y), (x + 14, y + 34))]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 的手寫辨識")
def test_real_windows_handwriting():
    if not inkocr.recognizers():
        pytest.skip("這台電腦沒有裝手寫辨識")
    words = inkocr.recognize({"p": _zhong(20, 20) + _kou(70, 26, 22, 22)})["p"]
    candidates = "".join(t for w in words for t in w["t"])
    assert "中" in candidates or "口" in candidates, words
    for w in words:  # 外框換回頁面 point，在寫的範圍附近
        x0, y0, x1, y1 = w["b"]
        assert 10 <= x0 < x1 <= 110 and 10 <= y0 < y1 <= 70, w
