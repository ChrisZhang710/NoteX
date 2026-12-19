"""圖片裡的文字辨識（選字翻譯的「框選」）：用 Windows 內建的文字辨識 Windows.Media.Ocr。

- 不用網路、不用另外下載：Windows 10／11 裝了哪個語言就能認哪個語言（這台裝了英文、繁中）。
- 從 Python 叫 WinRT 要另外裝套件，所以改由 PowerShell 跑 resources/ocr/winocr.ps1（Windows 一定有 PowerShell 5.1），
  一次約 0.6 秒，大多是 PowerShell 啟動的時間，辨識本身只要幾十毫秒。
- 繁中、英文兩個辨識器都跑一次再合併：中文辨識器認英文會把空白吃掉（ofa second-ordersystem），
  英文辨識器認中文會變成亂碼，所以每一行看它是不是中文，再挑用哪一邊的結果（pick_lines）。
- 手寫辨識模型（formula_ocr）只認數學式：試過認圖表文字，英文會變成一個字母一個字母、中文全錯，所以不用它。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .i18n import tr
from .paths import resource_dir

TIMEOUT = 30

_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_WORDCHAR = re.compile(r"[A-Za-z\u00c0-\u024f\u0370-\u03ff\u3400-\u9fff\uf900-\ufaff]")
# 中文辨識器在中文字之間加空白（各 元 件）：中文字、全形標點之間的空白拿掉
_CJK_GAP = re.compile(r"(?<=[\u3000-\u303f\u3400-\u9fff\uf900-\ufaff\uff00-\uffef])\s+"
                      r"(?=[\u3000-\u303f\u3400-\u9fff\uf900-\ufaff\uff00-\uffef])")


class OcrError(Exception):
    pass


@dataclass
class Line:
    text: str
    box: tuple[float, float, float, float]   # 像素：x0, y0, x1, y1

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]

    @property
    def width(self) -> float:
        return self.box[2] - self.box[0]


def script_path() -> Path:
    return resource_dir() / "ocr" / "winocr.ps1"


def _powershell() -> str:
    found = shutil.which("powershell")
    if found:
        return found
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0"
               / "powershell.exe")


def run_script(png_path: str, timeout: float = TIMEOUT) -> dict:
    """跑 winocr.ps1，回傳 {"available": [語言], "results": {語言: [{"text", "box"}]}}。"""
    cmd = [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
           "-File", str(script_path()), "-Path", png_path]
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


def _as_list(value) -> list:
    """PowerShell 5.1 的 ConvertTo-Json 有時把只有一個元素的陣列攤平：一律變回 list。"""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _lines(raw) -> list[Line]:
    out = []
    for item in _as_list(raw):
        if not isinstance(item, dict):
            continue
        box = _as_list(item.get("box"))
        if len(box) != 4:
            continue
        text = str(item.get("text", "")).strip()
        if text:
            out.append(Line(text, tuple(float(v) for v in box)))
    return out


def squeeze(text: str) -> str:
    return _CJK_GAP.sub("", text)


def is_chinese(text: str) -> bool:
    s = re.sub(r"\s+", "", text)
    cjk = len(_CJK.findall(s))
    return cjk >= 1 and cjk >= 0.5 * len(s)


def _overlap(a: Line, b: Line) -> float:
    """兩行外框重疊面積佔小的那個的比例。"""
    w = min(a.box[2], b.box[2]) - max(a.box[0], b.box[0])
    h = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min(a.width * a.height, b.width * b.height) or 1.0
    return w * h / small


def _useful(line: Line) -> bool:
    """丟掉不用翻譯的行：座標軸的數字（字母少於 2 個）、轉了 90 度的字認出來的亂碼（又高又窄）。"""
    letters = len(_WORDCHAR.findall(line.text))
    if letters < 2 and not _CJK.search(line.text):
        return False
    if len(re.sub(r"\s+", "", line.text)) >= 2 and line.height > line.width * 1.2:
        return False
    return True


def pick_lines(results: dict) -> list[Line]:
    """合併中文、英文辨識器的結果：中文的行用中文辨識器，其他用英文辨識器（重疊的只留一份），照閱讀順序排。"""
    zh_key = next((k for k in results if k.lower().startswith("zh")), None)
    en_key = next((k for k in results if k.lower().startswith("en")), None)
    zh = _lines(results.get(zh_key)) if zh_key else []
    en = _lines(results.get(en_key)) if en_key else []
    if not zh_key and not en_key:   # 只有別的語言：照它認的用
        zh = [ln for k in results for ln in _lines(results[k])]
    chosen = [Line(squeeze(ln.text), ln.box) for ln in zh if is_chinese(ln.text)]
    if en_key:
        chosen += [ln for ln in en if not any(_overlap(ln, c) > 0.3 for c in chosen)]
    else:
        chosen += [Line(squeeze(ln.text), ln.box) for ln in zh if not is_chinese(ln.text)]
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


def recognize_png(data: bytes, timeout: float = TIMEOUT) -> str:
    """辨識 PNG 圖片裡的文字。認不出字或這台電腦不能辨識時丟 OcrError（訊息給使用者看）。"""
    fd, path = tempfile.mkstemp(suffix=".png", prefix="notex-ocr-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        result = run_script(path, timeout)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if not _as_list(result.get("available")):
        raise OcrError(tr("這台電腦的 Windows 沒有裝文字辨識的語言：到「設定 → 時間與語言 → 語言」加入英文或中文（繁體）"))
    results = result.get("results") or {}
    text = to_text(pick_lines(results if isinstance(results, dict) else {}))
    if not text.strip():
        raise OcrError(tr("框裡沒有認出文字"))
    return text
