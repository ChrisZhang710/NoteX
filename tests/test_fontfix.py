"""內嵌中文字型的修正（render/fontfix.py）：matplotlib 圖裡的中文以前整個不見。"""

import io

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication

from notex.render.client import RenderClient
from notex.render.fontfix import identity_charset

CHARS = "定義奇偶"


def _cid_font() -> bytes:
    """和 Noto Sans CJK 同一種的小字型（OpenType、CID-keyed CFF），每個字都是實心方塊，字碼從 1000 起跳著編。"""
    from fontTools import cffLib
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen

    names = [".notdef"] + [f"cid{1000 + 7 * i:05d}" for i in range(len(CHARS))]
    pen = T2CharStringPen(1000, None)
    pen.moveTo((100, 0))
    for p in ((900, 0), (900, 800), (100, 800)):
        pen.lineTo(p)
    pen.closePath()
    box = pen.getCharString()
    fb = FontBuilder(1000, isTTF=False)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord(c): n for c, n in zip(CHARS, names[1:], strict=True)})
    fb.setupCFF("NoteXTestCID", {}, dict.fromkeys(names, box), {})
    cff = fb.font["CFF "].cff
    top = cff.topDictIndex[0]
    private = top.Private
    del top.Private
    top.ROS = ("Adobe", "Identity", 0)
    top.CIDCount = 65535
    fd = cffLib.FontDict()
    fd.FontName = "NoteXTestCID-0"
    fd.Private = private
    top.FDArray = cffLib.FDArrayIndex()
    top.FDArray.append(fd)
    top.FDSelect = cffLib.FDSelect(format=3)
    top.FDSelect.gidArray = [0] * len(names)
    top.CharStrings.fdArray, top.CharStrings.fdSelect = top.FDArray, top.FDSelect
    fb.setupHorizontalMetrics(dict.fromkeys(names, (1000, 100)))
    fb.setupHorizontalHeader(ascent=880, descent=-120)
    fb.setupNameTable({"familyName": "NoteXTestCID", "styleName": "Regular", "psName": "NoteXTestCID"})
    fb.setupOS2(sTypoAscender=880, sTypoDescender=-120, usWinAscent=880, usWinDescent=120)
    fb.setupPost()
    out = io.BytesIO()
    fb.save(out)
    return out.getvalue()


@pytest.fixture(scope="module")
def figure_pdf(tmp_path_factory):
    import matplotlib
    from matplotlib.backends.backend_pdf import FigureCanvasPdf
    from matplotlib.figure import Figure
    from matplotlib.font_manager import FontProperties

    folder = tmp_path_factory.mktemp("cid")
    (folder / "cid.otf").write_bytes(_cid_font())
    with matplotlib.rc_context({"pdf.fonttype": 42}):
        fig = Figure(figsize=(4, 2))
        FigureCanvasPdf(fig)
        fig.text(0.1, 0.4, CHARS, fontproperties=FontProperties(fname=str(folder / "cid.otf")), size=40)
        fig.savefig(folder / "figure.pdf")
    return folder / "figure.pdf"


def _embedded(path) -> bytes:
    import pymupdf

    with pymupdf.open(path) as doc:
        return doc.extract_font(doc[0].get_fonts(full=True)[0][0])[3]


def test_charset_becomes_identity_and_glyphs_are_untouched(figure_pdf):
    from fontTools.ttLib import TTFont

    old = _embedded(figure_pdf)
    new = identity_charset(old)
    assert new is not None and len(new) == len(old)
    a, b = (TTFont(io.BytesIO(f))["CFF "].cff.topDictIndex[0] for f in (old, new))
    assert a.charset[1:] != b.charset[1:] == [f"cid{i:05d}" for i in range(1, len(b.charset))]
    for x, y in zip(a.charset, b.charset, strict=True):
        a.CharStrings[x].decompile()
        b.CharStrings[y].decompile()
        assert a.CharStrings[x].program == b.CharStrings[y].program
    assert identity_charset(new) is None                      # 已經一致：不再改


def test_other_fonts_are_left_alone():
    assert identity_charset(b"\0\1\0\0" + bytes(200)) is None  # TrueType


def test_chinese_in_matplotlib_figures_is_drawn(figure_pdf):
    before = figure_pdf.read_bytes()
    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841
    client = RenderClient()
    try:
        info = client.open(figure_pdf).result(timeout=30)
        img = client.render(info["doc"], 0, 2.0).result(timeout=30).image
    finally:
        client.shutdown()
    img = img.convertToFormat(img.Format.Format_Grayscale8)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width()]
    # 四個 40 pt 的實心方塊，放大 2 倍：每個 64×64 像素
    assert (a < 128).sum() == pytest.approx(4 * 64 * 64, rel=0.05)
    assert figure_pdf.read_bytes() == before                  # 使用者的檔案不能動
