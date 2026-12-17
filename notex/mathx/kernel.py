"""Python 計算核心：在獨立行程跑 ipykernel，透過 Jupyter 協定溝通。

為什麼用獨立行程：使用者寫出無窮迴圈或超大計算時，介面不會卡住，
而且可以「中斷」（保留變數）或「重啟」（清空變數）。

KernelSession 是不依賴 Qt 的同步介面（方便測試）；
計算紙介面會在背景執行緒呼叫它，再用 Qt signal 把結果丟回畫面（M4 實作）。

結果格式 ExecResult.outputs 是依序的輸出清單，每項是 dict：
    {"type": "stream", "name": "stdout"|"stderr", "text": str}
    {"type": "result" | "display", "data": {mime: value}}   # mime 例："text/latex"、"text/plain"、"image/png"(base64)
    {"type": "error", "ename": str, "evalue": str, "traceback": [str]}
"""

from __future__ import annotations

import json
import queue
import time
from dataclasses import dataclass, field
from pathlib import Path

from jupyter_client.kernelspec import KernelSpecManager
from jupyter_client.manager import KernelManager

from ..paths import local_app_dir, self_command

KERNEL_NAME = "notex-python"

# 每次核心啟動（含重啟）後自動執行：常用套件與符號先準備好。
BOOTSTRAP = """
from sympy import *
import numpy as np
import math
import matplotlib.pyplot as plt
x, y, z, t, s, n, k = symbols('x y z t s n k')
init_printing(use_latex='mathjax')
try:
    import pint
    ureg = pint.UnitRegistry()
    Q_ = ureg.Quantity
except Exception:
    pass
"""


@dataclass
class ExecResult:
    status: str  # "ok" | "error" | "aborted" | "timeout"
    outputs: list[dict] = field(default_factory=list)
    execution_count: int | None = None
    elapsed: float = 0.0

    def text(self) -> str:
        """方便測試與除錯：把所有文字輸出接起來。"""
        parts = []
        for o in self.outputs:
            if o["type"] == "stream":
                parts.append(o["text"])
            elif o["type"] in ("result", "display"):
                parts.append(o["data"].get("text/plain", ""))
            elif o["type"] == "error":
                parts.append(f"{o['ename']}: {o['evalue']}")
        return "".join(parts)

    def first(self, mime: str) -> str | None:
        for o in self.outputs:
            if o["type"] in ("result", "display") and mime in o["data"]:
                return o["data"][mime]
        return None


def _write_kernel_spec() -> Path:
    """在 %LOCALAPPDATA%\\NoteX\\kernels\\notex-python\\kernel.json 寫入啟動命令。"""
    spec_dir = local_app_dir() / "kernels" / KERNEL_NAME
    spec_dir.mkdir(parents=True, exist_ok=True)
    spec = {
        "argv": [*self_command(), "--kernel", "-f", "{connection_file}"],
        "display_name": "NoteX Python",
        "language": "python",
        "interrupt_mode": "signal",
    }
    (spec_dir / "kernel.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    return spec_dir.parent


class KernelSession:
    def __init__(self, bootstrap: str = BOOTSTRAP):
        self.bootstrap = bootstrap
        self.km: KernelManager | None = None
        self.kc = None

    # ---- 生命週期 -------------------------------------------------------
    def start(self, timeout: float = 60.0) -> float:
        """啟動核心並執行 bootstrap，回傳花費秒數。"""
        t0 = time.perf_counter()
        ksm = KernelSpecManager(kernel_dirs=[str(_write_kernel_spec())])
        self.km = KernelManager(kernel_name=KERNEL_NAME, kernel_spec_manager=ksm)
        self.km.start_kernel()
        self._connect(timeout)
        return time.perf_counter() - t0

    def _connect(self, timeout: float) -> None:
        self.kc = self.km.client()
        self.kc.start_channels()
        self.kc.wait_for_ready(timeout=timeout)
        if self.bootstrap:
            res = self.execute(self.bootstrap, timeout=timeout)
            if res.status != "ok":
                raise RuntimeError(f"核心初始化失敗：{res.text()}")

    def interrupt(self) -> None:
        """中斷目前執行（變數保留），等同 Jupyter 的 ■。"""
        if self.km is not None:
            self.km.interrupt_kernel()

    def restart(self, timeout: float = 60.0) -> None:
        """重啟核心（變數清空），再跑一次 bootstrap。"""
        if self.kc is not None:
            self.kc.stop_channels()
        self.km.restart_kernel(now=True)
        self._connect(timeout)

    def shutdown(self) -> None:
        if self.kc is not None:
            self.kc.stop_channels()
            self.kc = None
        if self.km is not None:
            self.km.shutdown_kernel(now=True)
            self.km = None

    def is_alive(self) -> bool:
        return bool(self.km and self.km.is_alive())

    # ---- 執行 -----------------------------------------------------------
    def execute(self, code: str, timeout: float | None = None) -> ExecResult:
        """同步執行一段程式碼。timeout=None 表示一直等到核心回到 idle。"""
        t0 = time.perf_counter()
        msg_id = self.kc.execute(code, store_history=True)
        result = ExecResult(status="ok")
        deadline = None if timeout is None else t0 + timeout
        while True:
            wait = 0.5 if deadline is None else max(0.0, min(0.5, deadline - time.perf_counter()))
            try:
                msg = self.kc.get_iopub_msg(timeout=wait)
            except queue.Empty:
                if deadline is not None and time.perf_counter() >= deadline:
                    result.status = "timeout"
                    break
                if not self.is_alive():
                    result.status = "error"
                    result.outputs.append({"type": "error", "ename": "KernelDied", "evalue": "計算核心意外結束", "traceback": []})
                    break
                continue
            if msg["parent_header"].get("msg_id") != msg_id:
                continue
            kind, content = msg["msg_type"], msg["content"]
            if kind == "stream":
                result.outputs.append({"type": "stream", "name": content["name"], "text": content["text"]})
            elif kind == "execute_result":
                result.outputs.append({"type": "result", "data": content["data"]})
                result.execution_count = content.get("execution_count")
            elif kind == "display_data":
                result.outputs.append({"type": "display", "data": content["data"]})
            elif kind == "error":
                result.status = "error"
                result.outputs.append({"type": "error", "ename": content["ename"], "evalue": content["evalue"],
                                       "traceback": content["traceback"]})
            elif kind == "status" and content["execution_state"] == "idle":
                break
        result.elapsed = time.perf_counter() - t0
        return result
