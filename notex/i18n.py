"""介面語言：繁體中文（原文）與英文。

用法：
    from ..i18n import tr
    tr("匯入")                                 → 中文介面回傳原文；英文介面回傳翻譯
    tr("已還原「{title}」", title=book.title)   → 有參數時最後再 format（翻譯裡用同樣的 {名稱}）

原文就是查表的鍵，所以程式裡照樣寫中文、讀起來不變；英文翻譯放在
notex/resources/locale/en/*.json（一個區塊一個檔，例如 shelf.json、reader.json），啟動時全部合併。
沒翻到的字串照樣顯示中文，不會出錯。

語言來自 prefs.json 的 language（設定視窗可改，重新啟動後生效）；環境變數 NOTEX_LANG 可以強制（測試、截圖）。
子行程（計算核心、渲染）也讀同一個檔，所以錯誤訊息跟介面同一種語言。
"""

from __future__ import annotations

import json
import os

LANGUAGES = {"zh_TW": "繁體中文", "en": "English"}

_lang: str | None = None
_table: dict[str, str] | None = None


def language() -> str:
    global _lang
    if _lang is None:
        forced = os.environ.get("NOTEX_LANG", "")
        if forced in LANGUAGES:
            _lang = forced
        else:
            from . import prefs

            _lang = prefs.get("language", "zh_TW")
            if _lang not in LANGUAGES:
                _lang = "zh_TW"
    return _lang


def set_language(lang: str) -> None:
    """切換語言（測試用；正式介面要重新啟動，已經建好的元件不會跟著換）。"""
    global _lang, _table
    _lang = lang if lang in LANGUAGES else "zh_TW"
    _table = None


def _catalog() -> dict[str, str]:
    global _table
    if _table is None:
        _table = {}
        if language() != "zh_TW":
            from .paths import resource_dir

            folder = resource_dir() / "locale" / language()
            for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
                try:
                    _table.update(json.loads(f.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    pass
    return _table


def tr(text: str, /, **kw) -> str:   # / ：訊息裡可以有 {text} 這個參數
    s = _catalog().get(text, text) if language() != "zh_TW" else text
    if kw:
        try:
            return s.format(**kw)
        except (KeyError, IndexError, ValueError):   # 翻譯裡的 {名稱} 打錯：退回原文
            return text.format(**kw)
    return s


def is_english() -> bool:
    return language() == "en"


_qt_translators: list = []


def install_qt_translations(app) -> bool:
    """Qt 自己的按鈕（是／否、確定／取消、檔案對話框）也跟著介面語言。

    Qt 預設是英文：中文介面沒裝這個時，QMessageBox.question、QInputDialog 的按鈕會是 Yes／Cancel。
    PySide6 內附 qtbase_zh_TW.qm（打包時 PyInstaller 會一起帶上）。英文介面不用裝。
    """
    if language() != "zh_TW":
        return False
    from PySide6.QtCore import QLibraryInfo, QTranslator

    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    tr_ = QTranslator(app)
    if not tr_.load("qtbase_zh_TW", path):
        return False
    app.installTranslator(tr_)
    _qt_translators.append(tr_)
    return True

