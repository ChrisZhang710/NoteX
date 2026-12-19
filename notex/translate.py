"""選取文字的翻譯：Google 翻譯（免金鑰的公開端點）。

用的是瀏覽器外掛常用的 translate.googleapis.com/translate_a/single?client=gtx：
- 不用金鑰、不用錢、支援上百種語言；單一個字還會回傳詞性、其他譯法、音標（dt=bd、rm）。
- 不是 Google 正式公開的 API：格式可能改、可能被擋，大量呼叫會被限流。所以 parse 要容錯，
  失敗時給看得懂的訊息，介面另外提供「劍橋字典」按鈕用瀏覽器查。
- 選取的文字會送到 Google。只在使用者按下翻譯（用選字工具放開滑鼠）時才送。

只用標準函式庫（urllib），不加相依套件。在背景執行緒呼叫（translate 會等網路）。
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .i18n import tr

ENDPOINT = "https://translate.googleapis.com/translate_a/single"
MAX_CHARS = 4500        # 端點一次大約收 5000 字
TIMEOUT = 12.0

# 目標語言：先做繁中與英文；之後要加語言只要加在這裡（Google 的語言代碼 → 顯示名稱）
TARGETS = {"zh-TW": "繁體中文", "en": "English"}

_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]{0,39}")


class TranslateError(Exception):
    pass


@dataclass
class Result:
    text: str                               # 譯文
    source: str = ""                        # 偵測到的原文語言（Google 代碼）
    target: str = ""
    phonetic: str = ""                      # 單字的音標
    senses: list[tuple[str, list[str]]] = field(default_factory=list)  # 單字：（詞性, 譯法）


def default_target(text: str) -> str:
    """有中文就翻成英文，否則翻成繁體中文。"""
    return "en" if _CJK.search(text) else "zh-TW"


def is_single_word(text: str) -> bool:
    return bool(_WORD.fullmatch(text.strip()))


def cambridge_url(word: str) -> str:
    """劍橋英漢（繁體）字典的網址。"""
    slug = urllib.parse.quote(word.strip().lower().replace(" ", "-"))
    return f"https://dictionary.cambridge.org/dictionary/english-chinese-traditional/{slug}"


def parse(data, target: str) -> Result:
    """解析端點回傳的 JSON（陣列套陣列）。格式不對時丟 TranslateError。"""
    try:
        segments = data[0] or []
        text = "".join(s[0] for s in segments if isinstance(s, list) and s and isinstance(s[0], str))
        phonetic = ""
        for s in segments:  # 最後一段是 [None, None, 譯文拼音, 原文音標]
            if isinstance(s, list) and len(s) > 3 and s[0] is None and isinstance(s[3], str):
                phonetic = s[3]
        senses = []
        if len(data) > 1 and isinstance(data[1], list):
            for entry in data[1]:
                if isinstance(entry, list) and len(entry) > 1 and isinstance(entry[1], list):
                    senses.append((str(entry[0] or ""), [str(t) for t in entry[1][:6]]))
        source = data[2] if len(data) > 2 and isinstance(data[2], str) else ""
    except (TypeError, IndexError, KeyError) as exc:
        raise TranslateError(tr("Google 翻譯回傳的格式看不懂（可能改版了）")) from exc
    if not text.strip():
        raise TranslateError(tr("Google 翻譯沒有回傳譯文"))
    return Result(text, source, target, phonetic, senses)


def clean(text: str) -> str:
    """PDF 選出來的字：合併斷行、接回行尾連字號（trans-\\nform → transform）。
    空一行的地方是分開的段落或標籤（圖片辨識出來的圖表文字），保留成換行，Google 會一段一段翻。"""
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"(?<=[\u3400-\u9fff])\n(?=[\u3400-\u9fff])", "", text)
    paras = re.split(r"\n[ \t]*\n\s*", text)
    return "\n".join(re.sub(r"\s*\n\s*", " ", p).strip() for p in paras if p.strip())


def translate(text: str, target: str | None = None, timeout: float = TIMEOUT) -> Result:
    text = clean(text)
    if not text:
        raise TranslateError(tr("沒有選到文字"))
    if len(text) > MAX_CHARS:
        raise TranslateError(tr("選取的文字太長（{n} 字），一次最多 {max} 字", n=len(text), max=MAX_CHARS))
    target = target or default_target(text)
    params = [("client", "gtx"), ("sl", "auto"), ("tl", target), ("dt", "t"), ("q", text)]
    if is_single_word(text):
        params += [("dt", "bd"), ("dt", "rm")]
    req = urllib.request.Request(
        ENDPOINT, data=urllib.parse.urlencode(params).encode("utf-8"),
        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise TranslateError(tr("Google 翻譯暫時限制了次數，請等一下再試")) from exc
        raise TranslateError(tr("Google 翻譯回應錯誤（{code}）", code=exc.code)) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TranslateError(tr("連不上 Google 翻譯，請檢查網路")) from exc
    except ValueError as exc:
        raise TranslateError(tr("Google 翻譯回傳的格式看不懂（可能改版了）")) from exc
    result = parse(data, target)
    if _CJK.search(text):  # 端點對中文原文有時回報 en，自己判斷
        result.source = "zh"
    return result
