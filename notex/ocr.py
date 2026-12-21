"""圖片裡的文字辨識（選字翻譯的「框選」）：用 Windows 內建的文字辨識 Windows.Media.Ocr。

- 不用網路、不用另外下載：Windows 裝了哪個語言（含「光學字元辨識」）就能認哪個語言。
  缺哪個語言由 missing() 查，設定 → 翻譯 會提示怎麼裝（D40、D41）。
- 從 Python 叫 WinRT 要另外裝套件，所以改由 PowerShell 跑 resources/ocr/winocr.ps1（Windows 一定有 PowerShell 5.1），
  一次約 0.6 秒，大多是 PowerShell 啟動的時間；好幾張圖、好幾個語言一次跑完。
- 中日韓辨識器與英文（拉丁字母）辨識器都跑，一個字一個字合併（pick_lines）：
  - 中文辨識器會認中英混雜的整行，但英文偶爾拼錯（English → EngIish）；英文辨識器認英文準，但整個跳過中文。
  - 所以有中日韓文字的行用中日韓辨識器那份，其中的拉丁字母換成英文辨識器同位置認的字；純英文的行用英文辨識器那份。
  - 中文、日文辨識器都有時：每行看誰認出的「自己的字」多（日文的假名加重），用那一份。
- 直的框（例如 y 軸標題）：另外把圖轉 90 度、270 度再認，轉過的明顯比較像正常文字才用（quality）。
- 手寫辨識模型（formula_ocr）只認數學式：試過認圖表文字，英文會變成一個字母一個字母、中文全錯，所以不用它。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .i18n import tr
from .paths import resource_dir

TIMEOUT = 30

# 字元分類
_HAN = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_KANA = r"\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f"
_HANGUL = r"\uac00-\ud7af\u1100-\u11ff\u3130-\u318f"
_FULL_PUNCT = r"\u3000-\u303f\uff00-\uff65"
_HAN_RE = re.compile(f"[{_HAN}]")
_KANA_RE = re.compile(f"[{_KANA}]")
_HANGUL_RE = re.compile(f"[{_HANGUL}]")
_NATIVE_RE = re.compile(f"[{_HAN}{_KANA}{_HANGUL}]")                 # 中日韓的字
_WIDE_RE = re.compile(f"[{_HAN}{_KANA}{_HANGUL}{_FULL_PUNCT}]")      # 中日韓的字＋全形標點（彼此之間不加空白）
_WORDCHAR = re.compile(f"[A-Za-z\u00c0-\u024f\u0370-\u03ff\u0400-\u04ff{_HAN}{_KANA}{_HANGUL}]")
_LATIN_WORD = re.compile(r"[A-Za-z\u00c0-\u024f\u0400-\u04ff]+")
_VOWEL = re.compile(r"[aeiouyAEIOUYàáâäèéêëìíîïòóôöùúûüаеёиоуыэюяАЕЁИОУЫЭЮЯ]")
# 中文辨識器在中文字之間加空白（各 元 件）：只有在不是逐字合併時（沒有英文辨識器）才用
_WIDE_GAP = re.compile(f"(?<=[{_HAN}{_KANA}{_HANGUL}{_FULL_PUNCT}])\\s+(?=[{_HAN}{_KANA}{_HANGUL}{_FULL_PUNCT}])")

# 翻譯語言代碼（Google）→ Windows 辨識語言的標籤開頭
_TAG_PREFIXES = {"zh-TW": ("zh-Hant", "zh-TW", "zh-HK", "zh-MO"), "zh-CN": ("zh-Hans", "zh-CN", "zh-SG")}
# 翻譯語言代碼 → Windows「光學字元辨識」功能的語言（Add-WindowsCapability 的名字）
CAPABILITY = {"zh-TW": "zh-TW", "zh-CN": "zh-CN", "en": "en-US", "ja": "ja-JP", "ko": "ko-KR", "fr": "fr-FR",
              "de": "de-DE", "es": "es-ES", "ru": "ru-RU", "it": "it-IT", "pt": "pt-PT"}


class OcrError(Exception):
    pass


@dataclass
class Word:
    text: str
    box: tuple[float, float, float, float]   # 像素：x0, y0, x1, y1

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]

    @property
    def width(self) -> float:
        return self.box[2] - self.box[0]


@dataclass
class Line(Word):
    words: list[Word] = field(default_factory=list)


# ---- 跑 PowerShell --------------------------------------------------------------------
def script_path() -> Path:
    return resource_dir() / "ocr" / "winocr.ps1"


SUPPORTED = os.name == "nt"   # Windows.Media.Ocr：Linux 版沒有框選辨識


def unsupported_message() -> str:
    return tr("框選辨識圖片裡的字目前只有 Windows 版支援。")


def _powershell() -> str:
    found = shutil.which("powershell")
    if found:
        return found
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0"
               / "powershell.exe")


def _run(args: list[str], timeout: float) -> dict:
    if not SUPPORTED:
        raise OcrError(unsupported_message())
    cmd = [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script_path()),
           *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise OcrError(tr("文字辨識太久沒有回應")) from exc
    except OSError as exc:
        raise OcrError(tr("沒辦法啟動 Windows 的文字辨識（找不到 PowerShell）")) from exc
    out = proc.stdout.decode("utf-8", "replace").strip()
    last = out.splitlines()[-1] if out else ""
    try:
        data = json.loads(last)
    except ValueError:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise OcrError(tr("Windows 的文字辨識失敗：{reason}",
                          reason=(detail[0] if detail else tr("沒有回應"))[:160])) from None
    return data if isinstance(data, dict) else {}


def run_script(paths: list[str] | str, tags: list[str] | None = None, timeout: float = TIMEOUT) -> dict:
    """認圖：回傳 {"available": [語言], "languages": [用了的語言], "images": [{語言: [行]}]}（每張圖一個）。"""
    if isinstance(paths, str):
        paths = [paths]
    # WinRT 的 GetFileFromPathAsync 只吃完整、用反斜線的路徑
    args = ["-Path", "|".join(os.path.abspath(p) for p in paths)]
    if tags:
        args += ["-Languages", "|".join(tags)]
    data = _run(args, timeout)
    data["images"] = [img if isinstance(img, dict) else {} for img in _as_list(data.get("images"))]
    return data


_available: list[str] | None = None
_available_lock = threading.Lock()


def available_languages(refresh: bool = False, timeout: float = TIMEOUT) -> list[str]:
    """這台電腦能辨識的語言（Windows 的標籤，例如 en-US、zh-Hant-TW）。第一次要跑 PowerShell，之後記住。"""
    global _available
    with _available_lock:
        if _available is None or refresh:
            _available = [str(t) for t in _as_list(_run(["-List"], timeout).get("available"))]
        return list(_available)


def tag_for(code: str, available: list[str]) -> str | None:
    """翻譯語言代碼（zh-TW、ja…）對應的辨識語言標籤；這台沒有就 None。"""
    prefixes = [p.lower() for p in _TAG_PREFIXES.get(code, (code,))]
    for tag in available:
        t = tag.lower()
        if any(t == p or t.startswith(p + "-") for p in prefixes):
            return tag
    return None


def missing(codes: list[str], available: list[str]) -> list[str]:
    """這些翻譯語言裡，Windows 沒有文字辨識的（框選圖片時認不出來）。"""
    return [c for c in dict.fromkeys(codes) if c != "auto" and tag_for(c, available) is None]


def engines_for(codes: list[str], available: list[str]) -> list[str]:
    """要用哪些辨識器：翻譯語言有裝的都用，英文一定加（公式、單位到處都是英文字母）。"""
    tags = [tag_for(c, available) for c in [*codes, "en"] if c != "auto"]
    tags = [t for t in dict.fromkeys(tags) if t]
    return tags or available[:2]


# ---- 合併辨識結果 ---------------------------------------------------------------------
def _as_list(value) -> list:
    """PowerShell 5.1 的 ConvertTo-Json 有時把只有一個元素的陣列攤平：一律變回 list。"""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _box(raw) -> tuple[float, float, float, float] | None:
    box = _as_list(raw)
    return tuple(float(v) for v in box) if len(box) == 4 else None


def _lines(raw) -> list[Line]:
    out = []
    for item in _as_list(raw):
        if not isinstance(item, dict):
            continue
        box = _box(item.get("box"))
        text = str(item.get("text", "")).strip()
        if box is None or not text:
            continue
        words = [Word(str(w.get("text", "")).strip(), b) for w in _as_list(item.get("words"))
                 if isinstance(w, dict) and (b := _box(w.get("box"))) and str(w.get("text", "")).strip()]
        out.append(Line(text, box, words))
    return out


def family(tag: str) -> str:
    """辨識器的文字系統：zh／ja／ko，其他都算拉丁字母（latin）。"""
    t = tag.lower()
    return next((f for f in ("zh", "ja", "ko") if t.startswith(f)), "latin")


def _native_score(fam: str, text: str) -> float:
    """這個辨識器認出了多少「自己的字」：用來決定同一行要用中文還是日文辨識器那份。"""
    han, kana, hangul = len(_HAN_RE.findall(text)), len(_KANA_RE.findall(text)), len(_HANGUL_RE.findall(text))
    if fam == "ja":
        return han * 0.9 + kana * 2
    if fam == "ko":
        return hangul * 2 + han * 0.5
    return float(han)


def squeeze(text: str) -> str:
    return _WIDE_GAP.sub("", text)


def is_chinese(text: str) -> bool:
    s = re.sub(r"\s+", "", text)
    cjk = len(_NATIVE_RE.findall(s))
    return cjk >= 1 and cjk >= 0.5 * len(s)


def _overlap(a: Word, b: Word) -> float:
    """兩個外框重疊面積佔小的那個的比例。"""
    w = min(a.box[2], b.box[2]) - max(a.box[0], b.box[0])
    h = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min(a.width * a.height, b.width * b.height) or 1.0
    return w * h / small


def _same_spot(a: Word, b: Word, need: float = 0.5) -> bool:
    """兩個字在同一個位置：上下有重疊，左右重疊佔窄的那個一半以上。"""
    h = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
    w = min(a.box[2], b.box[2]) - max(a.box[0], b.box[0])
    if h <= 0.3 * min(a.height, b.height) or w <= 0:
        return False
    return w >= need * (min(a.width, b.width) or 1.0)


def _join(words: list[Word]) -> str:
    """接成一行：中日韓的字之間不加空白，其他之間加一個空白（括號裡面、標點前面不加）。"""
    out, prev = [], None
    for w in sorted(words, key=lambda w: w.box[0]):
        if prev is not None and not (_WIDE_RE.search(prev.text[-1]) and _WIDE_RE.search(w.text[0])) \
                and prev.text[-1] not in "([{" and w.text[0] not in ")]},.;:!?%":
            out.append(" ")
        out.append(w.text)
        prev = w
    return "".join(out)


def _merge_latin(line: Line, latin: list[Word], used: set[int]) -> Line:
    """中日韓辨識器認的一行：裡面的拉丁字母換成英文辨識器同位置認的字（拼得比較準）。"""
    if not line.words:
        return Line(squeeze(line.text), line.box, [])
    tokens: list[Word] = []
    for w in line.words:
        if _WIDE_RE.search(w.text):   # 中日韓的字、全形標點：用中日韓辨識器的
            tokens.append(w)
            continue
        same = [i for i, lw in enumerate(latin) if _same_spot(w, lw)]
        if same:   # 換成英文辨識器同位置的字（已經被前一個字換過的就不重複加：2 · 3 → 2.3）
            tokens += [latin[i] for i in same if i not in used]
            used.update(same)
        else:
            tokens.append(w)
    band = Word("", line.box)
    for i, lw in enumerate(latin):   # 中日韓辨識器整個漏掉的英文字
        if i not in used and _same_spot(band, lw, 0.9) and not any(_same_spot(lw, t, 0.3) for t in tokens):
            tokens.append(lw)
            used.add(i)
    tokens.sort(key=lambda w: w.box[0])
    for i in range(1, len(tokens) - 1):   # 中文辨識器把「一」認成減號：兩邊都是漢字時改回來
        if tokens[i].text in ("-", "—", "－", "_") and _HAN_RE.search(tokens[i - 1].text[-1]) \
                and _HAN_RE.search(tokens[i + 1].text[0]):
            tokens[i] = Word("一", tokens[i].box)
    return Line(_join(tokens), line.box, tokens)


def _useful(line: Word) -> bool:
    """丟掉不用翻譯的行：座標軸的數字（字母少於 2 個）、轉了 90 度的字認出來的亂碼（又高又窄）。"""
    letters = len(_WORDCHAR.findall(line.text))
    if letters < 2 and not _NATIVE_RE.search(line.text):
        return False
    if len(re.sub(r"\s+", "", line.text)) >= 2 and line.height > line.width * 1.2:
        return False
    return True


def pick_lines(results: dict) -> list[Line]:
    """合併各辨識器的結果（見檔頭），照閱讀順序排。results：{辨識語言標籤: [行]}。"""
    tags = list(results)
    cjk_tags = [t for t in tags if family(t) != "latin"]
    latin_tag = next((t for t in tags if t.lower().startswith("en")), None) or \
        next((t for t in tags if family(t) == "latin"), None)
    latin_lines = _lines(results.get(latin_tag)) if latin_tag else []
    latin_words = [w for ln in latin_lines for w in ln.words]

    # 1. 有中日韓文字的行：每個位置挑「自己的字」最多的辨識器
    cands = []
    for order, tag in enumerate(cjk_tags):
        for ln in _lines(results.get(tag)):
            score = _native_score(family(tag), ln.text)
            if score > 0:
                cands.append((-score, order, ln))
    chosen_cjk: list[Line] = []
    for _score, _order, ln in sorted(cands, key=lambda c: (c[0], c[1])):
        if not any(_overlap(ln, c) > 0.3 for c in chosen_cjk):
            chosen_cjk.append(ln)
    used: set[int] = set()
    chosen = [_merge_latin(ln, latin_words, used) if latin_tag else Line(squeeze(ln.text), ln.box, ln.words)
              for ln in chosen_cjk]

    # 2. 純拉丁字母的行
    if latin_tag:
        index = {id(w): i for i, w in enumerate(latin_words)}
        for ln in latin_lines:
            rest = [w for w in ln.words if index[id(w)] not in used] if ln.words else [ln]
            if not rest or any(_overlap(ln, c) > 0.3 for c in chosen_cjk):
                continue
            chosen.append(ln if len(rest) == len(ln.words) or not ln.words else Line(_join(rest), ln.box, rest))
    elif cjk_tags:
        for ln in _lines(results.get(cjk_tags[0])):
            if not _NATIVE_RE.search(ln.text) and not any(_overlap(ln, c) > 0.3 for c in chosen_cjk):
                chosen.append(ln)
    kept = [ln for ln in chosen if _useful(ln)] or chosen
    return reading_order(kept)


def reading_order(lines: list[Line]) -> list[Line]:
    """由上而下；中心高度差不到半行的算同一列，同一列由左而右。"""
    rows: list[list[Line]] = []
    for ln in sorted(lines, key=lambda l: (l.box[1] + l.box[3]) / 2):
        cy = (ln.box[1] + ln.box[3]) / 2
        if rows:
            last = rows[-1][-1]
            if abs(cy - (last.box[1] + last.box[3]) / 2) < 0.5 * min(ln.height, last.height):
                rows[-1].append(ln)
                continue
        rows.append([ln])
    return [ln for row in rows for ln in sorted(row, key=lambda l: l.box[0])]


def to_text(lines: list[Line]) -> str:
    """接成要翻譯的文字：一段文字裡的斷行用換行（翻譯時接起來），各自獨立的標籤之間空一行（分開翻）。"""
    if not lines:
        return ""
    widest = max(ln.width for ln in lines)
    out = [lines[0].text]
    for a, b in zip(lines, lines[1:], strict=False):
        gap = b.box[1] - a.box[3]
        same_para = (0 <= gap < 0.9 * a.height and abs(b.box[0] - a.box[0]) < 2 * a.height
                     and a.width >= 0.6 * widest and not re.search(r"[.。:：!?！？]$", a.text))
        out.append("\n" if same_para else "\n\n")
        out.append(b.text)
    return "".join(out)


# 辨識器看到亂線條時常常吐出的部首、筆畫（算分時不算）
_JUNK = set("一丨丶丿乙亅冖冂凵匚匸卜厂勹亠宀廾彡彳弓")


def quality(text: str) -> float:
    """像不像正常文字：像單字的拉丁字母（兩個字母以上、母音夠多、大小寫正常）與中日韓的字各算一分。
    轉了 90 度的字認出來是零碎的符號、部首和怪字串（e6e110A、lnchno），分數很低。"""
    score = 0.0
    for tok in _LATIN_WORD.findall(text):
        vowels = len(_VOWEL.findall(tok))
        if len(tok) >= 2 and vowels and (len(tok) < 5 or vowels / len(tok) >= 0.2) \
                and (tok.islower() or tok.isupper() or tok[1:].islower()):
            score += len(tok)
    return score + sum(1 for ch in _NATIVE_RE.findall(text) if ch not in _JUNK)


# ---- 對外 -----------------------------------------------------------------------------
def _rotated(data: bytes, angle: int) -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage, QTransform

    img = QImage.fromData(data).transformed(QTransform().rotate(angle))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def recognize_png(data: bytes, codes: list[str] | None = None, rotate: bool = False,
                  timeout: float = TIMEOUT) -> str:
    """辨識 PNG 圖片裡的文字。codes：使用者翻譯語言組合裡的語言（決定用哪些辨識器）。
    rotate：框是直的，另外轉 90／270 度認，轉過的明顯比較像正常文字才用。
    認不出字或這台電腦不能辨識時丟 OcrError（訊息給使用者看）。"""
    codes = codes or ["zh-TW", "en"]
    try:
        available = available_languages(timeout=timeout)
    except OcrError:
        available = []
    if not available:
        raise OcrError(tr("這台電腦的 Windows 沒有裝文字辨識的語言：到「設定 → 時間與語言 → 語言」加入英文或中文（繁體）"))
    images = [data] + ([_rotated(data, 90), _rotated(data, 270)] if rotate else [])
    folder = tempfile.mkdtemp(prefix="notex-ocr-")
    paths = []
    try:
        for i, png in enumerate(images):
            path = os.path.join(folder, f"{i}.png")
            with open(path, "wb") as f:
                f.write(png)
            paths.append(path)
        result = run_script(paths, engines_for(codes, available), timeout)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    picked = [pick_lines(r) for r in result["images"][:len(images)]] or [[]]
    text = to_text(picked[0])
    if len(picked) > 1:   # 直的框：轉過的明顯比較像正常文字才用（亂碼行先濾掉再算分）
        best = quality(to_text([ln for ln in picked[0] if _useful(ln)]))
        for lines in picked[1:]:
            score = quality(to_text([ln for ln in lines if _useful(ln)]))
            if score > best * 1.5 + 3:
                text, best = to_text(lines), score
    if not text.strip():
        lacking = missing(codes, available)
        if lacking:
            from .translate import names
            raise OcrError(tr("框裡沒有認出文字。另外，這台 Windows 沒有{langs}的文字辨識，認不出這些語言"
                              "（設定 → 翻譯 有安裝說明）", langs=names(lacking)))
        raise OcrError(tr("框裡沒有認出文字"))
    return text
