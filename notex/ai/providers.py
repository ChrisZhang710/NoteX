"""AI 服務提供者：Claude（Anthropic）、Gemini（Google）、Llama（本機 Ollama），介面統一。

和誰互動：ai/worker.py 在背景執行緒呼叫 `stream_chat`；ui/ai_settings.py 讀寫 `AiConfig` 與金鑰。

- 對話格式（不分提供者）：[{"role": "user"|"assistant", "text": str, "images": [png bytes, ...]}, ...]
- 金鑰存在 Windows 認證管理員（keyring，服務名稱 NoteX），**不寫進書庫**。
  沒存金鑰時：Claude 改用環境變數 ANTHROPIC_API_KEY 或 `ant auth login` 的登入；Gemini 用 GEMINI_API_KEY／GOOGLE_API_KEY。
- 三家 SDK 都在函式裡才 import：沒用 AI 的人不用多花啟動時間。
- json_schema：要求回傳符合 schema 的 JSON（手寫辨識用）。Claude 用 structured outputs，
  Gemini 用 response_mime_type + response_schema，Ollama 用 format=schema。

已知限制：Gemini、Ollama 的預設模型名稱會隨時間過時；設定畫面有「列出可用模型」可以直接挑。
"""

from __future__ import annotations

import base64
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from ..i18n import tr

KEYRING_SERVICE = "NoteX"


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    default_model: str
    needs_key: bool
    key_help: str
    models: tuple[str, ...] = ()


PROVIDERS: dict[str, ProviderInfo] = {
    "claude": ProviderInfo(
        tr("Claude（Anthropic）"), "claude-opus-5-5", True,
        tr("到 platform.claude.com 的 Console 建立 API 金鑰（依用量付費，和 claude.ai 訂閱分開）。"
           "也可以留空：會改用環境變數 ANTHROPIC_API_KEY 或 `ant auth login` 的登入。"),
        ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2")),
    "gemini": ProviderInfo(
        tr("Gemini（Google）"), "gemini-2.5-flash", True,
        tr("到 aistudio.google.com 建立 API 金鑰（有免費額度）。也可以留空改用環境變數 GEMINI_API_KEY。")),
    "ollama": ProviderInfo(
        tr("Llama（本機 Ollama，免費、離線）"), "llama3.2-vision", False,
        tr("先到 ollama.com 安裝 Ollama，再在終端機執行 `ollama pull llama3.2-vision`（約 8 GB）。"
           "要看圖（截圖、手寫）請選有 vision 的模型。")),
}

# 支援伺服器端 refusal 備援（fallbacks="default"）的 Claude 模型
_CLAUDE_FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1")
# 支援 output_config.effort 的 Claude 模型系列
_CLAUDE_EFFORT_PREFIX = ("claude-opus-5", "claude-sonnet-5", "claude-haiku-5", "claude-fable-5", "claude-opus-4-7",
                         "claude-opus-4-8")


class AiError(Exception):
    """給使用者看的錯誤（已翻成中文、說明怎麼辦）。"""


@dataclass
class AiConfig:
    provider: str = "claude"
    models: dict[str, str] = field(default_factory=dict)  # provider → 模型名稱
    ollama_host: str = "http://localhost:11434"
    key_override: dict[str, str] = field(default_factory=dict)  # 設定視窗「測試連線」用：還沒儲存的金鑰，不寫進任何地方

    def model(self, provider: str | None = None) -> str:
        p = provider or self.provider
        return self.models.get(p) or PROVIDERS[p].default_model

    @classmethod
    def load(cls, library) -> "AiConfig":
        raw = library.setting("ai", {}) or {}
        cfg = cls()
        if raw.get("provider") in PROVIDERS:
            cfg.provider = raw["provider"]
        cfg.models = {k: v for k, v in (raw.get("models") or {}).items() if k in PROVIDERS and isinstance(v, str)}
        cfg.ollama_host = raw.get("ollama_host") or cfg.ollama_host
        return cfg

    def save(self, library) -> None:
        library.set_setting("ai", {"provider": self.provider, "models": self.models, "ollama_host": self.ollama_host})


# ---- 金鑰 ----------------------------------------------------------------
def get_key(provider: str) -> str:
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, provider) or ""
    except Exception:  # 沒有可用的金鑰庫（極少見）：當作沒存
        return ""


def set_key(provider: str, key: str) -> None:
    import keyring

    if key:
        keyring.set_password(KEYRING_SERVICE, provider, key)
    else:
        try:
            keyring.delete_password(KEYRING_SERVICE, provider)
        except keyring.errors.PasswordDeleteError:
            pass


