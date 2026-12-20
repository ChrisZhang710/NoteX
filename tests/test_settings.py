"""設定視窗：主題、語言、翻譯語言組合、打字字型、Python 套件（prefs 寫在暫存資料夾，見 conftest）。"""

import sys
from pathlib import Path

import matplotlib
import pytest
from PySide6.QtWidgets import QApplication

from notex import prefs
from notex.ui import settings, style
from notex.ui.settings import SettingsDialog

FONT = Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf" / "DejaVuSerif.ttf"


@pytest.fixture
def dlg():
    d = SettingsDialog()
    yield d
    if d.proc is not None:
        d.proc.waitForFinished(30_000)
    d.close()
    d.deleteLater()
    QApplication.processEvents()


@pytest.fixture(autouse=True)
def _fake_ocr_languages(monkeypatch):
    """設定的翻譯頁會問 Windows 能辨識哪些語言：假裝這台有英文、繁中（不跑 PowerShell）。"""
    from notex import ocr

    langs = ["en-US", "zh-Hant-TW"]
    monkeypatch.setattr(ocr, "available_languages", lambda refresh=False, timeout=0: list(langs))
    return langs


@pytest.fixture(autouse=True)
def _restore_prefs():
    saved = dict(prefs._load())
    mode = style.mode()
    yield
    prefs._cache = saved
    prefs.set("theme", saved.get("theme", "system"))
    style.set_mode(mode)


def test_theme_choice_overrides_windows(dlg):
    dlg.set_theme("dark")
    assert style.is_dark() and prefs.get("theme") == "dark"
    dlg.set_theme("light")
    assert not style.is_dark()
    prefs.reload()
    assert prefs.get("theme") == "light"   # 真的寫進檔案


def test_language_needs_restart(dlg):
    dlg.lang_box.setCurrentIndex(dlg.lang_box.findData("en"))
    assert prefs.get("language") == "en"
    assert not dlg.btn_restart.isHidden() and "Restart" in dlg.lang_note.text()
    fired = []
    dlg.restartRequested.connect(lambda: fired.append(1))
    dlg.btn_restart.click()
    assert fired == [1]
    dlg2 = SettingsDialog()
    dlg2.lang_box.setCurrentIndex(dlg2.lang_box.findData("zh_TW"))
    assert dlg2.btn_restart.isHidden()     # 改回現在的語言：不用重新啟動
    dlg2.deleteLater()


def test_import_font_and_typing_font(dlg, tmp_path):
    assert FONT.is_file()
    dlg.import_font_files([FONT])
    assert FONT.name in prefs.get("fonts") and (prefs.fonts_dir() / FONT.name).is_file()
    assert prefs.get("typing_font") == "DejaVu Serif"            # 匯入後自動選它
    assert style.typing_font(20).family() == "DejaVu Serif"
    gen = style.typing_generation[0]
    dlg.font_default.click()
    assert prefs.get("typing_font") == "" and style.typing_generation[0] == gen + 1
    assert "DejaVu Serif" in settings.load_fonts()               # 下次啟動也會載入
    dlg.font_list.setCurrentRow(0)
    dlg.btn_font_remove.click()
    assert FONT.name not in prefs.get("fonts")


def test_bad_font_file_is_refused(tmp_path):
    bad = tmp_path / "fake.ttf"
    bad.write_bytes(b"not a font")
    assert settings.import_font(bad) == []
    assert not (prefs.fonts_dir() / "fake.ttf").exists()


def test_textbox_uses_typing_font(tmp_path):
    from notex.ui import ink

    style.set_typing_font("Arial")
    try:
        assert ink.layout_rich("abc", 20, 500, typing=True).font.family() == "Arial"
        assert ink.layout_rich("abc", 20, 500).font.family() != "Arial"   # 介面文字不受影響
    finally:
        style.set_typing_font("")


