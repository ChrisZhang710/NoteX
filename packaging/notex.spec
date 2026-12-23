# PyInstaller 設定：產出 dist\NoteX\NoteX.exe（onedir，啟動比 onefile 快）。
# 建置：.venv\Scripts\pyinstaller packaging\notex.spec --noconfirm
# 驗證：dist\NoteX\NoteX.exe --selftest   （結果寫到 %LOCALAPPDATA%\NoteX\selftest.json）
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent

datas, binaries, hiddenimports = [], [], []
# 這些套件有資料檔（字型、單位定義）或動態 import，要整包收進來。
for pkg in ["ziamath", "ziafont", "latex2mathml", "pint", "ipykernel", "matplotlib_inline",
            "jupyter_client", "jupyter_core", "zmq", "comm"]:
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
hiddenimports += ["notex.mathx.kernel_entry", "notex.selftest", "notex.app",
                  "notex.mathx.hw_compute", "notex.mathx.logic",
                  "notex.mathx.solver", "notex.mathx.reading", "notex.mathx.ode",
                  "notex.mathx.formula_ocr"]  # hw_compute／logic 只在計算核心裡以字串 import

# M6 離線公式辨識：onnxruntime 的 DLL 與內建模型（models\ 不進 git，先跑 tools\fetch_models.py）。
d, b, h = collect_all("onnxruntime")
datas += d
binaries += b
hiddenimports += h
# 只打包一個：和 formula_ocr.MODEL_NAMES 同順序，第一個有的（自己微調的 notex-mfr 優先，見 D36）
MODEL = next((ROOT / "models" / n for n in ("notex-mfr", "pix2text-mfr-1.5", "pix2text-mfr")
              if (ROOT / "models" / n / "encoder_model.onnx").exists()), None)
if MODEL is None:
    raise SystemExit("找不到公式辨識模型：先執行 .venv\\Scripts\\python tools\\fetch_models.py")
print(f"打包公式辨識模型：{MODEL.name}")
datas += [(str(f), f"models/{MODEL.name}") for f in MODEL.iterdir()
          if f.is_file() and f.name in ("config.json", "tokenizer.json", "encoder_model.onnx", "decoder_model.onnx")]
# 介面素材（照片材質、圖示）：開發時在 notex\resources\，打包後在 _MEIPASS 底下同名資料夾（paths.resource_dir）
RES = ROOT / "notex" / "resources"
datas += [(str(f), str(f.parent.relative_to(RES))) for f in RES.rglob("*") if f.is_file() and f.suffix != ".md"]

# 內建 AI（Claude／Gemini／Llama）：金鑰存在 Windows 認證管理員，keyring 用 entry point 找後端，要連 metadata 一起收。
hiddenimports += collect_submodules("keyring") + collect_submodules("google.genai") + ["anthropic", "ollama"]
datas += copy_metadata("keyring")
import sys  # noqa: E402
if sys.platform != "win32":   # Linux：金鑰存在 Secret Service（GNOME 鑰匙圈、KWallet），keyring 用 secretstorage 連
    hiddenimports += collect_submodules("secretstorage") + collect_submodules("jeepney")

# 計算紙的套件：主程式本身沒有 import 它們（只在計算核心裡由使用者的程式碼用到），
# PyInstaller 分析不到，必須明確收進來，否則核心會 ModuleNotFoundError。測試模組不收。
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
    "tokenizers", "torch", "transformers",  # 公式辨識自己解碼，不需要這些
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
    icon=str(ROOT / "notex" / "resources" / "notex.ico"),  # tools\build_icon.py 產生
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="NoteX")
