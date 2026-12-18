"""現代介面的色票系統（notex/ui/style.py）：淺色／深色切換、樣式表自動重套。"""

import gc

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from notex.ui import style


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def light(app):
    before = style.mode()
    style.set_mode("light")
    yield app
    style.set_mode(before)


def test_tokens_complete():
    """淺色、深色兩套 token 要一一對應，少一個切換時就會 KeyError。"""
    assert set(style.LIGHT) == set(style.DARK)


def test_fill_and_color(light):
    assert style.fill("color: @text; background: @bg;") == f"color: {style.LIGHT['text']}; background: {style.LIGHT['bg']};"
    glass = style.c("glass")
    assert glass.alpha() < 255                       # rgba(...) 要解析出透明度
    assert style.c("accent", 40).alpha() == 40
    with pytest.raises(KeyError):
        style.fill("@no_such_token")


def test_sheet_reapplied_on_mode_change(light):
    """用 style.sheet 設的樣式表，切到深色時要自動換顏色——包含只掛在版面上、Python 沒留參照的元件。"""
    parent = QWidget()
    lay = QVBoxLayout(parent)

    def build() -> None:
        lab = QLabel("x")
        style.sheet(lab, "color: @text;")
        lay.addWidget(lab)

    build()
    gc.collect()
    lab = parent.findChild(QLabel)
    assert style.LIGHT["text"] in lab.styleSheet()
    style.set_mode("dark")
    assert style.DARK["text"] in lab.styleSheet()
    assert QApplication.instance().palette().window().color() == style.c("bg")
    style.set_mode("light")
    assert style.LIGHT["text"] in lab.styleSheet()
    parent.deleteLater()


def test_deleted_widget_does_not_break_switch(light):
    w = QLabel()
    style.sheet(w, "color: @text;")
    w.deleteLater()
    QApplication.processEvents()
    style.set_mode("dark")          # 已刪掉的元件不能讓切換出錯
    style.set_mode("light")


def test_on_change_weak(light):
    calls = []

    class Owner:
        def cb(self):
            calls.append(style.mode())

    o = Owner()
    style.on_change(o.cb)
    style.set_mode("dark")
    assert calls == ["dark"]
    del o
    gc.collect()
    style.set_mode("light")
    assert calls == ["dark"]        # 物件刪掉後不再被呼叫


def test_env_override(monkeypatch, app):
    monkeypatch.setenv("NOTEX_THEME", "dark")
    assert style._system_mode() == "dark"
    monkeypatch.setenv("NOTEX_THEME", "light")
    assert style._system_mode() == "light"


def test_tool_icons_render(app):
    """鉛筆盒每個工具都有 Lucide 圖示，畫得出來，顏色照指定的換。"""
    from PySide6.QtGui import QColor

    from notex.ui import icons
    from notex.ui.pencil_case import ICONS, TOOLS

    assert {name for name, _ in TOOLS} == set(ICONS)
    for name in ICONS.values():
        img = icons.pixmap(name, QColor("#0A6CF5"), 24, 2.0).toImage()
        assert img.width() == 48
        inked = [img.pixelColor(x, y) for x in range(48) for y in range(48) if img.pixelColor(x, y).alpha() > 200]
        assert inked, name
        assert all(c.blue() > c.red() for c in inked), name      # currentColor 換成了藍色
