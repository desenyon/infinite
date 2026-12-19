"""Claude Messages API with prompt caching tuned for an append-only history.

Breakpoints: the system prompt (stable for the whole run) and the last block of the newest message.
Because history only grows between compaction sweeps, every step reads the previous step's prefix
from cache (billed at a fraction of input) and writes only the new suffix.
"""
from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Iterator

from .. import tokens
from .base import Completion, Msg, Provider, ProviderError, Usage, client as _client, post_json, stream_sse

if TYPE_CHECKING:
    import httpx


class Anthropic(Provider):
    name = "anthropic"

    def __init__(self, model: str, api_key: str, base_url: str = "https://api.anthropic.com",
                 client: httpx.Client | None = None, cache_ttl: str = "5m"):
        self.model = model
        self.cache = {"type": "ephemeral"} if cache_ttl == "5m" else {"type": "ephemeral", "ttl": cache_ttl}
        self.url = base_url.rstrip("/") + "/v1/messages"
        self.headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01",
                        "content-type": "application/json"}
        self.client = client or _client(300)

    def build(self, system: str, msgs: list[Msg], max_tokens: int) -> dict:
        out = []
        for m in msgs:
            content: list[dict] = []
            for img in m.images:
                content.append({"type": "image", "source": {"type": "base64", "media_type": img.media_type,
                                                            "data": img.data_b64}})
            content.append({"type": "text", "text": m.text or "(empty)"})
            out.append({"role": m.role, "content": content})
        if out:
            out[-1]["content"][-1]["cache_control"] = self.cache
        return {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": self.cache}],
            "messages": out,
        }

    def prewarm(self, system: str) -> Usage:
        """One-token call that writes the system prompt to the cache. The run's first request then
        reads it (0.1x input on 5.x) instead of writing it, so the warm-up roughly pays for itself
        and the first step's time to first token drops."""
        return self.complete(system, [Msg("user", "ready?")], 1).usage

    def complete(self, system: str, msgs: list[Msg], max_tokens: int = 1024) -> Completion:
        data = post_json(self.client, self.url, self.build(system, msgs, max_tokens), self.headers)
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        u = data.get("usage", {})
        usage = Usage(u.get("input_tokens", 0), u.get("output_tokens", 0),
                      u.get("cache_read_input_tokens", 0) or 0, u.get("cache_creation_input_tokens", 0) or 0)
        return Completion(text, usage, data.get("stop_reason"))

    def stream(self, system: str, msgs: list[Msg], max_tokens: int = 1024,
               abort: threading.Event | None = None) -> Iterator[str | Completion]:
        body = self.build(system, msgs, max_tokens)
        body["stream"] = True
        usage, parts, stop = Usage(), [], None
        for _, d in stream_sse(self.client, self.url, body, self.headers, abort):
            t = d.get("type")
            if t == "content_block_delta" and d.get("delta", {}).get("type") == "text_delta":
                parts.append(d["delta"]["text"])
                yield d["delta"]["text"]
            elif t in ("message_start", "message_delta"):
                u = (d.get("message") or {}).get("usage") if t == "message_start" else d.get("usage")
                if u:
                    usage.input = u.get("input_tokens", usage.input) or usage.input
                    usage.cache_read = u.get("cache_read_input_tokens", usage.cache_read) or usage.cache_read
                    usage.cache_write = u.get("cache_creation_input_tokens", usage.cache_write) or usage.cache_write
                    usage.output = u.get("output_tokens", usage.output) or usage.output
                stop = (d.get("delta") or {}).get("stop_reason") or stop
            elif t == "error":
                raise ProviderError(str(d.get("error")))
        text = "".join(parts)
        if abort is not None and abort.is_set():
            stop = "aborted"
            usage.estimated = True
            usage.output = max(usage.output, tokens.count(text))
        if not stop:
            raise ProviderError("Stream ended without a completion marker")
        yield Completion(text, usage, stop)
