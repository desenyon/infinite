"""OpenAI-compatible Chat Completions: OpenAI, Ollama, vLLM, LM Studio, OpenRouter, Together, Groq…

OpenAI caches prompt prefixes automatically (>=1024 tokens); the append-only history keeps the
prefix byte-identical between steps so those discounts apply. Local servers benefit the same way
through KV-cache prefix reuse (vLLM automatic prefix caching, llama.cpp/Ollama slot reuse).
"""
from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Iterator

from .. import tokens
from .base import ProviderError, Completion, Msg, Provider, Usage, client as _client, post_json, stream_sse

if TYPE_CHECKING:
    import httpx


class OpenAICompat(Provider):
    name = "openai"

    def __init__(self, model: str, api_key: str | None, base_url: str, official: bool = False,
                 client: httpx.Client | None = None):
        self.model = model
        self.official = official
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.headers = {"content-type": "application/json"}
        if api_key:
            self.headers["authorization"] = f"Bearer {api_key}"
        self.client = client or _client(600)

    def build(self, system: str, msgs: list[Msg], max_tokens: int) -> dict:
        out: list[dict] = [{"role": "system", "content": system}]
        for m in msgs:
            if m.images:
                parts: list[dict] = [{"type": "image_url", "image_url": {
                    "url": f"data:{i.media_type};base64,{i.data_b64}"}} for i in m.images]
                parts.append({"type": "text", "text": m.text})
                out.append({"role": m.role, "content": parts})
            else:
                out.append({"role": m.role, "content": m.text})
        body = {"model": self.model, "messages": out}
        # Official API: reasoning models want max_completion_tokens; compat servers want max_tokens.
        body["max_completion_tokens" if self.official else "max_tokens"] = max_tokens
        return body

    @property
    def local(self) -> bool:
        return any(h in self.url for h in ("://localhost", "://127.0.0.1", "://[::1]"))

    def prewarm(self, system: str) -> Usage | None:
        """Local servers: a 1-token call loads the model and its KV prefix (Ollama cold loads take
        seconds). Hosted: just open the TLS connection; their prefix cache starts at 1024 tokens."""
        if self.local:
            return self.complete(system, [Msg("user", "ready?")], 1).usage
        self.client.get(self.url.rsplit("/chat/completions", 1)[0] + "/models", headers=self.headers)
        return None

    def complete(self, system: str, msgs: list[Msg], max_tokens: int = 1024) -> Completion:
        data = post_json(self.client, self.url, self.build(system, msgs, max_tokens), self.headers)
        choice = (data.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        u = data.get("usage") or {}
        cached = ((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
        usage = Usage(max(u.get("prompt_tokens", 0) - cached, 0), u.get("completion_tokens", 0), cached, 0)
        return Completion(text, usage, choice.get("finish_reason"))

    def stream(self, system: str, msgs: list[Msg], max_tokens: int = 1024,
               abort: threading.Event | None = None) -> Iterator[str | Completion]:
        body = self.build(system, msgs, max_tokens)
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
        usage, parts, stop, got_usage = Usage(), [], None, False
        for _, d in stream_sse(self.client, self.url, body, self.headers, abort):
            for ch in d.get("choices") or []:
                piece = (ch.get("delta") or {}).get("content")
                if piece:
                    parts.append(piece)
                    yield piece
                stop = ch.get("finish_reason") or stop
            u = d.get("usage")
            if u:
                got_usage = True
                cached = ((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
                usage = Usage(max(u.get("prompt_tokens", 0) - cached, 0), u.get("completion_tokens", 0), cached, 0)
        text = "".join(parts)
        if not got_usage:  # server ignored stream_options or the stream was aborted: estimate
            usage = Usage(tokens.count(system) + sum(tokens.count(m.text) for m in msgs), tokens.count(text), estimated=True)
        if abort is not None and abort.is_set():
            stop = "aborted"
            usage.estimated = True
        if not stop:
            raise ProviderError("Stream ended without a completion marker")
        yield Completion(text, usage, stop)
