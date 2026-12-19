"""Model providers. All speak plain text in, text out, with normalized token usage."""
from __future__ import annotations

import os

from .base import Completion, Msg, Provider, Usage  # noqa: F401

class Native(Provider):
    name = "native"
    model = "on-device"

    def stream(self, *args, **kwargs):
        from .base import ProviderError
        raise ProviderError("Native supports list files, find notes/reminders TEXT, events YYYY-MM-DD, "
                            "count lines in PATH, copy PATH to DEST and object @ID VERB. "
                            "Choose a model for other tasks.")


PRESETS = {
    "native": ("native", "", None, "INFINITE_NATIVE_MODEL", "on-device"),
    # name: (kind, base_url, key env, default model env, fallback model)
    "anthropic": ("anthropic", "https://api.anthropic.com", "ANTHROPIC_API_KEY", "INFINITE_ANTHROPIC_MODEL", "claude-sonnet-5-5"),
    "openai": ("openai", "https://api.openai.com/v1", "OPENAI_API_KEY", "INFINITE_OPENAI_MODEL", "gpt-5"),
    "ollama": ("openai", "http://localhost:11434/v1", None, "INFINITE_OLLAMA_MODEL", "qwen3"),
    "lmstudio": ("openai", "http://localhost:1234/v1", None, "INFINITE_LMSTUDIO_MODEL", "local-model"),
    "vllm": ("openai", "http://localhost:8000/v1", "VLLM_API_KEY", "INFINITE_VLLM_MODEL", "default"),
    "openrouter": ("openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "INFINITE_OPENROUTER_MODEL", "anthropic/claude-sonnet-5.5"),
    # connected accounts (infinite login NAME): no API key to paste
    "chatgpt": ("chatgpt", "https://api.openai.com/v1", None, "INFINITE_CHATGPT_MODEL", "auto"),
}


def make(name: str, model: str | None = None, base_url: str | None = None, api_key: str | None = None,
         cache_ttl: str = "5m") -> Provider:
    if name not in PRESETS:
        raise ValueError(f"unknown provider {name!r}; choose from {', '.join(PRESETS)}")
    kind, url, key_env, model_env, fallback = PRESETS[name]
    model = model or os.environ.get(model_env) or fallback
    key = api_key or (os.environ.get(key_env) if key_env else None)
    if base_url and base_url.rstrip("/") != url and (name == "chatgpt" or
            (not api_key and (key or name == "openrouter"))):
        raise ValueError("Configured credentials are restricted to the provider endpoint")
    url = base_url or url
    if kind == "native":
        return Native()
    if kind == "chatgpt":
        from .chatgpt import ChatGPT

        from .. import auth

        rec = auth.get("chatgpt")
        if not rec:
            raise ValueError("connect ChatGPT first: `infinite login chatgpt` or Settings › Accounts")
        def token(force):
            current = auth.chatgpt_token(force)
            if any(current.get(k) != rec.get(k) for k in ("client_id", "subject")):
                raise RuntimeError("ChatGPT account changed. Start a new session.")
            return current
        return ChatGPT(model, base_url=url, token=token)
    if name == "openrouter" and not key:
        from .. import auth

        key = auth.openrouter_key()
    if kind == "anthropic":
        from .anthropic import Anthropic

        if not key:
            raise ValueError(f"set {key_env}")
        return Anthropic(model, key, url, cache_ttl=cache_ttl)
    from .openai import OpenAICompat

    if not key and name in ("openai", "openrouter"):
        raise ValueError(f"set {key_env}" + (" or `infinite login openrouter`" if name == "openrouter" else ""))
    provider = OpenAICompat(model, key, url, official=name == "openai")
    provider.name = name
    return provider
