"""手寫轉文字：Windows 內建的手寫辨識（Windows.UI.Input.Inking），讓手寫筆記也搜尋得到、也能轉成文字方塊。

- 跟 ocr.py 一樣經 PowerShell 跑 resources/ocr/winink.ps1（不用另外裝 Python 套件）。
- 用 InkAnalyzer：吃的是筆畫座標（不是圖片），所以比拿截圖去認準；它會先分行、分詞，圖（箭頭、框）不當成字。
  中文（繁體）辨識器也認得英文字母和數字。用哪個語言認看 Windows 的手寫辨識器
  （設定 → 時間與語言 → 語言 → 語言選項 → 手寫）。
- 每個詞有好幾個候選字（最可能的在前），搜尋時每個候選都比對：寫得潦草時第一名常常錯，但正確的字多半在候選裡。
- 座標：送出前把頁面 point 換成 DIP（×96/72，約等於 100% 縮放時寫出來的大小），回來再換回 point。

資料格式（存在書庫 ink_text.words）：[{"t": [候選…], "b": [x0, y0, x1, y1], "l": 第幾行}, …]
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path

from .i18n import tr
from .ocr import _powershell
from .paths import resource_dir

SCALE = 96 / 72
TIMEOUT = 90
_CJK = re.compile(r"[\u3000-\u9fff\uac00-\ud7af\uff00-\uffef]")


class InkOcrError(Exception):
    pass


def script_path() -> Path:
    return resource_dir() / "ocr" / "winink.ps1"


def _run(args: list[str], timeout: float) -> dict:
    cmd = [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script_path()),
           *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise InkOcrError(tr("手寫辨識太久沒有回應")) from exc
    except OSError as exc:
        raise InkOcrError(tr("沒辦法啟動 Windows 的手寫辨識（找不到 PowerShell）")) from exc
    out = proc.stdout.decode("utf-8", "replace").strip()
    last = out.splitlines()[-1] if out else ""
    try:
        data = json.loads(last)
    except ValueError:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise InkOcrError(tr("Windows 的手寫辨識失敗：{reason}",
                             reason=(detail[0] if detail else tr("沒有回應"))[:160])) from None
    return data if isinstance(data, dict) else {}


def _as_list(v) -> list:
    """PowerShell 的 ConvertTo-Json 會把只有一個元素的陣列變成那個元素本身。"""
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


_recognizers: list[str] | None = None
_lock = threading.Lock()


SUPPORTED = os.name == "nt"   # Windows.UI.Input.Inking：Linux 版沒有手寫轉文字


def missing_message() -> str:
    """沒有手寫辨識器時給使用者看的說明。"""
    if not SUPPORTED:
        return tr("手寫轉文字目前只有 Windows 版支援。")
    return tr("這台電腦沒有手寫辨識。到 Windows 設定 → 時間與語言 → 語言，在中文或英文的「語言選項」裡加入「手寫」。")


def recognizers(refresh: bool = False) -> list[str]:
    """這台電腦裝了哪些手寫辨識器（名稱）。沒有、或不是 Windows 時是空的。第一次要跑 PowerShell，之後記住。"""
    global _recognizers
    with _lock:
        if _recognizers is None or refresh:
            try:
                _recognizers = [str(n) for n in _as_list(_run(["-List"], 30).get("recognizers"))] if os.name == "nt" else []
            except InkOcrError:
                _recognizers = []
        return list(_recognizers)


def recognize(pages: dict[str, list[list[tuple[float, float]]]], timeout: float = TIMEOUT) -> dict[str, list[dict]]:
    """認好幾頁的筆跡：{頁: [筆畫的點（頁面 point）]} → {頁: [詞]}（詞的格式見模組說明）。沒有辨識器時每頁都是空的。"""
    jobs = [{"key": k, "strokes": [[[round(x * SCALE, 2), round(y * SCALE, 2)] for x, y in s] for s in strokes if s]}
            for k, strokes in pages.items()]
    if not jobs:
        return {}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(jobs, f)
        path = f.name
    try:
        data = _run(["-Json", os.path.abspath(path)], timeout)
    finally:
        os.unlink(path)
    out: dict[str, list[dict]] = {k: [] for k in pages}
    for page in _as_list(data.get("pages")):
        if not isinstance(page, dict) or page.get("key") not in out:
            continue
        for w in _as_list(page.get("words")):
            try:
                texts = list(dict.fromkeys(str(t).strip() for t in _as_list(w.get("t")) if str(t).strip()))
                x0, y0, x1, y1 = (float(v) / SCALE for v in _as_list(w.get("b")))
                line = int(w.get("l", 0))
            except (TypeError, ValueError, AttributeError):
                continue
            if texts:
                out[page["key"]].append({"t": texts, "b": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                                         "l": line})
    return out


# ---- 筆跡 -------------------------------------------------------------------------
def pen_points(strokes) -> list[list[tuple[float, float]]]:
    """只認鋼筆寫的（螢光筆、圖形不是字）。"""
    return [list(s.points) for s in strokes if s.tool == "pen" and s.points]


def signature(strokes) -> str:
    """這頁鋼筆筆跡的指紋：寫了、擦了、搬了都會變，一樣就不用重認。"""
    h = hashlib.sha1()
    for s in sorted((s for s in strokes if s.tool == "pen" and s.points), key=lambda s: s.id):
        (ax, ay), (bx, by) = s.points[0], s.points[-1]
        h.update(f"{s.id}:{len(s.points)}:{ax:.1f},{ay:.1f}:{bx:.1f},{by:.1f};".encode())
    return h.hexdigest()


# ---- 搜尋與排成文字 -----------------------------------------------------------------
def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s).casefold()


def _union(boxes) -> list[float]:
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def lines(words: list[dict]) -> list[list[dict]]:
    """詞照辨識器分好的行排（行由上而下、行內由左而右）。"""
    rows: dict[int, list[dict]] = {}
    for w in words:
        rows.setdefault(int(w.get("l", 0)), []).append(w)
    ordered = sorted(rows.values(), key=lambda r: min(w["b"][1] for w in r))
    return [sorted(r, key=lambda w: w["b"][0]) for r in ordered]


def _join(tokens: list[str]) -> str:
    out = ""
    for t in tokens:
        if out and t and not _CJK.match(out[-1]) and not _CJK.match(t[0]):
            out += " "
        out += t
    return out


def as_text(words: list[dict]) -> str:
    """認出來的字照行排好（轉成文字方塊用）。"""
    return "\n".join(_join([w["t"][0] for w in row]) for row in lines(words))


def find(words: list[dict], query: str) -> list[tuple[list[float], str]]:
    """在一頁的手寫裡找 query（不分大小寫、不管空白）：[(外框, 找到的那段字)]。每個候選字都比對；跨好幾個詞的也找得到。"""
    q = _norm(query)
    if not q:
        return []
    hits: list[tuple[list[float], str]] = []
    seen: set[tuple] = set()

    def add(box, text):
        key = tuple(round(v) for v in box)
        if key not in seen:
            seen.add(key)
            hits.append((box, text))

    for w in words:
        for cand in w["t"]:
            if q in _norm(cand):
                add(w["b"], cand)
                break
    for row in lines(words):  # 跨詞（中文一個字就是一個詞）：同一行的第一名接起來找
        joined, spans = "", []
        for w in row:
            t = _norm(w["t"][0])
            spans.append((len(joined), len(joined) + len(t), w))
            joined += t
        start = joined.find(q)
        while start >= 0:
            end = start + len(q)
            covered = [w for a, b, w in spans if a < end and b > start]
            if len(covered) > 1:
                add(_union([w["b"] for w in covered]), _join([w["t"][0] for w in covered]))
            start = joined.find(q, start + 1)
    return hits
