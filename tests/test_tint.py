"""紙張顏色：染色結果與夜間筆跡換色。"""

import pytest
from PySide6.QtGui import QColor, QGuiApplication, QImage

from notex.ui import tint


@pytest.fixture(scope="module", autouse=True)
def app():
    return QGuiApplication.instance()


def filled(color):
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    return img


def test_white_returns_same_image():
    img = filled("white")
    assert tint.apply(img, "white") is img
    assert tint.apply(img, "不認得的值") is img


def test_night_is_dark_paper_with_soft_light_text():
    paper = tint.apply(filled("white"), "night").pixelColor(2, 2)
    text = tint.apply(filled("black"), "night").pixelColor(2, 2)
    assert paper.lightness() < 50 and 170 < text.lightness() < 235


@pytest.mark.parametrize("mode", ["cream", "green"])
def test_tints_keep_black_text(mode):
    assert tint.apply(filled("black"), mode).pixelColor(2, 2).lightness() == 0
    assert tint.apply(filled("white"), mode).pixelColor(2, 2) != QColor("white")


@pytest.mark.parametrize("color", ["#1A3C8B", "#C0282D", "#1E7B3A"])
def test_night_ink_keeps_hue(color):
    """藍筆在夜間還是藍的，不會反相成橘色，而且夠亮看得見。"""
    shown = tint.apply(filled(tint.ink_color(color, True)), "night").pixelColor(2, 2)
    diff = abs(shown.hue() - QColor(color).hue())
    assert min(diff, 360 - diff) < 35
    assert shown.lightness() > 90
    assert tint.ink_color(color, False) == color
