"""設定視窗：外觀（淺色／深色）、語言、打字字型、Python 套件。

從書櫃上方的「⚙ 設定」和閱讀器右鍵選單最下面打開。設定存在 prefs.json（這台電腦），不跟書庫走。

- 外觀：跟著 Windows／淺色／深色，馬上套用。
- 語言：繁體中文／English，存起來，重新啟動後生效（已經建好的按鈕不會自己換字）；可以按「立即重新啟動」。
- 翻譯：選字翻譯的語言組合（英→繁中、日→繁中…，排順序、加、刪；translate.pairs），
  並檢查 Windows 有沒有這些語言的文字辨識（框選圖片要用）；沒有就說怎麼裝、可以開 Windows 的語言設定（D41）。
- 字型：匯入 .ttf／.otf／.ttc（複製到 %LOCALAPPDATA%\\NoteX\\fonts，每次啟動時註冊），
  選文字方塊與便利貼用的「打字字型」。
- Python：計算紙與手寫計算用的核心會把「套件資料夾」加進 sys.path（放在內建套件後面，不會蓋掉內建的
  numpy／sympy）。可以用電腦上的 Python 3.12 的 pip 裝套件進去，或直接把 .py 檔／套件資料夾放進去；
  還有「啟動時執行的程式碼」（例如 import scipy.signal as sig）。改完要按計算紙的「↻ 重啟」才生效。
"""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFontComboBox, QHBoxLayout,
                               QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QRadioButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, AUTHOR, CONTACT, __version__, inkocr, ocr, prefs, translate
