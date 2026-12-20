"""介面語言：每個 tr("…") 都要有英文翻譯，翻譯裡的 {參數} 要和原文一樣。"""

import ast
import json
import re
from pathlib import Path

import pytest

from notex import i18n

ROOT = Path(__file__).resolve().parents[1]
LOCALE = ROOT / "notex" / "resources" / "locale" / "en"
_FIELD = re.compile(r"(?<!\{)\{([a-zA-Z_][a-zA-Z0-9_]*)[^{}]*\}(?!\})")


def _keys_in_source() -> dict[str, list[str]]:
    """程式裡 tr("字面字串") 的原文 → 出現在哪些檔案。"""
    found: dict[str, list[str]] = {}
    for f in (ROOT / "notex").rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "tr"
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                found.setdefault(node.args[0].value, []).append(f.relative_to(ROOT).as_posix())
    return found


def _catalog() -> dict[str, str]:
    table: dict[str, str] = {}
    for f in sorted(LOCALE.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        assert isinstance(data, dict), f
        for k, v in data.items():
            assert isinstance(k, str) and isinstance(v, str) and v.strip(), (f.name, k)
        table.update(data)
    return table


def test_every_tr_string_has_english():
    table = _catalog()
    missing = {k: v for k, v in _keys_in_source().items() if k not in table}
    assert not missing, "沒有英文翻譯：\n" + "\n".join(f"{v[0]}: {k!r}" for k, v in list(missing.items())[:40])


def test_placeholders_match():
    bad = []
    for k, v in _catalog().items():
        if set(_FIELD.findall(k)) != set(_FIELD.findall(v)):
            bad.append((k, v))
    assert not bad, bad[:20]


def test_english_has_no_chinese_left():
    cjk = re.compile(r"[\u4e00-\u9fff]")
    allowed = {"範例：拉普拉斯轉換 Laplace transform 0123456789"}  # 字型預覽：故意中英都有
    left = [(k, v) for k, v in _catalog().items() if cjk.search(v) and k not in allowed]
    assert not left, left[:20]


def test_tr_switches_language(monkeypatch):
    key = "設定"
    try:
        i18n.set_language("zh_TW")
        assert i18n.tr(key) == "設定"
        assert i18n.tr("已還原「{title}」", title="A") == "已還原「A」"
        i18n.set_language("en")
        assert i18n.tr(key) == "Settings"
        assert i18n.tr("沒有這句翻譯 {x}", x=1) == "沒有這句翻譯 1"   # 沒翻到：照樣顯示原文
    finally:
        i18n.set_language("zh_TW")


def test_qt_buttons_follow_chinese_ui():
    """中文介面：Qt 自己的按鈕（QMessageBox、QInputDialog 的取消、是／否）也是中文，不會冒出 Cancel。"""
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    try:
        i18n.set_language("en")
        assert not i18n.install_qt_translations(app)  # 英文介面不用裝
        i18n.set_language("zh_TW")
        assert i18n.install_qt_translations(app)
        assert QCoreApplication.translate("QPlatformTheme", "Cancel") == "取消"
        assert QCoreApplication.translate("QPlatformTheme", "&Yes") != "&Yes"
    finally:
        for t in i18n._qt_translators:
            app.removeTranslator(t)
        i18n._qt_translators.clear()
        i18n.set_language("zh_TW")


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_main_windows_build_in_both_languages(lang, tmp_path):
    """兩種語言都能建出書櫃與設定視窗（翻譯裡的 {參數} 打錯會在這裡炸）。"""
    from PySide6.QtWidgets import QApplication

    from notex.core.library import Library
    from notex.ui.settings import SettingsDialog

    try:
        i18n.set_language(lang)
        lib = Library(tmp_path / "lib")
        from notex.core.importer import BookImporter
        from notex.render.client import RenderClient
        from notex.ui.shelf import ShelfWindow

        client = RenderClient()
        shelf = ShelfWindow(lib, BookImporter(lib, client), client)
        dlg = SettingsDialog(shelf)
        for i in range(dlg.pages.count()):
            dlg.show_page(dlg._keys[i])
        QApplication.processEvents()
        assert (dlg.windowTitle() == "Settings") == (lang == "en")
        dlg.deleteLater()
        shelf.deleteLater()
        client.shutdown()
        lib.close()
    finally:
        i18n.set_language("zh_TW")


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_side_panel_headers_fit_at_minimum_width(lang, tmp_path):
    """手寫計算、計算紙、問 AI 拉到最窄時，標頭的標題和面板裡的按鈕都不會被擠扁（英文字比較長）。"""
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton

    from notex.core.library import Library
    from notex.mathx.worker import KernelWorker
    from notex.ui.ai_panel import AiPanel
    from notex.ui.hw_panel import HandwritingPanel
    from notex.ui.math_panel import MathPanel

    try:
        i18n.set_language(lang)
        lib = Library(tmp_path / "lib")
        kernel = KernelWorker()
        for panel in (HandwritingPanel(lib, kernel), MathPanel(lib, kernel), AiPanel(lib)):
            panel.resize(panel.minimumWidth(), 700)
            panel.show()
            for _ in range(5):
                QApplication.processEvents()
            head = panel.layout().itemAt(0).widget()
            for w in head.findChildren(QLabel) + panel.findChildren(QPushButton):
                if w.sizePolicy().horizontalPolicy().name in ("Ignored", "Expanding") or not w.isVisible():
                    continue
                assert w.width() >= w.sizeHint().width() - 1, (lang, type(panel).__name__, w.text(), w.width())
            panel.close()
    finally:
        i18n.set_language("zh_TW")

