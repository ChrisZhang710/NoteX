"""Python 計算核心：在獨立行程跑 ipykernel，透過 Jupyter 協定溝通。

為什麼用獨立行程：使用者寫出無窮迴圈或超大計算時，介面不會卡住，
而且可以「中斷」（保留變數）或「重啟」（清空變數）。

KernelSession 是不依賴 Qt 的同步介面（方便測試）；
計算紙介面在背景執行緒呼叫它，再用 Qt signal 把結果丟回畫面（mathx/worker.py）。

結果格式 ExecResult.outputs 是依序的輸出清單，每項是 dict：
    {"type": "stream", "name": "stdout"|"stderr", "text": str}
    {"type": "result" | "display", "data": {mime: value}}   # mime 例："text/latex"、"text/plain"、"image/png"(base64)
    {"type": "error", "ename": str, "evalue": str, "traceback": [str]}
"""

from __future__ import annotations

import json
import queue
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from jupyter_client.kernelspec import KernelSpecManager
from jupyter_client.manager import KernelManager

from ..i18n import tr
from ..paths import is_frozen, local_app_dir, self_command

KERNEL_NAME = "notex-python"
MAX_STREAM_CHARS = 200_000  # 一格最多保留多少文字輸出（無窮迴圈裡 print 會把記憶體吃光）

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
        self.startup_error = ""

    # ---- 生命週期 -------------------------------------------------------
    def start(self, timeout: float = 60.0) -> float:
        """啟動核心並執行 bootstrap，回傳花費秒數。"""
        t0 = time.perf_counter()
        ksm = KernelSpecManager(kernel_dirs=[str(_write_kernel_spec())])
        self.km = KernelManager(kernel_name=KERNEL_NAME, kernel_spec_manager=ksm)
        # 打包後（視窗程式）自己沒有標準輸出入，要明確給子行程有效的 handle，見 kernel_entry.ensure_std_streams。
        # 開發時保留繼承，核心的錯誤訊息才看得到。
        quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        self.km.start_kernel(**(quiet if is_frozen() else {}))
        self._connect(timeout)
        return time.perf_counter() - t0

    def _connect(self, timeout: float) -> None:
        self.kc = self.km.client()
        self.kc.start_channels()
        self.kc.wait_for_ready(timeout=timeout)
        if self.bootstrap:
            res = self.execute(self.bootstrap, timeout=timeout)
            if res.status != "ok":
                raise RuntimeError(tr("核心初始化失敗：{text}", text=res.text()))
            self._user_setup(timeout)

    def _user_setup(self, timeout: float) -> None:
        """使用者自己的套件資料夾加進 sys.path，再跑設定視窗裡的「啟動時執行的程式碼」。

        放在最後面（append）：內建的 numpy、sympy 優先，使用者的套件不會把它們換掉而弄壞計算紙。
        啟動程式碼出錯不讓核心起不來，錯誤留在 startup_error 給介面顯示。
        """
        from .. import prefs

        self.startup_error = ""
        folder = str(prefs.packages_dir())
        self.execute(f"import sys as _s\nif {folder!r} not in _s.path: _s.path.append({folder!r})\ndel _s",
                     timeout=timeout)
        code = (prefs.get("startup_code", "") or "").strip()
        if code:
            res = self.execute(code, timeout=timeout)
            if res.status != "ok":
                self.startup_error = res.text().strip()[-400:]

    def interrupt(self) -> None:
        """中斷目前執行（變數保留），等同 Jupyter 的 ■。"""
        if self.km is not None:
            try:
                self.km.interrupt_kernel()
            except Exception:  # noqa: BLE001 - 核心剛好結束或還沒起來：沒有東西可中斷
                pass

    def kill(self) -> None:
        """立刻結束核心行程（可從任何執行緒呼叫）。正在等待的 execute() 會回傳 KernelDied。"""
        process = getattr(getattr(self.km, "provisioner", None), "process", None)
        if process is not None:
            try:
                process.kill()
            except OSError:
                pass  # 已經結束了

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
        # allow_stdin=False：input() 會立刻丟錯誤，而不是永遠等一個沒有介面可以回答的輸入
        msg_id = self.kc.execute(code, store_history=True, allow_stdin=False)
        result = ExecResult(status="ok")
        stream_chars = 0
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
                    result.outputs.append({"type": "error", "ename": "KernelDied", "evalue": tr("計算核心意外結束"), "traceback": []})
                    break
                continue
            if msg["parent_header"].get("msg_id") != msg_id:
                continue
            kind, content = msg["msg_type"], msg["content"]
            if kind == "stream":
                text = content["text"]
                if stream_chars < MAX_STREAM_CHARS:
                    room = MAX_STREAM_CHARS - stream_chars
                    stream_chars += len(text)
                    if len(text) >= room:
                        text = text[:room] + "\n" + tr("…（輸出太多，後面省略）")
                    last = result.outputs[-1] if result.outputs else None
                    if last and last["type"] == "stream" and last["name"] == content["name"]:
                        last["text"] += text
                    else:
                        result.outputs.append({"type": "stream", "name": content["name"], "text": text})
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
