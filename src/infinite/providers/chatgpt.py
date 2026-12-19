"""ChatGPT subscription: the Codex backend's Responses API, signed in with the Codex PKCE flow.

Requests count against the user's ChatGPT plan. A stable session id goes in `prompt_cache_key`
and the `session_id` header so the append-only history keeps hitting the prefix cache.
"""
from __future__ import annotations

import threading
import uuid
from typing import TYPE_CHECKING, Callable, Iterator

from .. import tokens
from .base import Completion, Msg, Provider, ProviderError, Usage, client as _client, stream_sse

if TYPE_CHECKING:
    import httpx

URL = "https://chatgpt.com/backend-api/codex"
DEFAULT_MODEL = "gpt-6.1-sol"


class ChatGPT(Provider):
    name = "chatgpt"

    def __init__(self, model: str | None = None, token: Callable[[bool], dict] | None = None,
                 base_url: str = URL, client: httpx.Client | None = None, effort: str = "low"):
        from .. import auth

        self.model = model or DEFAULT_MODEL
        self.token = token or (lambda force=False: auth.chatgpt_token(force))
        self.base = base_url.rstrip("/")
        self.client = client or _client(600)
        self.session = str(uuid.uuid4())
        self.effort = effort

    def headers(self, force: bool = False) -> dict:
        t = self.token(force)
        return {
            "authorization": f"Bearer {t['access']}",
            "chatgpt-account-id": t["account"],
            "openai-beta": "responses=experimental",
            "originator": "codex_cli_rs",
            "session_id": self.session,
            "accept": "text/event-stream",
            "content-type": "application/json",
        }

    def build(self, system: str, msgs: list[Msg]) -> dict:
        items = []
        for m in msgs:
            kind = "output_text" if m.role == "assistant" else "input_text"
            content: list[dict] = [{"type": kind, "text": m.text}]
            if m.images and m.role == "user":
                content = [{"type": "input_image", "image_url": f"data:{i.media_type};base64,{i.data_b64}"}
                           for i in m.images] + content
            items.append({"type": "message", "role": m.role, "content": content})
        return {"model": self.model, "instructions": system, "input": items, "store": False, "stream": True,
                "reasoning": {"effort": self.effort, "summary": "auto"}, "text": {"verbosity": "low"},
                "include": [], "prompt_cache_key": self.session}

    def models(self) -> list[str]:
        r = self.client.get(f"{self.base}/models", params={"client_version": "1.0.0"}, headers=self.headers())
        if r.status_code >= 400:
            return []
        data = r.json()
        rows = data.get("models") or data.get("data") or []
        return [m.get("slug") or m.get("id") for m in rows if isinstance(m, dict)]

    def prewarm(self, system: str) -> Usage | None:
        self.headers()  # refreshes an expiring token off the critical path
        self.client.get(f"{self.base}/models", params={"client_version": "1.0.0"}, headers=self.headers())
        return None

    def stream(self, system: str, msgs: list[Msg], max_tokens: int = 1024,
               abort: threading.Event | None = None) -> Iterator[str | Completion]:
        body = self.build(system, msgs)
        parts: list[str] = []
        usage, stop = None, None
        for attempt in (0, 1):
            try:
                for ev, d in stream_sse(self.client, f"{self.base}/responses", body, self.headers(attempt == 1), abort):
                    kind = d.get("type") or ev
                    if kind == "response.output_text.delta":
                        piece = d.get("delta") or ""
                        if piece:
                            parts.append(piece)
                            yield piece
                    elif kind in ("response.completed", "response.incomplete"):
                        resp = d.get("response") or {}
                        usage = _usage(resp.get("usage") or {})
                        stop = "end_turn" if kind == "response.completed" else \
                            ((resp.get("incomplete_details") or {}).get("reason") or "incomplete")
                    elif kind in ("response.failed", "error"):
                        err = (d.get("response") or {}).get("error") or d.get("error") or d
                        raise ProviderError(f"ChatGPT: {err.get('message') if isinstance(err, dict) else err}")
                break
            except ProviderError as e:
                if attempt == 0 and not parts and "HTTP 401" in str(e):
                    continue  # access token rejected: refresh once and retry
                raise
        text = "".join(parts)
        if usage is None:
            usage = Usage(tokens.count(system) + sum(tokens.count(m.text) for m in msgs), tokens.count(text))
        if abort is not None and abort.is_set():
            stop = "aborted"
        yield Completion(text, usage, stop)


def _usage(u: dict) -> Usage:
    cached = (u.get("input_tokens_details") or {}).get("cached_tokens") or 0
    return Usage(max((u.get("input_tokens") or 0) - cached, 0), u.get("output_tokens") or 0, cached, 0)