from ..i18n import LANGUAGES, language, tr
from ..guide import guide_path
from ..paths import is_frozen
from . import ink_index, style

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
    tries = [["py", "-3.12"]] if os.name == "nt" else [[p] for p in ("python3.12", "python3") if shutil.which(p)]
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
    _ocrChecked = Signal(object, str)   # 能辨識的語言（list，失敗是 None）, 錯誤訊息
    _inkChecked = Signal(object)        # 手寫辨識器名稱（list）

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
        self.ocr_available: list[str] | None = None
        self._ocrChecked.connect(self._ocr_state, Qt.ConnectionType.QueuedConnection)
        self._inkChecked.connect(self._ink_state, Qt.ConnectionType.QueuedConnection)
        for key, label, build in (("look", tr("外觀"), self._page_look), ("language", tr("語言"), self._page_language),
                                  ("translate", tr("翻譯"), self._page_translate),
                                  ("font", tr("字型"), self._page_font), ("python", tr("Python 套件"),
                                                                        self._page_python),
                                  ("experimental", tr("前瞻功能"), self._page_experimental)):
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
        # 使用說明：說明書是一本書，交給主視窗打開（書櫃上沒有就重新匯入）
        self.btn_guide = QPushButton(tr("使用說明"))
        self.btn_guide.setToolTip(tr("打開 NoteX 的使用說明（它也是一本書，可以直接在上面練習）"))
        self.btn_guide.setVisible(hasattr(parent, "open_guide") and guide_path() is not None)
        self.btn_guide.clicked.connect(self._open_guide)
        bottom = QHBoxLayout()
        bottom.addWidget(self._about(), 1)
        bottom.addWidget(self.btn_guide)
        bottom.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addLayout(body, 1)
        lay.addLayout(bottom)

    def _open_guide(self) -> None:
        host = self.parent()
        self.accept()
        host.open_guide()

    def _about(self) -> QLabel:
        """最下面的軟體資訊：版本、製作人、問題回報信箱（點了開郵件程式）。"""
        link = style.c("accent").name()
        label = QLabel(
            f"{html.escape(APP_NAME)} {html.escape(__version__)}　·　"
            f"{html.escape(tr('製作人：{name}', name=AUTHOR))}　·　{html.escape(tr('問題或 BUG 請聯絡：'))}"
            f'<a href="mailto:{CONTACT}" style="color: {link}; text-decoration: none;">{CONTACT}</a>')
        label.setObjectName("about")
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        label.setOpenExternalLinks(True)
        label.setWordWrap(True)
        label.setToolTip(tr("點信箱會打開郵件程式；回報 BUG 時附上版本 {version} 與發生的步驟", version=__version__))
        style.sheet(label, "QLabel { color: @text2; }")
        return label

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

    # ---- 翻譯 -------------------------------------------------------------
    def _page_translate(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_title(tr("翻譯語言")))
        lay.addWidget(_note(tr("選字翻譯小窗的選單會列出這些組合。放開滑鼠時，看選到的字是哪種文字，自動用第一個合適的組合；"
                               "也可以在小窗裡手動換。")))
        self.pair_list = QListWidget()
        self.pair_list.setMaximumHeight(120)
        lay.addWidget(self.pair_list)
        row = QHBoxLayout()
        self.btn_pair_up = QPushButton(tr("上移"))
        self.btn_pair_up.clicked.connect(lambda: self.move_pair(-1))
        self.btn_pair_down = QPushButton(tr("下移"))
        self.btn_pair_down.clicked.connect(lambda: self.move_pair(1))
        self.btn_pair_remove = QPushButton(tr("移除"))
        self.btn_pair_remove.clicked.connect(self.remove_pair)
        for b in (self.btn_pair_up, self.btn_pair_down, self.btn_pair_remove):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.src_box = QComboBox()
        self.tgt_box = QComboBox()
        for code in ["auto", *translate.LANGUAGES]:
            self.src_box.addItem(translate.language_name(code), code)
        for code in translate.LANGUAGES:
            self.tgt_box.addItem(translate.language_name(code), code)
        self.src_box.setCurrentIndex(self.src_box.findData("ja"))
        self.tgt_box.setCurrentIndex(self.tgt_box.findData("zh-TW"))
        self.btn_pair_add = QPushButton(tr("加入"))
        self.btn_pair_add.clicked.connect(lambda: self.add_pair(self.src_box.currentData(), self.tgt_box.currentData()))
        row.addWidget(self.src_box, 1)
        row.addWidget(QLabel("→"))
        row.addWidget(self.tgt_box, 1)
        row.addWidget(self.btn_pair_add)
        lay.addLayout(row)
        self.pair_warn = QLabel()
        self.pair_warn.setWordWrap(True)
        style.sheet(self.pair_warn, "QLabel { color: @danger; }")
        self.pair_warn.hide()
        lay.addWidget(self.pair_warn)

        lay.addSpacing(8)
        lay.addWidget(_title(tr("圖片文字辨識（框選用）")))
        lay.addWidget(_note(tr("框選圖片、圖表時用 Windows 內建的文字辨識，Windows 裝了哪些語言就認得哪些。"
                               "選 PDF 裡的文字翻譯不受影響。")))
        self.ocr_status = QLabel(tr("檢查中…"))
        self.ocr_status.setWordWrap(True)
        lay.addWidget(self.ocr_status)
        self.ocr_help = _note("")
        self.ocr_help.hide()
        lay.addWidget(self.ocr_help)
        self.ocr_cmd = QLabel()
        self.ocr_cmd.setWordWrap(True)
        self.ocr_cmd.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        mono = QFont("Consolas")
        mono.setPointSizeF(9)
        self.ocr_cmd.setFont(mono)
        self.ocr_cmd.hide()
        lay.addWidget(self.ocr_cmd)
        row = QHBoxLayout()
        self.btn_ocr_settings = QPushButton(tr("開啟 Windows 語言設定"))
        self.btn_ocr_settings.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("ms-settings:regionlanguage")))
        self.btn_ocr_recheck = QPushButton(tr("重新檢查"))
        self.btn_ocr_recheck.clicked.connect(lambda: self.check_ocr(refresh=True))
        row.addWidget(self.btn_ocr_settings)
        row.addWidget(self.btn_ocr_recheck)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)
        self._fill_pairs()
        self.check_ocr()
        return w

    def _fill_pairs(self, select: int | None = None) -> None:
        self.pair_list.clear()
        for pair in translate.pairs():
            self.pair_list.addItem(translate.pair_label(pair))
        if select is not None and self.pair_list.count():
            self.pair_list.setCurrentRow(max(0, min(select, self.pair_list.count() - 1)))

    def add_pair(self, src: str, tgt: str) -> bool:
        items = translate.pairs()
        if src == tgt:
            self._warn(tr("來源和目標是同一種語言"))
            return False
        if (src, tgt) in items:
            self._warn(tr("這個組合已經在清單裡了"))
            self.pair_list.setCurrentRow(items.index((src, tgt)))
            return False
        items.append((src, tgt))
        translate.set_pairs(items)
        self._fill_pairs(len(items) - 1)
        self.pair_warn.hide()
        if self.ocr_available is not None:
            lacking = ocr.missing([src, tgt], self.ocr_available)
            if lacking:
                self._warn(tr("已加入。不過這台 Windows 沒有{langs}的文字辨識：選 PDF 文字翻譯沒問題，框選圖片時認不出{langs}。"
                              "安裝方法在下面。", langs=translate.names(lacking)))
            self._ocr_state(self.ocr_available, "")
        return True

    def remove_pair(self) -> None:
        row = self.pair_list.currentRow()
        items = translate.pairs()
        if not 0 <= row < len(items):
            return
        if len(items) == 1:
            self._warn(tr("至少要留一個組合"))
            return
        del items[row]
        translate.set_pairs(items)
        self._fill_pairs(row)
        if self.ocr_available is not None:
            self._ocr_state(self.ocr_available, "")

    def move_pair(self, step: int) -> None:
        row = self.pair_list.currentRow()
        items = translate.pairs()
        new = row + step
        if not (0 <= row < len(items) and 0 <= new < len(items)):
            return
        items[row], items[new] = items[new], items[row]
        translate.set_pairs(items)
        self._fill_pairs(new)

    def _warn(self, text: str) -> None:
        self.pair_warn.setText("⚠ " + text)
        self.pair_warn.show()

    def check_ocr(self, refresh: bool = False) -> None:
        """在背景問 Windows 能辨識哪些語言（要跑 PowerShell，約半秒）。"""
        if not ocr.SUPPORTED:
            self.ocr_status.setText(ocr.unsupported_message())
            return
        self.ocr_status.setText(tr("檢查中…"))

        def work() -> None:
            try:
                found, msg = ocr.available_languages(refresh=refresh), ""
            except ocr.OcrError as exc:
                found, msg = None, str(exc)
            try:
                self._ocrChecked.emit(found, msg)
            except RuntimeError:
                pass   # 設定視窗已經關掉
        threading.Thread(target=work, daemon=True).start()

    def _ocr_state(self, available, msg: str) -> None:
        self.ocr_available = available
        if available is None:
            self.ocr_status.setText(tr("沒辦法檢查：{reason}", reason=msg))
            return
        codes = translate.pair_languages()
        lacking = ocr.missing(codes, available)
        lines = [("✓ " if c not in lacking else "✗ ") + translate.language_name(c) +
                 ("" if c not in lacking else tr("：沒有文字辨識，框選圖片時認不出來")) for c in codes]
        self.ocr_status.setText("\n".join(lines))
        self.ocr_help.setVisible(bool(lacking))
        self.ocr_cmd.setVisible(bool(lacking))
        if lacking:
            names = translate.names(lacking)
            self.ocr_help.setText(tr("安裝方法：按「開啟 Windows 語言設定」→「新增語言」加入{langs}（語言選項裡要有「光學字元辨識」），"
                                     "裝好後按「重新檢查」。也可以用系統管理員身分開 PowerShell，執行下面的指令：",
                                     langs=names))
            self.ocr_cmd.setText("\n".join(f"Add-WindowsCapability -Online -Name Language.OCR~~~"
                                            f"{ocr.CAPABILITY.get(c, c)}~0.0.1.0" for c in lacking))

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
    # ---- 前瞻功能 ------------------------------------------------------------
    def _page_experimental(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_title(tr("前瞻功能")))
        lay.addWidget(_note(tr("還在試驗中的功能：可能不夠準，或會多用一些電腦資源。想試再打開，隨時可以關掉。")))
        lay.addSpacing(8)
        self.chk_handwriting = QCheckBox(tr("搜尋手寫（背景把手寫認成文字）"))
        self.chk_handwriting.setChecked(ink_index.enabled())
        self.chk_handwriting.toggled.connect(self.set_handwriting)
        lay.addWidget(self.chk_handwriting)
        lay.addWidget(_note(tr("打開後，鋼筆寫的字會在背景用 Windows 內建的手寫辨識認成文字，在此頁搜尋（Ctrl+F）和"
                               "整本書搜尋都找得到手寫。之前寫的字也會補認。")))
        lay.addWidget(_note(tr("限制：潦草或很小的字可能認不到或認錯；只畫一個方框會被當成圖。開書時和寫完字停一下後，"
                               "會在背景多跑一下辨識（每次約 1 秒）。")))
        self.ink_status = QLabel()
        self.ink_status.setWordWrap(True)
        self.btn_ink_settings = QPushButton(tr("開啟 Windows 語言設定"))
        self.btn_ink_settings.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("ms-settings:regionlanguage")))
        row = QHBoxLayout()
        row.addWidget(self.btn_ink_settings)
        row.addStretch(1)
        lay.addSpacing(6)
        lay.addWidget(self.ink_status)
        lay.addLayout(row)
        self.ink_status.hide()
        self.btn_ink_settings.hide()
        if self.chk_handwriting.isChecked():
            self.check_handwriting()
        lay.addStretch(1)
        return w

    def set_handwriting(self, on: bool) -> None:
        ink_index.set_enabled(on)
        if on:
            self.check_handwriting()
        else:
            self.ink_status.hide()
            self.btn_ink_settings.hide()

    def check_handwriting(self) -> None:
        """在背景問 Windows 裝了哪些手寫辨識（要跑 PowerShell，約半秒）。"""
        self.ink_status.setText(tr("檢查這台電腦的手寫辨識…"))
        style.sheet(self.ink_status, "QLabel { color: @text2; }")
        self.ink_status.show()

        def work() -> None:
            names = inkocr.recognizers()
            try:
                self._inkChecked.emit(names)
            except RuntimeError:
                pass   # 設定視窗已經關掉
        threading.Thread(target=work, daemon=True).start()

    def _ink_state(self, names) -> None:
        if not self.chk_handwriting.isChecked():
            return
        if names:
            self.ink_status.setText(tr("✓ 這台電腦的手寫辨識：{names}", names="、".join(names)))
            style.sheet(self.ink_status, "QLabel { color: @text2; }")
            self.btn_ink_settings.hide()
        elif not inkocr.SUPPORTED:
            self.ink_status.setText("✗ " + inkocr.missing_message())
            style.sheet(self.ink_status, "QLabel { color: @danger; }")
            self.btn_ink_settings.hide()
        else:
            self.ink_status.setText(tr("✗ 這台電腦沒有手寫辨識，認不到字。請到 Windows 設定 → 時間與語言 → 語言，"
                                       "在中文或英文的「語言選項」裡加入「手寫」。"))
            style.sheet(self.ink_status, "QLabel { color: @danger; }")
            self.btn_ink_settings.show()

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
