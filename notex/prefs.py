"""這台電腦的偏好設定（不跟書庫走）：介面主題、語言、打字字型、Python 套件。

存在 %LOCALAPPDATA%\\NoteX\\prefs.json。用 JSON 而不是書庫的 settings 表，因為：
- 主題和語言要在書庫打開之前就決定（啟動畫面、錯誤訊息）。
- 計算核心、渲染行程這些子行程也要讀得到語言，它們不開書庫。

環境變數 NOTEX_PREFS 可以指定別的檔案（測試用，不要動到使用者真正的設定）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULTS: dict = {
    "theme": "system",       # system／light／dark
    "language": "zh_TW",     # zh_TW／en
    "typing_font": "",       # 文字方塊、便利貼用的字型（空字串 = 介面字型）
    "fonts": [],             # 匯入的字型檔名（在 fonts_dir() 裡）
    "startup_code": "",      # 計算核心每次啟動後自動執行的程式碼
    "handwriting_text": False,  # 前瞻功能：手寫轉文字（背景辨識手寫、搜尋得到手寫、套索轉文字方塊）
}

_cache: dict | None = None


def path() -> Path:
    override = os.environ.get("NOTEX_PREFS")
    if override:
        return Path(override)
    from .paths import local_app_dir

    return local_app_dir() / "prefs.json"


def _load() -> dict:
    global _cache
    if _cache is None:
        data = {}
        try:
            data = json.loads(path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        _cache = {**DEFAULTS, **(data if isinstance(data, dict) else {})}
    return _cache


def get(key: str, default=None):
    value = _load().get(key)
    return default if value is None else value


def set(key: str, value) -> None:  # noqa: A001 - prefs.set 讀起來最自然
    data = _load()
    data[key] = value
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def reload() -> None:
    """測試用：丟掉快取，下次重新讀檔。"""
    global _cache
    _cache = None


def data_dir(name: str) -> Path:
    """這台電腦上 NoteX 自己的資料夾（fonts、python-packages）。NOTEX_PREFS 有設時跟著它放。"""
    override = os.environ.get("NOTEX_PREFS")
    if override:
        base = Path(override).parent
    else:
        from .paths import local_app_dir

        base = local_app_dir()
    d = base / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def fonts_dir() -> Path:
    return data_dir("fonts")


def packages_dir() -> Path:
    """使用者自己加的 Python 套件：計算核心啟動時加進 sys.path。"""
    return data_dir("python-packages")
