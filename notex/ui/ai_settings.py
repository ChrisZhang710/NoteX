"""AI 設定視窗：選 Claude／Gemini／Llama（Ollama）、貼金鑰、選模型、測試連線。

金鑰存在 Windows 認證管理員（ai/providers.set_key），書庫只存提供者、模型名稱、Ollama 位址（AiConfig.save）。
「列出可用模型」與「測試連線」在背景執行緒跑（ui/tasks.py），視窗不會卡住。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from ..ai import providers
from ..ai.providers import PROVIDERS, AiConfig
from ..i18n import tr
from .tasks import run_in_background
from . import style


class AiSettingsDialog(QDialog):
    def __init__(self, library, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("AI 設定"))
        self.library = library
        self.cfg = AiConfig.load(library)
        self.keys_changed: dict[str, str] = {}
        self._task = None
        self.setMinimumWidth(520)

        lay = QVBoxLayout(self)
        intro = QLabel(tr("內建 AI 問答與「用 AI 再認一次」會用這裡選的服務。手寫算式辨識預設用內建的離線模型，不需要 AI。"))
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.group = QButtonGroup(self)
        row = QHBoxLayout()
        for pid, info in PROVIDERS.items():
            rb = QRadioButton(info.name)
            rb.setProperty("pid", pid)
            rb.setChecked(pid == self.cfg.provider)
            self.group.addButton(rb)
            row.addWidget(rb)
        row.addStretch(1)
        lay.addLayout(row)
        self.group.buttonToggled.connect(lambda _b, on: on and self._load_provider())

        form = QFormLayout()
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.textEdited.connect(self._key_edited)
        self.key_label = QLabel(tr("API 金鑰"))
        form.addRow(self.key_label, self.key)
        self.host = QLineEdit(self.cfg.ollama_host)
        self.host_label = QLabel(tr("Ollama 位址"))
        form.addRow(self.host_label, self.host)
        model_row = QHBoxLayout()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setMinimumWidth(260)
        self.btn_list = QPushButton(tr("列出可用模型"))
        self.btn_list.clicked.connect(self._list_models)
        model_row.addWidget(self.model, 1)
        model_row.addWidget(self.btn_list)
        form.addRow(tr("模型"), model_row)
        lay.addLayout(form)

        self.help = QLabel()
        self.help.setWordWrap(True)
        self.help.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        style.sheet(self.help, "color: @text2;")
        lay.addWidget(self.help)

        test_row = QHBoxLayout()
        self.btn_test = QPushButton(tr("測試連線"))
        self.btn_test.clicked.connect(self._test)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        test_row.addWidget(self.btn_test)
        test_row.addWidget(self.status, 1)
        lay.addLayout(test_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(tr("儲存"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._current = self.cfg.provider
        self._load_provider()

    # ---- 內部 ----------------------------------------------------------------
    def provider(self) -> str:
        b = self.group.checkedButton()
        return b.property("pid") if b is not None else "claude"

    def _remember_model(self) -> None:
        text = self.model.currentText().strip()
        if text:
            self.cfg.models[self._current] = text

    def _load_provider(self) -> None:
        self._remember_model()
        pid = self.provider()
        self._current = pid
        info = PROVIDERS[pid]
        needs_key = info.needs_key
        self.key.setVisible(needs_key)
        self.key_label.setVisible(needs_key)
        self.host.setVisible(pid == "ollama")
        self.host_label.setVisible(pid == "ollama")
        self.key.clear()
        saved = self.keys_changed.get(pid, providers.get_key(pid)) if needs_key else ""
        self.key.setPlaceholderText(tr("已儲存（要換就貼上新的）") if saved else tr("貼上 API 金鑰"))
        self.model.clear()
        self.model.addItems(list(info.models) or [info.default_model])
        self.model.setCurrentText(self.cfg.model(pid))
        self.help.setText(info.key_help)
        self.status.setText("")

    def _key_edited(self, text: str) -> None:
        self.keys_changed[self.provider()] = text.strip()

    def _apply(self) -> AiConfig:
        self._remember_model()
        self.cfg.provider = self.provider()
        self.cfg.ollama_host = self.host.text().strip() or "http://localhost:11434"
        return self.cfg

    def _save_keys(self) -> None:
        for pid, key in self.keys_changed.items():
            if key:
                providers.set_key(pid, key)

    def _busy(self, on: bool, text: str = "") -> None:
        self.btn_list.setEnabled(not on)
        self.btn_test.setEnabled(not on)
        style.sheet(self.status, "")
        self.status.setText(text)

    def _trial_config(self) -> AiConfig:
        """目前畫面上的設定（含還沒儲存的金鑰），給「列出模型」「測試連線」用；不會存檔。"""
        cfg = self._apply()
        return AiConfig(cfg.provider, dict(cfg.models), cfg.ollama_host,
                        {k: v for k, v in self.keys_changed.items() if v})

    def _list_models(self) -> None:
        cfg, pid = self._trial_config(), self.provider()
        self._busy(True, tr("查詢中…"))
        self._task = run_in_background(providers.list_models, cfg, pid)
        self._task.finished.connect(lambda names: self._got_models(pid, names))
        self._task.failed.connect(self._failed)

    def _got_models(self, pid: str, names: list[str]) -> None:
        self._busy(False, tr("找到 {n} 個模型", n=len(names)) if names else tr("沒有找到模型"))
        if pid != self.provider() or not names:
            return
        current = self.model.currentText()
        self.model.clear()
        self.model.addItems(names)
        self.model.setCurrentText(current if current in names else names[0])

    def _test(self) -> None:
        cfg = self._trial_config()

        def ping() -> str:
            return "".join(providers.stream_chat(cfg, [{"role": "user", "text": "請只回覆「OK」兩個字母。"}],
                                                 quick=True))[:40]

        self._busy(True, tr("連線中…"))
        self._task = run_in_background(ping)
        self._task.finished.connect(lambda text: (self._busy(False, tr("成功：{reply}", reply=text.strip() or tr("（空白回覆）"))),
                                                  style.sheet(self.status, "color: @success;")))
        self._task.failed.connect(self._failed)

    def _failed(self, msg: str) -> None:
        self._busy(False, msg)
        style.sheet(self.status, "color: @danger;")

    def accept(self) -> None:
        if self._task is not None:
            self._task.cancel()
        try:
            self._save_keys()
        except Exception as exc:  # 金鑰庫寫入失敗（極少見）
            self._failed(tr("金鑰無法儲存：{error}", error=exc))
            return
        self._apply().save(self.library)
        super().accept()

    def reject(self) -> None:
        if self._task is not None:
            self._task.cancel()
        super().reject()
