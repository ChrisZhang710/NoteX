"""設定視窗：外觀（淺色／深色）、語言、打字字型、Python 套件。

從書櫃上方的「⚙ 設定」和閱讀器右鍵選單最下面打開。設定存在 prefs.json（這台電腦），不跟書庫走。

- 外觀：跟著 Windows／淺色／深色，馬上套用。
- 語言：繁體中文／English，存起來，重新啟動後生效（已經建好的按鈕不會自己換字）；可以按「立即重新啟動」。
- 字型：匯入 .ttf／.otf／.ttc（複製到 %LOCALAPPDATA%\\NoteX\\fonts，每次啟動時註冊），
  選文字方塊與便利貼用的「打字字型」。
- Python：計算紙與手寫計算用的核心會把「套件資料夾」加進 sys.path（放在內建套件後面，不會蓋掉內建的
  numpy／sympy）。可以用電腦上的 Python 3.12 的 pip 裝套件進去，或直接把 .py 檔／套件資料夾放進去；
  還有「啟動時執行的程式碼」（例如 import scipy.signal as sig）。改完要按計算紙的「↻ 重啟」才生效。
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFileDialog, QFontComboBox, QHBoxLayout,
                               QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QRadioButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import prefs
from ..i18n import LANGUAGES, language, tr
from ..paths import is_frozen
from . import style

FONT_SUFFIXES = (".ttf", ".otf", ".ttc")


# ---- 字型 ---------------------------------------------------------------------
def load_fonts() -> list[str]:
    """啟動時呼叫：註冊匯入過的字型，回傳字型家族名稱。"""
    families: list[str] = []
    for name in prefs.get("fonts", []):
        f = prefs.fonts_dir() / name
        if f.is_file():
            fid = QFontDatabase.addApplicationFont(str(f))
            if fid >= 0:
                families += QFontDatabase.applicationFontFamilies(fid)
    return families


def import_font(path: Path) -> list[str]:
    """把字型檔複製進 fonts 資料夾並註冊，回傳家族名稱；不是能用的字型時回傳空串列（不留下檔案）。"""
    if path.suffix.lower() not in FONT_SUFFIXES:
        return []
    dest = prefs.fonts_dir() / path.name
    if dest.resolve() != path.resolve():
        shutil.copy2(path, dest)
    fid = QFontDatabase.addApplicationFont(str(dest))
    families = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    if not families:
        dest.unlink(missing_ok=True)
        return []
    names = list(prefs.get("fonts", []))
    if dest.name not in names:
        prefs.set("fonts", [*names, dest.name])
    return families


def remove_font(name: str) -> None:
    prefs.set("fonts", [n for n in prefs.get("fonts", []) if n != name])
    try:
        (prefs.fonts_dir() / name).unlink(missing_ok=True)
    except OSError:  # 這次執行還在用（已註冊）：下次啟動就不會再載入，檔案留著無妨
        pass


# ---- Python 套件 --------------------------------------------------------------
def find_python() -> list[str] | None:
    """裝套件用的 Python 3.12（和 NoteX 內建的同版本，編譯過的套件才載得進來）。找不到回傳 None。"""
    if not is_frozen():
        return [sys.executable]
    tries = [["py", "-3.12"]]
    exe = shutil.which("python")
    if exe and "WindowsApps" not in exe:  # 微軟商店的假 python.exe 會跳出商店
        tries.append([exe])
    for cmd in tries:
        try:
            out = subprocess.run([*cmd, "-c", "import sys;print(sys.version_info[:2])"], capture_output=True,
                                 text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            continue
        if out.returncode == 0 and out.stdout.strip() == "(3, 12)":
            return cmd
    return None


def installed_packages() -> list[tuple[str, str, Path]]:
    """套件資料夾裡用 pip 裝的套件：（名稱, 版本, dist-info 資料夾）。"""
    out = []
    for d in sorted(prefs.packages_dir().glob("*.dist-info")):
        m = re.match(r"(.+?)-([^-]+)\.dist-info$", d.name)
        if m:
            out.append((m.group(1), m.group(2), d))
    return out


def loose_items() -> list[str]:
    """不是 pip 裝的東西（使用者自己放的 .py 檔、資料夾）。"""
    owned: set[str] = set()
    for _n, _v, d in installed_packages():
        owned.add(d.name)
        for top in _record_tops(d):
            owned.add(top)
    return [p.name for p in sorted(prefs.packages_dir().iterdir())
            if p.name not in owned and p.name != "__pycache__" and not p.name.endswith(".dist-info")
            and (p.is_dir() or p.suffix == ".py")]


def _record_tops(dist: Path) -> set[str]:
    tops = set()
    try:
        for line in (dist / "RECORD").read_text(encoding="utf-8").splitlines():
            rel = line.split(",")[0]
            if rel and not rel.startswith(".."):
                tops.add(rel.replace("\\", "/").split("/")[0])
    except OSError:
        pass
    return tops


def uninstall(dist: Path) -> None:
    """照 RECORD 刪掉這個套件裝的檔案（pip uninstall 不支援 --target 裝的套件）。"""
    root = prefs.packages_dir().resolve()
    dirs = set()
    try:
        lines = (dist / "RECORD").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        rel = line.split(",")[0]
        if not rel:
            continue
        f = (root / rel).resolve()
        if root not in f.parents:  # 不刪套件資料夾外面的東西
            continue
        f.unlink(missing_ok=True)
        dirs.add(f.parent)
    for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        while d != root and root in d.parents:
            pycache = d / "__pycache__"
            if pycache.is_dir() and not any(x.suffix != ".pyc" for x in pycache.iterdir()):
                shutil.rmtree(pycache, ignore_errors=True)
            try:
                d.rmdir()
            except OSError:
                break
            d = d.parent
    shutil.rmtree(dist, ignore_errors=True)


# ---- 視窗 ---------------------------------------------------------------------
_NAV = ("QListWidget { background: transparent; border: none; outline: none; }"
        "QListWidget::item { color: @text; padding: 8px 12px; border-radius: 7px; margin: 1px 0; }"
        "QListWidget::item:selected { background: @accent_soft; color: @accent; }"
        "QListWidget::item:hover:!selected { background: @hover; }")


def _note(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    style.sheet(lab, "QLabel { color: @text2; }")
    return lab


def _title(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setFont(style.font(12, "bold"))
    return lab


def open_settings(parent: QWidget, page: str = "") -> SettingsDialog:
    """書櫃與閱讀器共用：打開設定視窗（非強制回應），「立即重新啟動」交給主視窗。"""
    dlg = SettingsDialog(parent.window(), page)
    host = parent.window()
    if hasattr(host, "restart"):
        dlg.restartRequested.connect(host.restart)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dlg.show()
    return dlg


class SettingsDialog(QDialog):
    restartRequested = Signal()

    def __init__(self, parent: QWidget | None = None, page: str = ""):
        super().__init__(parent)
        self.setWindowTitle(tr("設定"))
        self.resize(680, 500)
        self.proc: QProcess | None = None
        self.nav = QListWidget()
        self.nav.setFixedWidth(150)
        style.sheet(self.nav, _NAV)
        self.pages = QStackedWidget()
        self._keys: list[str] = []
        for key, label, build in (("look", tr("外觀"), self._page_look), ("language", tr("語言"), self._page_language),
                                  ("font", tr("字型"), self._page_font), ("python", tr("Python 套件"),
                                                                        self._page_python)):
            self.nav.addItem(QListWidgetItem(label))
            self.pages.addWidget(build())
            self._keys.append(key)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(self._keys.index(page) if page in self._keys else 0)
        body = QHBoxLayout()
        body.addWidget(self.nav)
        body.addWidget(self.pages, 1)
        close = QPushButton(tr("關閉"))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addLayout(body, 1)
        lay.addLayout(bottom)

    def show_page(self, key: str) -> None:
        self.nav.setCurrentRow(self._keys.index(key))

    # ---- 外觀 -------------------------------------------------------------
    def _page_look(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_title(tr("外觀")))
        self.theme_group = QButtonGroup(w)
        current = prefs.get("theme", "system")
        for key, label in (("system", tr("跟著 Windows")), ("light", tr("淺色")), ("dark", tr("深色"))):
            rb = QRadioButton(label)
            rb.setProperty("key", key)
            rb.setChecked(key == current)
            self.theme_group.addButton(rb)
            lay.addWidget(rb)
        self.theme_group.buttonToggled.connect(lambda b, on: on and self.set_theme(b.property("key")))
        lay.addWidget(_note(tr("深色時，計算紙、手寫計算板和便利貼的紙會換成不刺眼的米黃色；書頁本身的顏色在閱讀器的紙色選單改。")))
        lay.addStretch(1)
        return w

    def set_theme(self, key: str) -> None:
        prefs.set("theme", key)
        style.apply_preference()

    # ---- 語言 -------------------------------------------------------------
    def _page_language(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_title(tr("語言")))
        self.lang_box = QComboBox()
        for key, label in LANGUAGES.items():
            self.lang_box.addItem(label, key)
        saved = prefs.get("language", "zh_TW")
        self.lang_box.setCurrentIndex(max(0, self.lang_box.findData(saved)))
        self.lang_box.currentIndexChanged.connect(lambda _i: self.set_language(self.lang_box.currentData()))
        lay.addWidget(self.lang_box)
        self.lang_note = _note("")
        lay.addWidget(self.lang_note)
        self.btn_restart = QPushButton(tr("立即重新啟動"))
        self.btn_restart.clicked.connect(self._restart)
        row = QHBoxLayout()
        row.addWidget(self.btn_restart)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)
        self._lang_state()
        return w

    def _lang_state(self) -> None:
        pending = prefs.get("language", "zh_TW") != language()
        # 提示用「要換成」的那種語言寫，選了才看得懂
        self.lang_note.setText("Restart NoteX to switch the language." if pending and prefs.get("language") == "en"
                               else "重新啟動 NoteX 後換成繁體中文。" if pending
                               else tr("換語言後要重新啟動 NoteX。"))
        self.btn_restart.setVisible(pending)
        if pending:
            self.btn_restart.setText("Restart now" if prefs.get("language") == "en" else "立即重新啟動")

    def set_language(self, key: str) -> None:
        prefs.set("language", key)
        self._lang_state()

    def _restart(self) -> None:
        self.accept()
        self.restartRequested.emit()

    # ---- 字型 -------------------------------------------------------------
    def _page_font(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_title(tr("打字用的字型")))
        lay.addWidget(_note(tr("文字方塊和便利貼裡打的字用這個字型；公式不受影響。")))
        row = QHBoxLayout()
        self.font_box = QFontComboBox()
        self.font_default = QPushButton(tr("用預設字型"))
        row.addWidget(self.font_box, 1)
        row.addWidget(self.font_default)
        lay.addLayout(row)
        self.font_preview = QLabel(tr("範例：拉普拉斯轉換 Laplace transform 0123456789"))
        self.font_preview.setMinimumHeight(44)
        style.sheet(self.font_preview, "QLabel { background: @field; border: 1px solid @line; border-radius: 8px;"
                                       " padding: 6px 10px; color: @text; }")
        lay.addWidget(self.font_preview)
        family = prefs.get("typing_font", "")
        if family:
            self.font_box.setCurrentFont(QFont(family))
        self._preview_font(family)
        self.font_box.currentFontChanged.connect(lambda f: self.set_typing_font(f.family()))
        self.font_default.clicked.connect(lambda: self.set_typing_font(""))

        lay.addSpacing(10)
        lay.addWidget(_title(tr("匯入的字型")))
        self.font_list = QListWidget()
        self.font_list.setMaximumHeight(120)
        lay.addWidget(self.font_list)
        row = QHBoxLayout()
        add = QPushButton(tr("匯入字型檔…"))
        add.clicked.connect(self._import_fonts)
        self.btn_font_remove = QPushButton(tr("移除"))
        self.btn_font_remove.clicked.connect(self._remove_font)
        row.addWidget(add)
        row.addWidget(self.btn_font_remove)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(_note(tr("支援 .ttf、.otf、.ttc。字型會複製一份到 NoteX 自己的資料夾，不會安裝到 Windows。")))
        lay.addStretch(1)
        self._fill_fonts()
        return w

    def _preview_font(self, family: str) -> None:
        f = QFont(family) if family else style.font(10)
        f.setPointSizeF(13)
        self.font_preview.setFont(f)
        self.font_default.setEnabled(bool(family))

    def set_typing_font(self, family: str) -> None:
        style.set_typing_font(family)
        self._preview_font(family)

    def _fill_fonts(self) -> None:
        self.font_list.clear()
        for name in prefs.get("fonts", []):
            self.font_list.addItem(name)
        self.btn_font_remove.setEnabled(self.font_list.count() > 0)

    def _import_fonts(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, tr("匯入字型"), "", tr("字型檔 (*.ttf *.otf *.ttc)"))
        self.import_font_files([Path(f) for f in files])

    def import_font_files(self, files: list[Path]) -> None:
        added, bad = [], []
        for f in files:
            families = import_font(f)
            (added if families else bad).extend(families or [f.name])
        self._fill_fonts()
        if added:
            self.font_box.setCurrentFont(QFont(added[0]))  # 會觸發 set_typing_font
        if bad:
            QMessageBox.warning(self, tr("匯入字型"), tr("這些檔案不是能用的字型：{names}", names="、".join(bad)))

    def _remove_font(self) -> None:
        item = self.font_list.currentItem() or self.font_list.item(0)
        if item is None:
            return
        remove_font(item.text())
        self._fill_fonts()

    # ---- Python -----------------------------------------------------------
    def _page_python(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_title(tr("Python 套件")))
        lay.addWidget(_note(tr("計算紙會載入這個資料夾裡的套件。可以用 pip 安裝，也可以直接把 .py 檔或套件資料夾放進去。"
                               "改完按計算紙的「↻ 重啟」才會生效。")))
        row = QHBoxLayout()
        self.pkg_path = QLabel(str(prefs.packages_dir()))
        self.pkg_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        style.sheet(self.pkg_path, "QLabel { color: @text2; }")
        open_dir = QPushButton(tr("開啟資料夾"))
        open_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(prefs.packages_dir()))))
        row.addWidget(self.pkg_path, 1)
        row.addWidget(open_dir)
        lay.addLayout(row)
        self.pkg_list = QListWidget()
        self.pkg_list.setMaximumHeight(110)
        lay.addWidget(self.pkg_list)
        row = QHBoxLayout()
        self.btn_install = QPushButton(tr("安裝套件…"))
        self.btn_install.clicked.connect(self._ask_install)
        self.btn_pkg_remove = QPushButton(tr("移除"))
        self.btn_pkg_remove.clicked.connect(self._remove_package)
        row.addWidget(self.btn_install)
        row.addWidget(self.btn_pkg_remove)
        row.addStretch(1)
        lay.addLayout(row)
        self.pkg_log = QPlainTextEdit()
        self.pkg_log.setReadOnly(True)
        self.pkg_log.setMaximumHeight(70)
        self.pkg_log.setVisible(False)
        lay.addWidget(self.pkg_log)
        lay.addWidget(QLabel(tr("計算核心啟動時執行的程式碼：")))
        self.startup = QPlainTextEdit(prefs.get("startup_code", ""))
        self.startup.setPlaceholderText("import scipy.signal as sig")
        mono = QFont("Consolas")
        mono.setPointSizeF(10)
        self.startup.setFont(mono)
        self.startup.textChanged.connect(lambda: prefs.set("startup_code", self.startup.toPlainText()))
        lay.addWidget(self.startup, 1)
        self._fill_packages()
        return w

    def _fill_packages(self) -> None:
        self.pkg_list.clear()
        for name, version, dist in installed_packages():
            item = QListWidgetItem(f"{name}  {version}")
            item.setData(256, str(dist))
            self.pkg_list.addItem(item)
        for name in loose_items():
            item = QListWidgetItem(tr("{name}（自己放的）", name=name))
            item.setData(256, "")
            self.pkg_list.addItem(item)
        self.btn_pkg_remove.setEnabled(any(self.pkg_list.item(i).data(256) for i in range(self.pkg_list.count())))

    def _ask_install(self) -> None:
        name, ok = QInputDialog.getText(self, tr("安裝套件"), tr("套件名稱（可以一次寫好幾個，用空白隔開）："))
        if ok and name.strip():
            self.install(name.split())

    def install(self, names: list[str]) -> bool:
        """用 pip 裝到套件資料夾（背景執行，輸出顯示在下面）。找不到 Python 3.12 時說明怎麼做。"""
        if self.proc is not None:
            return False
        cmd = find_python()
        if cmd is None:
            QMessageBox.information(self, tr("安裝套件"), tr(
                "這台電腦找不到 Python 3.12，NoteX 沒辦法自己用 pip 安裝。\n"
                "可以到 python.org 安裝 Python 3.12，或把套件（.py 檔或資料夾）直接放進套件資料夾。"))
            return False
        self.pkg_log.setVisible(True)
        self.pkg_log.setPlainText(tr("正在安裝：{names}…", names=" ".join(names)) + "\n")
        self.btn_install.setEnabled(False)
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._pip_output)
        self.proc.finished.connect(self._pip_done)
        self.proc.start(cmd[0], [*cmd[1:], "-m", "pip", "install", "--target", str(prefs.packages_dir()),
                                 "--upgrade", "--disable-pip-version-check", "--no-input", *names])
        return True

    def _pip_output(self) -> None:
        text = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        self.pkg_log.appendPlainText(text.rstrip())

    def _pip_done(self, code: int, _status=None) -> None:
        self.pkg_log.appendPlainText(tr("安裝完成。按計算紙的「↻ 重啟」就能 import。") if code == 0
                                     else tr("安裝失敗（代碼 {code}），原因看上面的訊息。", code=code))
        self.proc = None
        self.btn_install.setEnabled(True)
        self._fill_packages()

    def _remove_package(self) -> None:
        item = self.pkg_list.currentItem()
        if item is None or not item.data(256):
            return
        uninstall(Path(item.data(256)))
        self._fill_packages()
