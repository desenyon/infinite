"""ChatGPT plan access through OpenAI's public Responses API."""
from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Callable, Iterator

from .. import tokens
from .base import Completion, Msg, Provider, ProviderError, Usage, client as _client, stream_sse

if TYPE_CHECKING:
    import httpx

URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "auto"


class ChatGPT(Provider):
    name = "chatgpt"

    def __init__(self, model: str | None = None, token: Callable[[bool], dict] | None = None,
                 base_url: str = URL, client: httpx.Client | None = None):
        from .. import auth

        self.model = model or DEFAULT_MODEL
        self.token = token or (lambda force=False: auth.chatgpt_token(force))
        if base_url.rstrip("/") != URL:
            raise ValueError("ChatGPT uses only the public OpenAI endpoint")
        self.base = URL
        self.client = client or _client(600)

    def headers(self, force: bool = False) -> dict:
        t = self.token(force)
        return {"authorization": f"Bearer {t['access']}"}

    def build(self, system: str, msgs: list[Msg]) -> dict:
        items = []
        for m in msgs:
            kind = "output_text" if m.role == "assistant" else "input_text"
            content: list[dict] = [{"type": kind, "text": m.text}]
            if m.images and m.role == "user":
                content = [{"type": "input_image", "image_url": f"data:{i.media_type};base64,{i.data_b64}"}
                           for i in m.images] + content
            items.append({"type": "message", "role": m.role, "content": content})
        return {"model": self.model, "instructions": system, "input": items, "store": False, "stream": True}

    def choices(self):
        for force in (False, True):
            r = self.client.get(f"{URL}/models", headers=self.headers(force))
            if r.status_code != 401:
                break
        if r.status_code != 200:
            raise ProviderError(f"Cannot load ChatGPT models (HTTP {r.status_code})")
        return [{"id": m["slug"], "label": m.get("display_name") or m["slug"]}
                for m in r.json().get("models", []) if m.get("visibility") == "list" and m.get("slug")]

    def models(self):
        return [m["id"] for m in self.choices()]

    def stream(self, system: str, msgs: list[Msg], max_tokens: int = 1024,
               abort: threading.Event | None = None) -> Iterator[str | Completion]:
        body = self.build(system, msgs)
        if self.model == "auto":
            models = self.models()
            if not models:
                raise ProviderError("No eligible ChatGPT model. Check plan access.")
            body["model"] = self.model = models[0]
        parts: list[str] = []
        usage, stop = None, None
        for attempt in (0, 1):
            messages = {}
            selected = None
            try:
                for ev, d in stream_sse(self.client, f"{self.base}/responses", body, self.headers(attempt == 1), abort, attempts=1):
                    kind = d.get("type") or ev
                    # Progress messages can contain complete commands, even copies
                    # of the final batch. Never feed them to the command parser.
                    if kind in {"response.output_item.added", "response.output_item.done"}:
                        item = d.get("item") or {}
                        if item.get("type") == "message":
                            index = d.get("output_index", item.get("id", 0))
                            phase = item.get("phase")
                            if index in messages and messages[index] != phase:
                                raise ProviderError("ChatGPT message phase changed")
                            messages[index] = phase
                    elif kind == "response.output_text.delta":
                        index = d.get("output_index", d.get("item_id", 0))
                        if messages and index not in messages:
                            raise ProviderError("Unrecognized ChatGPT message")
                        if messages.get(index) not in (None, "final_answer"):
                            continue
                        if selected is not None and selected != index:
                            raise ProviderError("Multiple ChatGPT answers in one turn")
                        selected = index
                        piece = d.get("delta") or ""
                        if piece:
                            parts.append(piece)
                            yield piece
                    elif kind == "response.incomplete":
                        raise ProviderError("Incomplete response. Check current results before continuing.")
                    elif kind == "response.completed":
                        resp = d.get("response") or {}
                        if resp.get("usage"):
                            usage = _usage(resp["usage"])
                        if messages and selected is None:
                            raise ProviderError("ChatGPT returned no final answer")
                        stop = "end_turn"
                        break  # terminal event, do not wait for TCP EOF
                    elif kind in ("response.failed", "error"):
                        err = (d.get("response") or {}).get("error") or d.get("error") or d
                        raise ProviderError(f"ChatGPT: {err.get('message') if isinstance(err, dict) else err}")
                break
            except ProviderError as e:
                if attempt == 0 and not parts and "HTTP 401" in str(e):
                    continue  # access token rejected: refresh once and retry
                raise
        text = "".join(parts)
        if not stop and not (abort and abort.is_set()):
            raise ProviderError("ChatGPT stream ended without response.completed")
        if usage is None:
            usage = Usage(tokens.count(system) + sum(tokens.count(m.text) for m in msgs), tokens.count(text), estimated=True)
        if abort is not None and abort.is_set():
            stop = "aborted"
        yield Completion(text, usage, stop)


def _usage(u: dict) -> Usage:
    cached = (u.get("input_tokens_details") or {}).get("cached_tokens") or 0
    return Usage(max((u.get("input_tokens") or 0) - cached, 0), u.get("output_tokens") or 0, cached, 0)
