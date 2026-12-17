"""印刷頁碼：檔案裡的「第幾頁」（頁序，0 起算）和課本上印的頁碼之間的換算。

兩種來源：
1. PDF 內建頁碼標籤（page labels）：出版社做好的 PDF 常有，例如前言 i–xii、正文 1 起算。
   渲染行程開檔時已經用 page.get_label() 取出（info["labels"]）。
2. 沒有內建標籤時（掃描書常見），使用者在書櫃右鍵「設定印刷頁碼」填「課本第 1 頁是檔案第幾頁」，
   存成 books.page_offset = 那個頁序。之前的頁（封面、目錄）顯示成小寫羅馬數字。

Ctrl+G 跳頁的輸入規則（resolve）：
    "237"   課本第 237 頁
    "xii"   前言的第 xii 頁（羅馬數字，大小寫皆可）
    "#37"   檔案的第 37 頁（不管印刷頁碼）
"""

from __future__ import annotations

_ROMAN = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
          (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]


def to_roman(n: int) -> str:
    out = []
    for value, sym in _ROMAN:
        while n >= value:
            out.append(sym)
            n -= value
    return "".join(out)


def from_roman(text: str) -> int | None:
    t = text.strip().lower()
    if not t or any(ch not in "ivxlcdm" for ch in t):
        return None
    values = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
    total = 0
    for i, ch in enumerate(t):
        v = values[ch]
        total += -v if i + 1 < len(t) and values[t[i + 1]] > v else v
    return total if to_roman(total) == t else None  # 拒絕不合法的寫法（例如 iiii）


def has_real_labels(labels: list[str]) -> bool:
    """PDF 是否真的有頁碼標籤（MuPDF 沒有標籤時回傳空字串，渲染行程補成 1、2、3…）。"""
    return any(label != str(i + 1) for i, label in enumerate(labels))


class PageNumbers:
    def __init__(self, labels: list[str], page_offset: int = 0):
        self.labels = labels
        self.count = len(labels)
        self.real = has_real_labels(labels)
        self.offset = page_offset if not self.real else 0

    def label(self, index: int) -> str:
        """頁序 → 顯示用的印刷頁碼。"""
        if not 0 <= index < self.count:
            return ""
        if self.real:
            return self.labels[index]
        if self.offset:
            n = index + 1 - self.offset
            return str(n) if n >= 1 else to_roman(index + 1)
        return str(index + 1)

    def resolve(self, text: str) -> int | None:
        """使用者輸入的頁碼 → 頁序；找不到回傳 None。"""
        t = text.strip()
        if not t:
            return None
        if t.startswith("#"):
            num = t[1:].strip()
            if num.isdigit() and 1 <= int(num) <= self.count:
                return int(num) - 1
            return None
        if self.real:
            lowered = t.lower()
            for i, label in enumerate(self.labels):
                if label.lower() == lowered:
                    return i
            return None
        if t.isdigit():
            idx = int(t) - 1 + self.offset
            return idx if 0 <= idx < self.count else None
        roman = from_roman(t)
        if roman is not None and self.offset and roman <= self.offset:
            return roman - 1
        return None
