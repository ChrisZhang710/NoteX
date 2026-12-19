"""手寫算式／框選公式的確認小窗（M6）：辨識 → 挑候選或改 LaTeX → 按「＝」或「解」→ 貼回書頁。

流程：
1. 開窗就在背景執行緒用離線模型辨識（mathx/formula_ocr.recognize_png），列出前 3 個候選。
   滑鼠寫的字第一個猜測常錯（見 formula_ocr 的實測），所以候選與可編輯的 LaTeX 一定要給使用者看。
2. 「＝ 算出來」「解方程」：借用計算紙的核心（KernelWorker，cell id 以 "hw:" 開頭，計算紙會略過）執行
   mathx/hw_compute.run，算很久可以按「中斷」，不會卡住介面。
3. 「用 AI 再認一次」：用「AI 設定」選的服務（Claude／Gemini／Llama）辨識同一張圖，結果放到候選第一個。
4. 「貼到書頁」：結果（或只有 LaTeX）交給 place(text) 放到頁面上，可以復原。

和誰互動：ReaderWindow 建立並提供 kernel、library、place；本身不碰書庫。
"""

from __future__ import annotations

import json
import uuid

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..ai import providers
from ..ai.providers import PROVIDERS, AiConfig
from ..i18n import tr
from ..mathx import formula_ocr, hw_compute, ocr_memory
from . import ink, style
from .math_panel import FOREIGN_PREFIX
from .tasks import BackgroundTask, run_in_background

AI_PROMPT = ("圖中是一個手寫或印刷的數學式。把它轉成 LaTeX（不要加 $），只回傳 JSON：{\"latex\": \"...\"}。"
             "看不清楚的地方依數學上最合理的寫法猜。")
AI_SCHEMA = {"type": "object", "properties": {"latex": {"type": "string"}}, "required": ["latex"],
             "additionalProperties": False}


class RichView(QWidget):
    """顯示一段便利貼格式的文字（$…$ 公式）。"""

    def __init__(self, px: float = 18):
        super().__init__()
        self.px = px
        self.body = ""
        self.color = "#1E1E1E"
        self._lay = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(10)

    def set_body(self, body: str, color: str = "#1E1E1E") -> None:
        self.body, self.color = body, color
        self._relayout()

    def _relayout(self) -> None:
        self._lay = ink.layout_rich(self.body, self.px, max(100, self.width() - 8), self.color,
                                    self.devicePixelRatioF()) if self.body else None
        self.setFixedHeight(int(self._lay.height + 8) if self._lay else 10)
        self.update()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if ev.oldSize().width() != ev.size().width():
            self._relayout()

    def paintEvent(self, ev) -> None:
        if self._lay is not None:
            self._lay.paint(QPainter(self), QPointF(4, 4))