def _fake_package(name: str, version: str) -> Path:
    root = prefs.packages_dir()
    (root / name).mkdir(exist_ok=True)
    (root / name / "__init__.py").write_text("VALUE = 42\n", encoding="utf-8")
    dist = root / f"{name}-{version}.dist-info"
    dist.mkdir(exist_ok=True)
    (dist / "METADATA").write_text("Name: x\n", encoding="utf-8")
    (dist / "RECORD").write_text(f"{name}/__init__.py,,\n{dist.name}/METADATA,,\n{dist.name}/RECORD,,\n",
                                 encoding="utf-8")
    return dist


def test_packages_list_and_uninstall(dlg):
    dist = _fake_package("notexdemo", "1.2")
    (prefs.packages_dir() / "mytool.py").write_text("X = 1\n", encoding="utf-8")
    dlg._fill_packages()
    texts = [dlg.pkg_list.item(i).text() for i in range(dlg.pkg_list.count())]
    assert "notexdemo  1.2" in texts and any("mytool.py" in t for t in texts)
    assert "notexdemo" not in settings.loose_items()
    dlg.pkg_list.setCurrentRow(texts.index("notexdemo  1.2"))
    dlg.btn_pkg_remove.click()
    assert not dist.exists() and not (prefs.packages_dir() / "notexdemo").exists()
    assert (prefs.packages_dir() / "mytool.py").exists()        # 自己放的不動
    (prefs.packages_dir() / "mytool.py").unlink()


def test_pip_install_runs_in_background(dlg, monkeypatch):
    """不真的下載：把 Python 換成只印出參數的指令，確認命令列與結束後的處理。"""
    monkeypatch.setattr(settings, "find_python",
                        lambda: [sys.executable, "-c", "import sys; print(' '.join(sys.argv[1:]))"])
    assert dlg.install(["sympy-extra"])
    assert not dlg.install(["again"])      # 一次只裝一個
    assert dlg.proc.waitForFinished(30_000)
    QApplication.processEvents()
    log = dlg.pkg_log.toPlainText()
    assert "--target" in log and str(prefs.packages_dir()) in log and "sympy-extra" in log
    assert dlg.proc is None and dlg.btn_install.isEnabled()


def test_kernel_loads_user_packages_and_startup_code():
    from notex.mathx.kernel import KernelSession

    dist = _fake_package("notexdemo", "1.0")
    prefs.set("startup_code", "import notexdemo\nanswer = notexdemo.VALUE + 1")
    k = KernelSession(bootstrap="x = 1")
    try:
        k.start()
        assert k.execute("print(answer)").text().strip() == "43"
        assert k.startup_error == ""
        prefs.set("startup_code", "import no_such_module_here")
        k.restart()
        assert "no_such_module_here" in k.startup_error           # 出錯也照樣能用
        assert k.execute("print(x)").text().strip() == "1"
    finally:
        k.shutdown()
        prefs.set("startup_code", "")
        settings.uninstall(dist)


def test_shelf_has_settings_button(tmp_path):
    from notex.core.importer import BookImporter
    from notex.core.library import Library
    from notex.render.client import RenderClient
    from notex.ui.shelf import ShelfWindow

    lib = Library(tmp_path / "lib")
    client = RenderClient()
    shelf = ShelfWindow(lib, BookImporter(lib, client), client)
    try:
        shelf.btn_settings.click()
        QApplication.processEvents()
        opened = [w for w in QApplication.topLevelWidgets() if isinstance(w, SettingsDialog) and w.isVisible()]
        assert opened
        for w in opened:
            w.close()
    finally:
        shelf.deleteLater()
        client.shutdown()
        lib.close()