def _key(cfg: AiConfig, provider: str) -> str | None:
    return cfg.key_override.get(provider) or get_key(provider) or None


def has_credentials(provider: str) -> bool:
    """大概有沒有辦法呼叫（Claude 另外還有 ant 登入，這裡查不到，所以 Claude 一律當作有）。"""
    if provider == "ollama" or provider == "claude":
        return True
    return bool(get_key(provider) or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


# ---- 對話 ----------------------------------------------------------------
Cancel = Callable[[], bool]


def stream_chat(cfg: AiConfig, messages: list[dict], system: str = "", *, json_schema: dict | None = None,
                quick: bool = False, cancelled: Cancel = lambda: False) -> Iterator[str]:
    """逐段產生回答文字。quick=True 表示簡單工作（手寫辨識），用較低的思考強度。出錯丟 AiError。"""
    fn = {"claude": _claude, "gemini": _gemini, "ollama": _ollama}[cfg.provider]
    yield from fn(cfg, messages, system, json_schema, quick, cancelled)


def list_models(cfg: AiConfig, provider: str) -> list[str]:
    """向服務查詢可用模型（設定畫面的「列出可用模型」）。"""
    try:
        if provider == "claude":
            import anthropic

            client = anthropic.Anthropic(api_key=_key(cfg, "claude"))
            return [m.id for m in client.models.list(limit=100)]
        if provider == "gemini":
            from google import genai

            client = genai.Client(api_key=_key(cfg, "gemini"))
            out = []
            for m in client.models.list():
                actions = getattr(m, "supported_actions", None) or []
                if not actions or "generateContent" in actions:
                    out.append((m.name or "").removeprefix("models/"))
            return [m for m in out if m.startswith("gemini")]
        import ollama

        return [m.model for m in ollama.Client(host=cfg.ollama_host).list().models if m.model]
    except AiError:
        raise
    except Exception as exc:
        raise _translate(provider, exc, cfg.model(provider)) from exc


def _claude(cfg, messages, system, json_schema, quick, cancelled):
    import anthropic

    model = cfg.model("claude")
    try:
        client = anthropic.Anthropic(api_key=_key(cfg, "claude"))
    except Exception as exc:  # 沒有任何憑證時建構子就會丟錯
        raise _translate("claude", exc, cfg.model("claude")) from exc
    msgs = []
    for m in messages:
        content: list[dict] = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                            "data": base64.standard_b64encode(png).decode()}}
                               for png in m.get("images") or []]
        content.append({"type": "text", "text": m.get("text") or "（見圖）"})
        msgs.append({"role": m["role"], "content": content})
    kwargs: dict = {"model": model, "max_tokens": 16000, "messages": msgs}
    if system:
        kwargs["system"] = system
    output_config: dict = {}
    if model.startswith(_CLAUDE_EFFORT_PREFIX):
        output_config["effort"] = "low" if quick else "medium"
    if json_schema:
        output_config["format"] = {"type": "json_schema", "schema": json_schema}
    if output_config:
        kwargs["output_config"] = output_config
    if model in _CLAUDE_FALLBACK_MODELS:
        # 安全分類器誤擋時，伺服器自動改用合適的模型回答（同一次呼叫內）
        kwargs["betas"] = ["server-side-fallback-2026-07-01"]
        kwargs["fallbacks"] = "default"
        stream_fn = client.beta.messages.stream
    else:
        stream_fn = client.messages.stream
    try:
        with stream_fn(**kwargs) as stream:
            for text in stream.text_stream:
                if cancelled():
                    return
                yield text
            final = stream.get_final_message()
    except Exception as exc:
        raise _translate("claude", exc, cfg.model("claude")) from exc
    if final.stop_reason == "refusal":
        raise AiError(tr("Claude 拒絕回答這個問題（安全規則）。換個問法，或換一個模型試試。"))
    if final.stop_reason == "max_tokens":
        yield tr("\n\n（回答太長，被截斷了）")


def _gemini(cfg, messages, system, json_schema, quick, cancelled):
    from google import genai
    from google.genai import types

    try:
        client = genai.Client(api_key=_key(cfg, "gemini"))
    except Exception as exc:
        raise _translate("gemini", exc, cfg.model("gemini")) from exc
    contents = []
    for m in messages:
        parts = [types.Part.from_bytes(data=png, mime_type="image/png") for png in m.get("images") or []]
        parts.append(types.Part.from_text(text=m.get("text") or "（見圖）"))
        contents.append(types.Content(role="model" if m["role"] == "assistant" else "user", parts=parts))
    config: dict = {}
    if system:
        config["system_instruction"] = system
    if json_schema:
        config["response_mime_type"] = "application/json"
        config["response_json_schema"] = json_schema
    try:
        for chunk in client.models.generate_content_stream(
                model=cfg.model("gemini"), contents=contents,
                config=types.GenerateContentConfig(**config) if config else None):
            if cancelled():
                return
            if chunk.text:
                yield chunk.text
    except Exception as exc:
        raise _translate("gemini", exc, cfg.model("gemini")) from exc


