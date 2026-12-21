"""現代介面（2026）的設計 token：淺色／深色兩組顏色，跟著 Windows 的淺色／深色模式自動切換。

用法：
    style.c("text")                 → QColor（自繪元件在 paintEvent 裡取，切換模式後 update() 就是新顏色）
    style.css("accent")             → 樣式表用的字串（#RRGGBB 或 rgba(r,g,b,a)）
    style.sheet(w, "QLabel { color: @text2; }")
                                    → 套用樣式表；@名稱 換成目前的顏色，切換模式時自動重套
    style.on_change(fn)             → 切換模式時呼叫 fn()（存弱參照：物件被刪掉就自動移除）
    style.install(app)              → 程式啟動時呼叫一次：決定模式、套調色盤與全域樣式表、監聽 Windows 切換

強制某個模式（截圖、測試）：環境變數 NOTEX_THEME=light 或 dark。
使用者在設定視窗選的「淺色／深色／跟著 Windows」存在 prefs.json 的 theme（apply_preference）。
舊的擬物化介面（木頭書櫃、亞麻、皮革）備份在 git 標籤 classic-skeuomorphic，見 docs/DECISIONS.md D32。
"""

from __future__ import annotations

import os
import re
import weakref
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

LIGHT = {
    "bg": "#F2F2F5",          # 視窗底色（書櫃、面板外）
    "desk": "#E6E6EB",        # 閱讀器裡書頁後面的底
    "surface": "#FFFFFF",     # 卡片、浮動工具列、對話框
    "surface2": "#F7F7FA",    # 側欄、面板
    "glass": "rgba(255,255,255,214)",   # 半透明工具列
    "line": "rgba(0,0,0,26)",           # 細分隔線
    "line2": "rgba(0,0,0,48)",          # 比較明顯的框線（輸入框）
    "text": "#1D1D1F",
    "text2": "#6E6E73",
    "text3": "#A1A1A6",
    "accent": "#0A6CF5",
    "accent_hover": "#2A80FF",
    "accent_soft": "rgba(10,108,245,30)",
    "on_accent": "#FFFFFF",
    "hover": "rgba(0,0,0,12)",
    "pressed": "rgba(0,0,0,26)",
    "shadow": "rgba(0,0,0,38)",
    "field": "#FFFFFF",
    "danger": "#E5342A",
    "success": "#1E9E4A",
    "warn": "#C77700",
    "tooltip": "rgba(40,40,44,240)",
    "on_tooltip": "#FFFFFF",
    "scroll": "rgba(0,0,0,70)",
    # 側邊面板的「紙」（計算紙、手寫計算板）：淺色是白紙／淡綠方格，深色是不刺眼的米黃紙
    "paper": "#FFFFFF", "paper_line": "#E6EAF0", "paper_margin": "#F2C4C4",
    "grid_paper": "#EEF6E8", "grid_minor": "#C4E0BA", "grid_major": "#93C487",
    "card": "#FFFFFF", "card_field": "#F7F8FA", "card_line": "#E3E6EB",
}

DARK = {
    "bg": "#1C1C1E",
    "desk": "#121214",
    "surface": "#2C2C2F",
    "surface2": "#232326",
    "glass": "rgba(38,38,42,220)",
    "line": "rgba(255,255,255,26)",
    "line2": "rgba(255,255,255,52)",
    "text": "#F2F2F5",
    "text2": "#A1A1A6",
    "text3": "#6C6C70",
    "accent": "#3B8CFF",
    "accent_hover": "#5C9FFF",
    "accent_soft": "rgba(59,140,255,52)",
    "on_accent": "#FFFFFF",
    "hover": "rgba(255,255,255,18)",
    "pressed": "rgba(255,255,255,34)",
    "shadow": "rgba(0,0,0,150)",
    "field": "#1C1C1E",
    "danger": "#FF5A50",
    "success": "#3DD36F",
    "warn": "#FFB340",
    "tooltip": "rgba(70,70,76,245)",
    "on_tooltip": "#FFFFFF",
    "scroll": "rgba(255,255,255,80)",
    "paper": "#E2D9C3", "paper_line": "#CCC0A3", "paper_margin": "#D3A091",
    "grid_paper": "#E2D9C3", "grid_minor": "#CFC3A6", "grid_major": "#B3A483",
    "card": "#ECE5D4", "card_field": "#E6DEC9", "card_line": "#C9BD9F",
}

RADIUS = 10          # 卡片、對話框
RADIUS_SMALL = 7     # 按鈕、輸入框
# Windows 的字型在前；Linux 沒有就往後找 Noto（Ubuntu 的 fonts-noto-cjk）
FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Microsoft JhengHei UI", "Noto Sans", "Noto Sans CJK TC", "Noto Sans TC"]