class FormulaDialog(QDialog):
    def __init__(self, png: bytes, image: QImage, handwritten: bool, kernel, library, place, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("辨識手寫算式") if handwritten else tr("公式轉 LaTeX"))
        self.setMinimumWidth(560)
        self.png, self.handwritten = png, handwritten
        self.kernel, self.library, self.place = kernel, library, place
        self.job_id: str | None = None
        self.result: dict | None = None
        self.ocr_task: BackgroundTask | None = None
        self.ai_task: BackgroundTask | None = None
        kernel.finished.connect(self._on_kernel)

        lay = QVBoxLayout(self)
        preview = QLabel()
        shown = image.scaled(520, 140, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        preview.setPixmap(QPixmap.fromImage(shown))
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.sheet(preview, "background: #FFFFFF; border: 1px solid @line2; border-radius: 8px; padding: 6px;")
        lay.addWidget(preview)

        self.status = QLabel(tr("辨識中…（離線模型，約 1 秒）"))
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        lay.addWidget(QLabel(tr("候選（點一下選用）：")))
        self.cand_row = QHBoxLayout()
        self.cand_row.setSpacing(6)
        cand_box = QWidget()
        cand_box.setLayout(self.cand_row)
        lay.addWidget(cand_box)

        lay.addWidget(QLabel(tr("LaTeX（可以直接修改）：")))
        self.edit = QLineEdit()
        self.edit.setStyleSheet("font-family: Consolas; font-size: 12pt;")
        self.edit.textChanged.connect(self._edited)
        lay.addWidget(self.edit)
        self.preview = RichView(20)
        lay.addWidget(self.preview)
        self._preview_timer = QTimer(self, singleShot=True, interval=250)
        self._preview_timer.timeout.connect(self._update_preview)

        row = QHBoxLayout()
        self.btn_eval = QPushButton(tr("＝ 算出來"))
        self.btn_eval.setToolTip(tr("求值：算出等號右邊（例如 5×4= → 20、∫…dx → 結果）"))
        self.btn_eval.clicked.connect(lambda: self.compute("eval"))
        self.btn_solve = QPushButton(tr("解方程"))
        self.btn_solve.setToolTip(tr("解出未知數（x 優先）；多條方程式用 \\\\ 分行"))
        self.btn_solve.clicked.connect(lambda: self.compute("solve"))
        self.btn_truth = QPushButton(tr("判斷真假"))
        self.btn_truth.setToolTip(tr("命題真假：∀x∈ℝ, x²≥0 → T；∃x∈ℤ, x²=2 → F（附反例或例子）"))
        self.btn_truth.clicked.connect(lambda: self.compute("truth"))
        self.btn_ai = QPushButton(tr("用 AI 再認一次"))
        cfg = AiConfig.load(library)
        self.btn_ai.setToolTip(tr("用 {provider}（{model}）辨識同一張圖；要先在「AI 設定」設定好",
                                    provider=PROVIDERS[cfg.provider].name, model=cfg.model()))
        self.btn_ai.clicked.connect(self.ask_ai)
        for b in (self.btn_eval, self.btn_solve, self.btn_truth, self.btn_ai):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.result_view = RichView(20)
        lay.addWidget(self.result_view)

        bottom = QHBoxLayout()
        self.btn_latex = QPushButton(tr("只貼 LaTeX"))
        self.btn_latex.setToolTip(tr("不計算，把這個式子以排版好的公式貼到書頁"))
        self.btn_latex.clicked.connect(self.paste_latex)
        self.btn_paste = QPushButton(tr("貼到書頁"))
        self.btn_paste.setDefault(True)
        self.btn_paste.setEnabled(False)
        self.btn_paste.clicked.connect(self.paste_result)
        self.btn_close = QPushButton(tr("關閉"))
        self.btn_close.clicked.connect(self.reject)
        bottom.addWidget(self.btn_latex)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_paste)
        bottom.addWidget(self.btn_close)
        lay.addLayout(bottom)
        self._set_busy(True)
        self._recognize()

    # ---- 辨識 ---------------------------------------------------------------
    def _recognize(self) -> None:
        self.ocr_task = run_in_background(formula_ocr.recognize_png, self.png, self.handwritten,
                                          memory=ocr_memory.for_library(self.library))
        self.ocr_task.finished.connect(self._got_candidates)
        self.ocr_task.failed.connect(self._ocr_failed)

    def _got_candidates(self, cands: list[str]) -> None:
        self._set_busy(False)
        if not cands:
            self.status.setText(tr("認不出來：請直接在下面輸入 LaTeX，或按「用 AI 再認一次」。"))
            return
        self.status.setText(tr("選一個正確的候選（或直接修改），再按「＝ 算出來」或「解方程」。")
                            if self.handwritten else tr("確認 LaTeX 後可以計算或直接貼上。"))
        self._show_candidates(cands[:3])
        self.edit.setText(cands[0])
        self.edit.setFocus()

    def _show_candidates(self, cands: list[str]) -> None:
        while self.cand_row.count():
            w = self.cand_row.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for i, tex in enumerate(cands):
            b = QPushButton(f"{i + 1}.  {tex}")
            b.setToolTip(tex)
            b.setStyleSheet("text-align: left; font-family: Consolas; padding: 4px 8px;")
            b.setMaximumWidth(260)
            b.clicked.connect(lambda _=False, t=tex: self.edit.setText(t))
            self.cand_row.addWidget(b)
        self.cand_row.addStretch(1)
        self._cands = cands

    def _ocr_failed(self, msg: str) -> None:
        self._set_busy(False)
        self.status.setText(tr("離線辨識失敗：{msg}\n可以直接輸入 LaTeX，或按「用 AI 再認一次」。", msg=msg))
        style.sheet(self.status, "color: @danger;")

    def ask_ai(self) -> None:
        cfg = AiConfig.load(self.library)
        self.btn_ai.setEnabled(False)
        style.sheet(self.status, "")
        self.status.setText(tr("請 {provider} 辨識中…", provider=PROVIDERS[cfg.provider].name))
        msgs = [{"role": "user", "text": AI_PROMPT, "images": [self.png]}]

        def job(cancelled):
            text = "".join(providers.stream_chat(cfg, msgs, json_schema=AI_SCHEMA, quick=True, cancelled=cancelled))
            start, end = text.find("{"), text.rfind("}")
            try:
                return str(json.loads(text[start:end + 1])["latex"]).strip().strip("$")
            except (ValueError, KeyError, TypeError):
                return text.strip().strip("`").strip("$")  # 有些本機模型不照 JSON 格式

        self.ai_task = run_in_background(job)
        self.ai_task.finished.connect(self._got_ai)
        self.ai_task.failed.connect(self._ai_failed)

    def _got_ai(self, tex: str) -> None:
        self.btn_ai.setEnabled(True)
        if not tex:
            self._ai_failed(tr("AI 沒有回覆內容"))
            return
        self.status.setText(tr("AI 的辨識結果放在候選第 1 個。"))
        rest = [c for c in getattr(self, "_cands", []) if c != tex]
        self._show_candidates([tex] + rest[:2])
        self.edit.setText(tex)

    def _ai_failed(self, msg: str) -> None:
        self.btn_ai.setEnabled(True)
        self.status.setText(msg)
        style.sheet(self.status, "color: @danger;")

    # ---- 編輯與計算 -----------------------------------------------------------
    def _edited(self, _text: str) -> None:
        self.result = None
        self.result_view.set_body("")
        self.btn_paste.setEnabled(False)
        self.btn_paste.setText(tr("貼到書頁"))
        self._preview_timer.start()

    def _update_preview(self) -> None:
        tex = self.edit.text().strip()
        self.preview.set_body(f"${tex}$" if tex else "")

    def _set_busy(self, busy: bool) -> None:
        for b in (self.btn_eval, self.btn_solve, self.btn_truth, self.btn_latex):
            b.setEnabled(not busy)

    def compute(self, mode: str) -> None:
        tex = self.edit.text().strip()
        if not tex:
            return
        self._stop_job()
        if self.handwritten:      # 記住這次用了什麼（D36）
            ocr_memory.learn(self.library, self.png, tex)
        self.job_id = f"{FOREIGN_PREFIX}{uuid.uuid4().hex[:8]}"
        started = self.kernel.is_started()
        style.sheet(self.status, "")
        self.status.setText(tr("計算中…") + ("" if started else tr("（第一次要先啟動計算核心，約 3 秒）")))
        self.result_view.set_body("")
        self.kernel.execute(self.job_id, hw_compute.kernel_code(tex, mode))

    def _stop_job(self) -> None:
        """自己的計算正在跑才中斷（只在排隊的話，結果回來時會因為 job_id 不同而被忽略）。"""
        if self.job_id is not None and self.kernel.running_id() == self.job_id:
            self.kernel.interrupt()
        self.job_id = None

    def _on_kernel(self, cell_id: str, result) -> None:
        if cell_id != self.job_id:
            return
        self.job_id = None
        data = hw_compute.parse_output(result.outputs) or {"ok": False, "error": tr("計算核心沒有回傳結果")}
        if not data.get("ok"):
            self.status.setText(tr("{error}　可以修改上面的 LaTeX 再試一次。", error=data.get("error", tr("計算失敗"))))
            style.sheet(self.status, "color: @danger;")
            return
        self.result = data
        self.status.setText(tr("算好了：按「貼到書頁」（Enter）放到手寫旁邊。"))
        self.result_view.set_body(data["display"], "#1B4F9C")
        self.btn_paste.setEnabled(True)
        self.btn_paste.setFocus()

    def paste_result(self) -> None:
        if self.result is not None:
            self.place(self.result["paste"])
            self.accept()

    def paste_latex(self) -> None:
        tex = self.edit.text().strip()
        if tex:
            if self.handwritten:
                ocr_memory.learn(self.library, self.png, tex)
            self.place(f"${tex}$")
            self.accept()

    def done(self, r: int) -> None:
        for t in (self.ocr_task, self.ai_task):
            if t is not None:
                t.cancel()
        self._stop_job()
        try:
            self.kernel.finished.disconnect(self._on_kernel)
        except (RuntimeError, TypeError):
            pass
        super().done(r)
