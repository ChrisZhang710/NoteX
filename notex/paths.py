"""應用程式會用到的路徑。

- 開發模式（python -m notex）與打包後（NoteX.exe）都走這裡，其他模組不要自己拼路徑。
- 書庫資料夾由使用者決定，預設在「文件\\NoteX 書櫃」；設定檔與快取放在 %LOCALAPPDATA%\\NoteX。
- 環境變數 NOTEX_DATA_DIR 可覆寫書庫位置（測試與開發用）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_NAME


def is_frozen() -> bool:
    """是否為 PyInstaller 打包後的 EXE。"""
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """程式附帶的唯讀資源（材質圖、字型等）所在位置。"""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent / "resources"


def models_dir() -> Path:
    """內建的離線模型（models\\pix2text-mfr 等）。開發時由 tools\\fetch_models.py 下載到專案根目錄的 models\\。"""
    if is_frozen():
        return resource_dir() / "models"
    return Path(__file__).resolve().parent.parent / "models"


def local_app_dir() -> Path:
    """設定、快取、kernel spec 等機器本地資料。Windows：%LOCALAPPDATA%\\NoteX；Linux：~/.local/share/NoteX（XDG）。"""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_library_dir() -> Path:
    """書庫（library.db 與 books/）預設位置。"""
    override = os.environ.get("NOTEX_DATA_DIR")
    if override:
        path = Path(override)
    else:
        path = Path.home() / "Documents" / f"{APP_NAME} 書櫃"
    path.mkdir(parents=True, exist_ok=True)
    return path


def self_command() -> list[str]:
    """啟動「自己」的命令列前段：用來開計算核心等子行程。

    開發模式：[python, -m, notex]；打包後：[NoteX.exe]。
    """
    if is_frozen():
        return [sys.executable]
    return [sys.executable, "-m", "notex"]
