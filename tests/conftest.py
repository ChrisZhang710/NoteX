import os
import sys
from pathlib import Path

# 測試不開視窗；需要真的畫面的量測放在 spikes/。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def pytest_configure(config):
    """整個測試共用一個 QApplication。

    陷阱：如果某個測試先建立了 QCoreApplication（沒有 GUI），之後的測試再建立 QWidget，
    Qt 會直接讓整個 Python 行程結束（pytest 連摘要都印不出來）。所以一開始就建 QApplication，
    之後 QCoreApplication.instance() 拿到的都是它。
    """
    from PySide6.QtWidgets import QApplication

    config._notex_qapp = QApplication.instance() or QApplication([])
