import os
import sys
from pathlib import Path

# 測試不開視窗；需要真的畫面的量測放在 spikes/。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
