import os
import sys
import tempfile
from pathlib import Path

import pytest

# 測試不開視窗；需要真的畫面的量測放在 spikes/。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# 偏好設定（主題、語言、字型、Python 套件）寫到暫存資料夾，不要動到使用者真正的 %LOCALAPPDATA%\NoteX\prefs.json
os.environ["NOTEX_PREFS"] = str(Path(tempfile.mkdtemp(prefix="notex-prefs-")) / "prefs.json")
os.environ.pop("NOTEX_LANG", None)


def pytest_configure(config):
    """整個測試共用一個 QApplication。

    陷阱：如果某個測試先建立了 QCoreApplication（沒有 GUI），之後的測試再建立 QWidget，
    Qt 會直接讓整個 Python 行程結束（pytest 連摘要都印不出來）。所以一開始就建 QApplication，
    之後 QCoreApplication.instance() 拿到的都是它。
    """
    from PySide6.QtWidgets import QApplication

    config._notex_qapp = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _no_ink_index(monkeypatch):
    """手寫索引會在背景跑 PowerShell 認手寫：測試裡預設關掉，要測的測試自己打開並換掉辨識。"""
    from notex.ui import ink_index

    monkeypatch.setattr(ink_index, "ENABLED", False)


@pytest.fixture(autouse=True)
def _no_blocking_dialogs(monkeypatch):
    """測試裡沒有人會按按鈕：意外打開的對話框要馬上失敗，而不是讓整個測試永遠卡住。"""
    from PySide6.QtWidgets import QDialog, QMenu

    def refuse(self, *args):
        raise AssertionError(f"測試中打開了等人操作的視窗：{type(self).__name__}「{self.windowTitle()}」")

    monkeypatch.setattr(QDialog, "exec", refuse)
    monkeypatch.setattr(QMenu, "exec", refuse)
