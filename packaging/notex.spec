# PyInstaller 設定：產出 dist\NoteX\NoteX.exe（onedir，啟動比 onefile 快）。
# 建置：.venv\Scripts\pyinstaller packaging\notex.spec --noconfirm
# 驗證：dist\NoteX\NoteX.exe --selftest   （結果寫到 %LOCALAPPDATA%\NoteX\selftest.json）
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent

datas, binaries, hiddenimports = [], [], []
# 這些套件有資料檔（字型、單位定義）或動態 import，要整包收進來。
for pkg in ["ziamath", "ziafont", "latex2mathml", "pint", "ipykernel", "matplotlib_inline",
            "jupyter_client", "jupyter_core", "zmq", "comm"]:
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
hiddenimports += ["notex.mathx.kernel_entry", "notex.selftest", "notex.app"]

# 計算紙的套件：主程式本身沒有 import 它們（只在計算核心裡由使用者的程式碼用到），
# PyInstaller 分析不到，必須明確收進來，否則核心會 ModuleNotFoundError。測試模組不收。
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

_no_tests = lambda name: ".tests" not in name and ".testing" not in name and ".benchmarks" not in name
for pkg in ["sympy", "mpmath", "numpy", "scipy", "matplotlib", "pint"]:
    hiddenimports += collect_submodules(pkg, filter=_no_tests)
    datas += collect_data_files(pkg)
# 使用者在計算紙裡常 import 的標準函式庫（打包只會收程式有用到的）。
hiddenimports += ["cmath", "fractions", "decimal", "statistics", "random", "itertools", "functools",
                  "collections", "datetime", "json", "re", "csv", "string", "textwrap", "pprint",
                  "dataclasses", "typing", "time", "timeit", "heapq", "bisect", "operator", "copy"]

# 用不到的大型 Qt 模組，排除可省下數百 MB。
excludes = [
    "tkinter", "debugpy", "zmq.green",  # 除錯器與 gevent 版 zmq 用不到
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.Qt3DCore", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtBluetooth", "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
]

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],  # 不能直接用 notex/__main__.py，見 launch.py
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NoteX",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="NoteX")
