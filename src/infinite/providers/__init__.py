"""Model providers. All speak plain text in, text out, with normalized token usage."""
from __future__ import annotations

import os

from .base import Completion, Msg, Provider, Usage  # noqa: F401

PRESETS = {
    # name: (kind, base_url, key env, default model env, fallback model)
    "anthropic": ("anthropic", "https://api.anthropic.com", "ANTHROPIC_API_KEY", "INFINITE_ANTHROPIC_MODEL", "claude-sonnet-5-5"),
    "openai": ("openai", "https://api.openai.com/v1", "OPENAI_API_KEY", "INFINITE_OPENAI_MODEL", "gpt-5"),
    "ollama": ("openai", "http://localhost:11434/v1", None, "INFINITE_OLLAMA_MODEL", "qwen3"),
    "lmstudio": ("openai", "http://localhost:1234/v1", None, "INFINITE_LMSTUDIO_MODEL", "local-model"),
    "vllm": ("openai", "http://localhost:8000/v1", "VLLM_API_KEY", "INFINITE_VLLM_MODEL", "default"),
    "openrouter": ("openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "INFINITE_OPENROUTER_MODEL", "anthropic/claude-sonnet-5.5"),
}


def make(name: str, model: str | None = None, base_url: str | None = None, api_key: str | None = None,
         cache_ttl: str = "5m") -> Provider:
    if name not in PRESETS:
        raise ValueError(f"unknown provider {name!r}; choose from {', '.join(PRESETS)}")
    kind, url, key_env, model_env, fallback = PRESETS[name]
    model = model or os.environ.get(model_env) or fallback
    key = api_key or (os.environ.get(key_env) if key_env else None)
    url = base_url or url
    if kind == "anthropic":
        from .anthropic import Anthropic

        if not key:
            raise ValueError(f"set {key_env}")
        return Anthropic(model, key, url, cache_ttl=cache_ttl)
    from .openai import OpenAICompat

    if key_env and not key and name in ("openai", "openrouter"):
        raise ValueError(f"set {key_env}")
    return OpenAICompat(model, key, url, official=(name == "openai"))