def _ollama(cfg, messages, system, json_schema, quick, cancelled):
    import ollama

    msgs = [{"role": "system", "content": system}] if system else []
    for m in messages:
        item = {"role": m["role"], "content": m.get("text") or "（見圖）"}
        if m.get("images"):
            item["images"] = list(m["images"])
        msgs.append(item)
    try:
        client = ollama.Client(host=cfg.ollama_host)
        for chunk in client.chat(model=cfg.model("ollama"), messages=msgs, stream=True,
                                 format=json_schema or None):
            if cancelled():
                return
            text = chunk.message.content if chunk.message else ""
            if text:
                yield text
    except Exception as exc:
        raise _translate("ollama", exc, cfg.model("ollama")) from exc


def _translate(provider: str, exc: Exception, model: str = "") -> AiError:
    """把各家 SDK 的例外翻成給人看的中文。"""
    name = PROVIDERS[provider].name
    if provider == "claude":
        import anthropic

        if isinstance(exc, anthropic.AuthenticationError):
            return AiError(tr("Claude 金鑰無效或登入已過期：到「AI 設定」重新貼上金鑰。"))
        if isinstance(exc, anthropic.PermissionDeniedError):
            return AiError(tr("這把 Claude 金鑰沒有權限使用這個模型。"))
        if isinstance(exc, anthropic.NotFoundError):
            return AiError(tr("找不到模型「{model}」：到「AI 設定」換一個模型。", model=model))
        if isinstance(exc, anthropic.RateLimitError):
            return AiError(tr("Claude 用量超過限制，稍等一下再試。"))
        if isinstance(exc, anthropic.APIStatusError):
            msg = getattr(exc, "message", "") or str(exc)
            if "credit balance" in msg:
                return AiError(tr("Claude 帳戶的額度用完了：到 Console 的 Billing 加值。"))
            return AiError(tr("Claude 回應錯誤（{code}）：{msg}", code=exc.status_code, msg=msg[:200]))
        if isinstance(exc, anthropic.APIConnectionError):
            return AiError(tr("連不上 Claude：請檢查網路。"))
        if "api_key" in str(exc).lower() or "credentials" in str(exc).lower() or "auth" in type(exc).__name__.lower():
            return AiError(tr("還沒設定 Claude 金鑰：到「AI 設定」貼上 API 金鑰（或在終端機執行 ant auth login）。"))
    elif provider == "gemini":
        from google.genai import errors

        if isinstance(exc, errors.APIError):
            code = getattr(exc, "code", 0)
            if code in (400, 401, 403) and "key" in str(exc).lower():
                return AiError(tr("Gemini 金鑰無效：到「AI 設定」重新貼上金鑰。"))
            if code == 404:
                return AiError(tr("找不到這個 Gemini 模型：到「AI 設定」按「列出可用模型」重新挑一個。"))
            if code == 429:
                return AiError(tr("Gemini 用量超過限制（免費額度用完？），稍等一下再試。"))
            return AiError(tr("Gemini 回應錯誤（{code}）：{msg}", code=code, msg=str(exc)[:200]))
        if "api key" in str(exc).lower() or "api_key" in str(exc).lower():
            return AiError(tr("還沒設定 Gemini 金鑰：到「AI 設定」貼上 API 金鑰。"))
    else:
        import ollama

        if isinstance(exc, ollama.ResponseError):
            if exc.status_code == 404:
                return AiError(tr("Ollama 裡沒有模型「{model}」：在終端機執行 `ollama pull {model}`，"
                                  "或到「AI 設定」換一個已下載的模型。", model=model))
            return AiError(tr("Ollama 錯誤：{msg}", msg=exc.error[:200]))
        if isinstance(exc, ConnectionError) or "connect" in str(exc).lower():
            return AiError(tr("連不到 Ollama：請先安裝並開啟 Ollama（ollama.com），或檢查「AI 設定」裡的位址。"))
    return AiError(tr("{name} 發生錯誤：{error}", name=name, error=f"{type(exc).__name__}: {str(exc)[:200]}"))