def _wait(cond, timeout=10.0):
    import time
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_translate_pairs_and_ocr_language_check(dlg, _fake_ocr_languages):
    from notex import translate

    dlg.show_page("translate")
    assert _wait(lambda: dlg.ocr_available is not None)
    items = lambda: [dlg.pair_list.item(i).text() for i in range(dlg.pair_list.count())]   # noqa: E731
    assert items() == ["英文 → 繁體中文", "繁體中文 → 英文"]
    assert dlg.ocr_status.text() == "✓ 英文\n✓ 繁體中文" and dlg.ocr_help.isHidden()
    # 加日文：這台沒有日文的文字辨識 → 警告＋安裝說明＋指令
    assert dlg.add_pair("ja", "zh-TW")
    assert translate.pairs()[-1] == ("ja", "zh-TW") and items()[-1] == "日文 → 繁體中文"
    assert not dlg.pair_warn.isHidden() and "日文" in dlg.pair_warn.text()
    assert "✗ 日文" in dlg.ocr_status.text() and not dlg.ocr_help.isHidden()
    assert "Language.OCR~~~ja-JP~0.0.1.0" in dlg.ocr_cmd.text()
    # 重複、同一種語言：不加
    assert not dlg.add_pair("ja", "zh-TW") and not dlg.add_pair("en", "en")
    # 上移、移除
    dlg.pair_list.setCurrentRow(2)
    dlg.move_pair(-1)
    assert translate.pairs()[1] == ("ja", "zh-TW") and dlg.pair_list.currentRow() == 1
    dlg.remove_pair()
    assert ("ja", "zh-TW") not in translate.pairs() and dlg.ocr_help.isHidden()
    # 裝好日文之後重新檢查：不再警告
    _fake_ocr_languages.append("ja-JP")
    dlg.check_ocr(refresh=True)
    assert _wait(lambda: "ja-JP" in (dlg.ocr_available or []))
    dlg.add_pair("ja", "zh-TW")
    assert dlg.pair_warn.isHidden() and "✓ 日文" in dlg.ocr_status.text()
    # 至少留一個
    translate.set_pairs([("en", "zh-TW")])
    dlg._fill_pairs(0)
    dlg.remove_pair()
    assert translate.pairs() == [("en", "zh-TW")] and "至少" in dlg.pair_warn.text()
    prefs.set("translate_pairs", None)


def test_about_line_at_bottom(dlg):
    """最下面的軟體資訊：版本、製作人、問題回報信箱（mailto 連結）；版本跟安裝檔一致。"""
    import re

    from PySide6.QtWidgets import QLabel

    from notex import AUTHOR, CONTACT, __version__

    about = dlg.findChild(QLabel, "about")
    assert about is not None and about.openExternalLinks()
    text = about.text()
    assert __version__ in text and AUTHOR == "Chris Zhang" and AUTHOR in text
    assert f'href="mailto:{CONTACT}"' in text and CONTACT == "chris@chriszhang.net"
    dlg.show()
    QApplication.processEvents()
    try:
        assert about.geometry().top() > dlg.pages.geometry().bottom()  # 在設定內容的下面
    finally:
        dlg.close()  # 開著會蓋住之後測試的視窗（滑鼠事件跑到它身上）
    iss = (Path(__file__).resolve().parents[1] / "packaging" / "notex.iss").read_text(encoding="utf-8")
    assert re.search(r'#define AppVersion "([^"]+)"', iss).group(1) == __version__


def test_experimental_handwriting_switch(dlg, monkeypatch):
    """前瞻功能：手寫轉文字預設關；打開會記在偏好設定、通知開著的書，並檢查這台有沒有手寫辨識。"""
    from notex import inkocr
    from notex.ui import ink_index

    monkeypatch.setattr(ink_index, "ENABLED", True)
    names = [["Microsoft 中文(繁體)手寫辨識器"]]
    monkeypatch.setattr(inkocr, "recognizers", lambda refresh=False: names[0])
    seen = []
    ink_index.switch.changed.connect(seen.append)
    try:
        dlg.show_page("experimental")
        assert not dlg.chk_handwriting.isChecked() and not ink_index.enabled()
        dlg.chk_handwriting.setChecked(True)
        assert prefs.get("handwriting_text") is True and ink_index.enabled() and seen == [True]
        assert _wait(lambda: "中文(繁體)" in dlg.ink_status.text())
        assert dlg.btn_ink_settings.isHidden()
        names[0] = []                                   # 沒有手寫辨識：說明怎麼裝
        dlg.check_handwriting()
        assert _wait(lambda: "沒有手寫辨識" in dlg.ink_status.text()) and not dlg.btn_ink_settings.isHidden()
        dlg.chk_handwriting.setChecked(False)
        assert prefs.get("handwriting_text") is False and seen == [True, False] and dlg.ink_status.isHidden()
    finally:
        ink_index.switch.changed.disconnect(seen.append)

