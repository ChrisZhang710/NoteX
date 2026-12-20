"""選取文字的翻譯：Google 翻譯（免金鑰的公開端點）。

用的是瀏覽器外掛常用的 translate.googleapis.com/translate_a/single?client=gtx：
- 不用金鑰、不用錢、支援上百種語言；單一個字還會回傳詞性、其他譯法、音標（dt=bd、rm）。
- 不是 Google 正式公開的 API：格式可能改、可能被擋，大量呼叫會被限流。所以 parse 要容錯，
  失敗時給看得懂的訊息，介面另外提供「劍橋字典」按鈕用瀏覽器查。
- 選取的文字會送到 Google。只在使用者按下翻譯（用選字工具放開滑鼠）時才送。

只用標準函式庫（urllib），不加相依套件。在背景執行緒呼叫（translate 會等網路）。

語言組合（D41）：使用者在設定 → 翻譯 排好「來源 → 目標」的組合（存在 prefs 的 translate_pairs），
翻譯小窗的選單列出這些組合；放開滑鼠時看選到的字是哪種文字（假名＝日文、諺文＝韓文、漢字＝中文、
西里爾字母＝俄文、其他字母＝拉丁語系），挑第一個來源相符、目標不同的組合（pick_pair）。
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from . import prefs
from .i18n import is_english, tr

ENDPOINT = "https://translate.googleapis.com/translate_a/single"
MAX_CHARS = 4500        # 端點一次大約收 5000 字
TIMEOUT = 12.0

# 可以選的語言（Google 的語言代碼）；要加語言：加在這裡和 language_name，ocr.CAPABILITY 也補上
LANGUAGES = ["zh-TW", "zh-CN", "en", "ja", "ko", "fr", "de", "es", "ru", "it", "pt"]
DEFAULT_PAIRS = [("en", "zh-TW"), ("zh-TW", "en")]

_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_KANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_LETTER = re.compile(r"[A-Za-z\u00c0-\u024f]")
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


def language_name(code: str) -> str:
    names = {"auto": tr("自動偵測"), "zh-TW": tr("繁體中文"), "zh-CN": tr("簡體中文"), "en": tr("英文"),
             "ja": tr("日文"), "ko": tr("韓文"), "fr": tr("法文"), "de": tr("德文"), "es": tr("西班牙文"),
             "ru": tr("俄文"), "it": tr("義大利文"), "pt": tr("葡萄牙文")}
    return names.get(code, code)


def names(codes: list[str]) -> str:
    """好幾個語言的名字接起來（中文用頓號、英文用逗號）。"""
    return (", " if is_english() else "、").join(language_name(c) for c in codes)


def pair_label(pair: tuple[str, str]) -> str:
    return f"{language_name(pair[0])} → {language_name(pair[1])}"


def pairs() -> list[tuple[str, str]]:
    """使用者排好的語言組合（設定 → 翻譯）；沒設過或格式壞了就用預設（英→繁中、繁中→英）。"""
    out = []
    for item in prefs.get("translate_pairs", None) or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            src, tgt = str(item[0]), str(item[1])
            if (src == "auto" or src in LANGUAGES) and tgt in LANGUAGES and src != tgt \
                    and (src, tgt) not in out:
                out.append((src, tgt))
    return out or list(DEFAULT_PAIRS)


def set_pairs(items: list[tuple[str, str]]) -> None:
    prefs.set("translate_pairs", [list(p) for p in items])


def pair_languages(items: list[tuple[str, str]] | None = None) -> list[str]:
    """組合裡用到的語言（不含自動偵測），照出現順序。"""
    out: list[str] = []
    for src, tgt in items if items is not None else pairs():
        for code in (src, tgt):
            if code != "auto" and code not in out:
                out.append(code)
    return out


def script_family(text: str) -> str | None:
    """文字是哪一類：ja、ko、zh、ru、latin；認不出（只有數字、符號）是 None。"""
    if _KANA.search(text):
        return "ja"
    if _HANGUL.search(text):
        return "ko"
    if _CJK.search(text):
        return "zh"
    if _CYRILLIC.search(text):
        return "ru"
    return "latin" if _LETTER.search(text) else None


def code_family(code: str) -> str:
    if code.startswith("zh"):
        return "zh"
    return code if code in ("ja", "ko", "ru") else "latin"


def pick_pair(text: str, items: list[tuple[str, str]] | None = None) -> int:
    """這段文字要用哪個組合（索引）：來源文字系統相符、目標不同的第一個；
    沒有就用「自動偵測」來源的；再沒有就目標跟原文不同的第一個。"""
    items = items if items is not None else pairs()
    fam = script_family(text)
    if fam is None:
        return 0
    for i, (src, tgt) in enumerate(items):
        if src != "auto" and code_family(src) == fam and code_family(tgt) != fam:
            return i
    for i, (src, tgt) in enumerate(items):
        if src == "auto" and code_family(tgt) != fam:
            return i
    for i, (_src, tgt) in enumerate(items):
        if code_family(tgt) != fam:
            return i
    return 0


def default_target(text: str) -> str:
    """依語言組合挑的目標語言（預設：有中文就翻成英文，否則翻成繁體中文）。"""
    items = pairs()
    return items[pick_pair(text, items)][1]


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


def translate(text: str, target: str | None = None, timeout: float = TIMEOUT, source: str = "auto") -> Result:
    """翻譯 text 成 target（沒給就照語言組合挑）。source 是 "auto" 讓 Google 自己偵測；
    使用者在小窗明確選了組合時傳那個組合的來源語言（漢字為主的日文才不會被當成中文）。"""
    text = clean(text)
    if not text:
        raise TranslateError(tr("沒有選到文字"))
    if len(text) > MAX_CHARS:
        raise TranslateError(tr("選取的文字太長（{n} 字），一次最多 {max} 字", n=len(text), max=MAX_CHARS))
    target = target or default_target(text)
    params = [("client", "gtx"), ("sl", source or "auto"), ("tl", target), ("dt", "t"), ("q", text)]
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
    if source and source != "auto":
        result.source = source
    elif script_family(text) == "zh":  # 端點對中文原文有時回報 en，自己判斷
        result.source = "zh"
    return result
