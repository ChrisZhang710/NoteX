"""印刷頁碼換算。"""

import pytest

from notex.core.pagenum import PageNumbers, from_roman, has_real_labels, to_roman


@pytest.mark.parametrize("n,text", [(1, "i"), (4, "iv"), (9, "ix"), (12, "xii"), (40, "xl"), (1999, "mcmxcix")])
def test_roman_roundtrip(n, text):
    assert to_roman(n) == text
    assert from_roman(text.upper()) == n


def test_roman_rejects_junk():
    assert from_roman("iiii") is None
    assert from_roman("abc") is None
    assert from_roman("") is None


def test_pdf_labels():
    labels = ["i", "ii", "iii", "iv", "1", "2", "3", "A-1"]
    assert has_real_labels(labels)
    pn = PageNumbers(labels, page_offset=7)  # 有內建標籤時忽略 offset
    assert pn.label(4) == "1" and pn.label(0) == "i"
    assert pn.resolve("1") == 4
    assert pn.resolve("III") == 2
    assert pn.resolve("a-1") == 7
    assert pn.resolve("99") is None
    assert pn.resolve("#2") == 1


def test_offset_without_labels():
    labels = [str(i + 1) for i in range(20)]
    assert not has_real_labels(labels)
    pn = PageNumbers(labels, page_offset=4)  # 檔案第 5 頁（頁序 4）是課本第 1 頁
    assert pn.label(4) == "1"
    assert pn.label(3) == "iv"
    assert pn.label(19) == "16"
    assert pn.resolve("1") == 4
    assert pn.resolve("16") == 19
    assert pn.resolve("17") is None
    assert pn.resolve("ii") == 1
    assert pn.resolve("#20") == 19
    assert pn.resolve("#21") is None


def test_no_labels_no_offset():
    pn = PageNumbers(["1", "2", "3"])
    assert pn.label(2) == "3"
    assert pn.resolve("3") == 2
    assert pn.resolve("x") is None
    assert pn.label(5) == ""
