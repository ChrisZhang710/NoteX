"""修正 MuPDF 畫不出來的內嵌中文字型。這個檔案不能 import Qt（渲染行程用）。

症狀：頁面上的中文整個不見，英文、數字都在；MuPDF 記錄「FT_Load_Glyph(…): invalid argument」。
matplotlib 用 Noto Sans CJK 這類 OpenType/CFF 字型畫的圖，存成 PDF 再放進講義，就是這種。

原因：PDF 寫的是 CIDFontType2，編號是「字形順序」（GID）；裡面的字型卻是 CID-keyed CFF，另外有一張 charset 表記著
每個字形原本的字碼（CID，例如 1397、9481）。MuPDF 把 GID 當成 CID 去查 charset，查不到就不畫。

做法：把 charset 改成「第 n 個字形的 CID 就是 n」，兩種查法答案相同。原地覆寫、長度不變，字形完全不動。
只改記憶體裡開著的文件，不寫回使用者的檔案。
"""

from __future__ import annotations

import zlib


def _index(buf: bytes, pos: int) -> tuple[list[tuple[int, int]], int]:
    """CFF INDEX：回傳每一項的（開始, 結束）與 INDEX 之後的位置。"""
    count = int.from_bytes(buf[pos:pos + 2], "big")
    if not count:
        return [], pos + 2
    size = buf[pos + 2]
    base = pos + 3 + (count + 1) * size - 1
    offs = [int.from_bytes(buf[pos + 3 + i * size:pos + 3 + (i + 1) * size], "big") for i in range(count + 1)]
    return [(base + a, base + b) for a, b in zip(offs, offs[1:], strict=False)], base + offs[-1]


def _top_dict(data: bytes) -> dict[int, list[int]]:
    """Top DICT 的整數參數（實數略過）。兩個位元組的運算子記成 1200 + 第二個位元組。"""
    out: dict[int, list[int]] = {}
    args: list[int] = []
    i = 0
    while i < len(data):
        b = data[i]
        i += 1
        if b <= 21:
            if b == 12:
                b = 1200 + data[i]
                i += 1
            out[b] = args
            args = []
        elif b == 28:
            args.append(int.from_bytes(data[i:i + 2], "big", signed=True))
            i += 2
        elif b == 29:
            args.append(int.from_bytes(data[i:i + 4], "big", signed=True))
            i += 4
        elif b == 30:
            while data[i] & 0x0F != 0x0F:
                i += 1
            i += 1
        elif b <= 246:
            args.append(b - 139)
        elif b <= 250:
            args.append((b - 247) * 256 + data[i] + 108)
            i += 1
        else:
            args.append(-(b - 251) * 256 - data[i] - 108)
            i += 1
    return out


def identity_charset(font: bytes) -> bytes | None:
    """OpenType/CFF 字型的 charset 改成 CID＝GID。不是 CID-keyed、本來就一致、看不懂時回傳 None（不用改）。"""
    if font[:4] != b"OTTO":
        return None
    tables = {font[p:p + 4]: int.from_bytes(font[p + 8:p + 12], "big")
              for p in range(12, 12 + 16 * int.from_bytes(font[4:6], "big"), 16)}
    if b"CFF " not in tables:
        return None
    cff = tables[b"CFF "]
    _, pos = _index(font, cff + font[cff + 2])          # Name INDEX
    tops, _ = _index(font, pos)
    top = _top_dict(font[tops[0][0]:tops[0][1]])
    if 1230 not in top or 15 not in top or 17 not in top or top[15][0] <= 2:      # 1230：ROS（CID-keyed）
        return None
    glyphs = int.from_bytes(font[cff + top[17][0]:cff + top[17][0] + 2], "big")
    start = cff + top[15][0]
    kind, pos, cids = font[start], start + 1, []
    if kind == 0:
        cids = [int.from_bytes(font[pos + 2 * i:pos + 2 * i + 2], "big") for i in range(glyphs - 1)]
        pos += 2 * (glyphs - 1)
    elif kind in (1, 2):
        while len(cids) < glyphs - 1:
            first, left = int.from_bytes(font[pos:pos + 2], "big"), int.from_bytes(font[pos + 2:pos + 2 + kind], "big")
            cids.extend(range(first, first + left + 1))
            pos += 2 + kind
    else:
        return None
    if glyphs < 2 or cids == list(range(1, glyphs)) or pos > len(font):
        return None
    left = glyphs - 2
    if kind == 0:
        new = b"\0" + b"".join(i.to_bytes(2, "big") for i in range(1, glyphs))
    elif left < 256:
        new = b"\1\0\1" + bytes([left])
    else:
        new = b"\2\0\1" + left.to_bytes(2, "big")
    if len(new) > pos - start:
        return None
    return font[:start] + new + font[start + len(new):]


def _ref(doc, xref: int, key: str) -> int:
    """物件 xref 的 key 指到哪個物件（[12 0 R] 這種一項的陣列也算）；沒有就是 0。"""
    kind, value = doc.xref_get_key(xref, key)
    parts = value.strip("[] ").split()
    return int(parts[0]) if kind in ("xref", "array") and len(parts) == 3 and parts[2] == "R" else 0


def _is_opentype_cff(doc, stream: int) -> bool:
    """只解開頭幾個位元組：完整的中文 TrueType 有好幾 MB，全部解壓縮要 20 ms，會拖慢翻頁。"""
    if doc.xref_get_key(stream, "Filter")[1].strip("[] ") != "/FlateDecode":
        return True                                             # 其他壓縮法很少見：交給後面完整檢查
    return zlib.decompressobj().decompress(doc.xref_stream_raw(stream), 4) == b"OTTO"


def fix_page_fonts(doc, page, seen: set[int]) -> int:
    """這一頁用到的字型有問題就修（同一個字型只看一次，記在 seen）。回傳修了幾個。

    要在這一頁第一次渲染、搜尋、取字之前叫：MuPDF 載入字型後會留在快取，之後再改就沒用了。
    """
    fixed = 0
    if not doc.is_pdf:
        return 0
    for font in page.get_fonts(full=True):
        xref, kind = font[0], font[2]
        if xref in seen:
            continue
        seen.add(xref)
        if kind != "Type0":
            continue
        try:
            child = _ref(doc, xref, "DescendantFonts")
            if not child or doc.xref_get_key(child, "Subtype")[1] != "/CIDFontType2":
                continue
            desc = _ref(doc, child, "FontDescriptor")
            stream = desc and (_ref(doc, desc, "FontFile2") or _ref(doc, desc, "FontFile3"))
            if not stream or stream in seen:
                continue
            seen.add(stream)
            if not _is_opentype_cff(doc, stream):
                continue
            new = identity_charset(doc.xref_stream(stream))
            if new is not None:
                doc.update_stream(stream, new)
                fixed += 1
        except Exception:      # 壞掉的字型：照原樣交給 MuPDF，不能因為這個整頁打不開
            continue
    return fixed
