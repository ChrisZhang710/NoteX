"""計算核心子行程的進入點。

NoteX 用「同一支程式加 --kernel 參數」來啟動 ipykernel：
    開發模式：python -m notex --kernel -f <connection_file>
    打包之後：NoteX.exe --kernel -f <connection_file>
這樣打包後不需要另外附一個 python.exe（PyInstaller 打包後沒有獨立的直譯器可用）。
"""

from __future__ import annotations

import os
import sys


def run_kernel() -> None:
    argv = [a for a in sys.argv[1:] if a != "--kernel"]
    # 圖表以 PNG 送回介面顯示，不開視窗。
    os.environ.setdefault("MPLBACKEND", "module://matplotlib_inline.backend_inline")
    from ipykernel.kernelapp import IPKernelApp

    IPKernelApp.launch_instance(argv=argv)
