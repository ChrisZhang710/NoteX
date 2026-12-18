"""計算核心子行程的進入點。

NoteX 用「同一支程式加 --kernel 參數」來啟動 ipykernel：
    開發模式：python -m notex --kernel -f <connection_file>
    打包之後：NoteX.exe --kernel -f <connection_file>
這樣打包後不需要另外附一個 python.exe（PyInstaller 打包後沒有獨立的直譯器可用）。
"""

from __future__ import annotations

import os
import sys


def _usable(stream) -> bool:
    if stream is None:
        return False
    try:
        stream.flush()
        stream.fileno()
        return True
    except (OSError, ValueError, AttributeError):
        return False


def ensure_std_streams() -> None:
    """沒有可用的 stdout／stderr／stdin 時換成 os.devnull。

    陷阱：打包後的 NoteX.exe 是視窗程式，從開始功能表或雙擊開啟時沒有標準輸出入；
    它再啟動的 --kernel 子行程拿到的是無效的 handle，ipykernel 一 flush 就 OSError [Errno 22]，
    核心直接死掉（「Kernel died before replying to kernel_info」）。從終端機開不會發生，所以自檢要用 Start-Process 測。
    """
    for name, mode in (("stdin", "r"), ("stdout", "w"), ("stderr", "w")):
        if not _usable(getattr(sys, name)):
            replacement = open(os.devnull, mode, encoding="utf-8")  # noqa: SIM115 - 整個行程都要用
            setattr(sys, name, replacement)
            setattr(sys, f"__{name}__", replacement)


def run_kernel() -> None:
    ensure_std_streams()
    argv = [a for a in sys.argv[1:] if a != "--kernel"]
    # 圖表以 PNG 送回介面顯示，不開視窗。
    os.environ.setdefault("MPLBACKEND", "module://matplotlib_inline.backend_inline")
    from ipykernel.kernelapp import IPKernelApp

    IPKernelApp.launch_instance(argv=argv)