_mode = "light"
_sheets: "weakref.WeakKeyDictionary[QWidget, str]" = weakref.WeakKeyDictionary()
_callbacks: list = []
_RGBA = re.compile(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*(\d+)\)")
_TOKEN = re.compile(r"@([a-z_0-9]+)")


def is_dark() -> bool:
    return _mode == "dark"


def mode() -> str:
    return _mode


def tokens() -> dict[str, str]:
    return DARK if _mode == "dark" else LIGHT


def css(name: str) -> str:
    return tokens()[name]


def c(name: str, alpha: int | None = None) -> QColor:
    """token 的 QColor；alpha 給了就改透明度（0–255）。"""
    value = tokens()[name]
    m = _RGBA.fullmatch(value)
    color = QColor(int(m[1]), int(m[2]), int(m[3]), int(m[4])) if m else QColor(value)
    if alpha is not None:
        color.setAlpha(alpha)
    return color


def grid_colors() -> tuple[str, str, str]:
    """側邊面板方格紙的（底色, 細線, 粗線），給 ink.paint_grid_paper。"""
    t = tokens()
    return t["grid_paper"], t["grid_minor"], t["grid_major"]


def fill(template: str) -> str:
    """樣式表模板：@token 換成顏色（QSS 本身大量用 { }，所以不用 str.format）。"""
    return _TOKEN.sub(lambda m: tokens()[m[1]], template)


def sheet(widget: QWidget, template: str) -> None:
    """套用樣式表並記住模板，切換淺色／深色時自動重套。"""
    _sheets[widget] = template
    widget.setStyleSheet(fill(template))


def on_change(fn: Callable[[], None]) -> None:
    """切換模式時呼叫 fn。綁定方法只存弱參照，物件刪掉就不再呼叫。"""
    ref = weakref.WeakMethod(fn) if hasattr(fn, "__self__") else (lambda f=fn: f)
    _callbacks.append(ref)


def font(size: float, weight: str = "normal") -> QFont:
    """介面字型：Segoe UI Variable（英數字）＋微軟正黑體 UI（中文）。weight：normal／medium／bold。"""
    f = QFont(FONT_FAMILIES)
    f.setPointSizeF(size)
    f.setWeight({"normal": QFont.Weight.Normal, "medium": QFont.Weight.DemiBold,
                 "bold": QFont.Weight.Bold}[weight])
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


typing_generation = [0]  # 打字字型換了就加一：快取圖層用它判斷文字方塊要不要重畫


def typing_font(px: float) -> QFont:
    """文字方塊、便利貼的字型：設定視窗選的「打字字型」，沒選就用介面字型。px = 像素大小。"""
    from .. import prefs

    family = prefs.get("typing_font", "")
    f = QFont(family) if family else font(10)
    if family:
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    f.setPixelSize(max(1, round(px)))
    return f


def set_typing_font(family: str) -> None:
    from .. import prefs

    prefs.set("typing_font", family)
    typing_generation[0] += 1
    app = QApplication.instance()
    if app is not None:
        for w in app.allWidgets():
            w.update()


def _system_mode() -> str:
    forced = os.environ.get("NOTEX_THEME", "").lower()
    if forced in ("light", "dark"):
        return forced
    from .. import prefs

    chosen = prefs.get("theme", "system")  # 設定視窗選了固定的淺色／深色就不跟 Windows
    if chosen in ("light", "dark"):
        return chosen
    app = QGuiApplication.instance()
    if app is None:
        return "light"
    scheme = app.styleHints().colorScheme()
    return "dark" if scheme == Qt.ColorScheme.Dark else "light"


def set_mode(new: str) -> None:
    """切換模式並重畫整個程式（測試與截圖也用這個）。"""
    global _mode
    _mode = new
    app = QApplication.instance()
    if app is None:
        return
    from . import theme

    theme._apply(app)
    for w, template in list(_sheets.items()):
        try:
            w.setStyleSheet(fill(template))
        except RuntimeError:          # C++ 物件已經刪掉
            _sheets.pop(w, None)
    alive = []
    for ref in _callbacks:
        fn = ref()
        if fn is None:
            continue
        try:
            fn()
            alive.append(ref)
        except RuntimeError:
            pass
    _callbacks[:] = alive
    for w in app.allWidgets():
        w.update()


def apply_preference() -> None:
    """設定視窗改了主題之後呼叫：照 prefs 的 theme（或 Windows）重新決定模式。"""
    new = _system_mode()
    if new != _mode:
        set_mode(new)


class _Watcher(QObject):
    def changed(self, _scheme=None) -> None:
        new = _system_mode()
        if new != _mode:
            set_mode(new)


_watcher: _Watcher | None = None


def install(app: QApplication) -> None:
    """啟動時呼叫一次。"""
    global _watcher, _mode
    _mode = _system_mode()
    from . import theme

    theme._apply(app)
    if _watcher is None:
        _watcher = _Watcher()
        app.styleHints().colorSchemeChanged.connect(_watcher.changed)
