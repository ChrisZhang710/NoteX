"""NoteX 進入點。

    python -m notex              開啟程式
    python -m notex --selftest   不開視窗，跑一輪核心功能檢查（打包後也能用，見 notex/selftest.py）
    python -m notex --kernel ... 計算核心子行程（由 notex.mathx.kernel 自動呼叫，使用者不會直接用）
"""

from __future__ import annotations

import multiprocessing
import sys


def _ensure_stdio() -> None:
    """打包成視窗程式（無主控台）時 sys.stdout / sys.stderr 是 None，
    任何 print 或 ipykernel 的記錄都會直接崩潰，所以導向 devnull。"""
    import os

    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def main() -> int:
    # 打包後的 EXE 用 multiprocessing 開渲染行程時必須先呼叫這行。
    multiprocessing.freeze_support()
    _ensure_stdio()

    if "--kernel" in sys.argv:
        from .mathx.kernel_entry import run_kernel

        run_kernel()
        return 0

    if "--selftest" in sys.argv:
        from .selftest import run_selftest

        return run_selftest()

    from .app import run

    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
