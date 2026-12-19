"""ChatGPT plan access through OpenAI's public Responses API."""
from __future__ import annotations

import threading
import time
from contextlib import closing
from typing import TYPE_CHECKING, Callable, Iterator

from .. import tokens
from .base import Completion, Msg, Provider, ProviderError, ProviderHTTPError, Usage, client as _client, stream_sse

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
        self.client = client or _client(600)
        self._model_lock = threading.Lock()
        self._catalog: list[dict] = []
        self._expires = 0.0

    def headers(self, force: bool = False) -> dict:
        t = self.token(force)
        access = t.get("access") if isinstance(t, dict) else None
        if (not isinstance(access, str) or not access or not access.isascii()
                or not access.isprintable() or " " in access):
            raise ProviderError("Missing or invalid ChatGPT login. Reconnect in Settings.")
        return {"authorization": f"Bearer {access}"}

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

    def choices(self, abort: threading.Event | None = None) -> list[dict]:
        # The host scopes this provider to one account. Share catalog lookups
        # between Settings and automatic selection, never the access token.
        while not self._model_lock.acquire(timeout=0.05):
            if abort is not None and abort.is_set():
                return []
        try:
            if abort is not None and abort.is_set():
                return []
            if time.monotonic() >= self._expires:
                self._catalog = self._fetch_models(abort)
                if self._catalog:
                    self._expires = time.monotonic() + 60
            return [entry.copy() for entry in self._catalog]
        finally:
            self._model_lock.release()

    def _fetch_models(self, abort: threading.Event | None):
        import httpx

        for force in (False, True):
            if abort is not None and abort.is_set():
                return []
            headers = self.headers(force)
            if abort is not None and abort.is_set():
                return []
            try:
                r = self.client.get(f"{URL}/models", headers=headers, follow_redirects=False, timeout=15)
            except httpx.TransportError as exc:
                raise ProviderError("Cannot load ChatGPT models. Check your connection.") from exc
            if r.status_code != 401:
                break
        if r.status_code != 200:
            raise ProviderHTTPError(r, include_body=False)
        try:
            payload = r.json()
        except ValueError as exc:
            raise ProviderError("Invalid ChatGPT model catalog") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
            raise ProviderError("Invalid ChatGPT model catalog")
        models = {}
        for m in payload["models"]:
            if not isinstance(m, dict) or m.get("visibility") != "list":
                continue
            slug = m.get("slug")
            if not isinstance(slug, str) or not slug or not slug.isprintable() or slug.strip() != slug:
                continue
            label = m.get("display_name")
            models.setdefault(slug, label if isinstance(label, str) and label.strip() and label.isprintable() else slug)
        return [{"id": slug, "label": label} for slug, label in models.items()]

    def models(self):
        return [m["id"] for m in self.choices()]

    def stream(self, system: str, msgs: list[Msg], max_tokens: int = 1024,
               abort: threading.Event | None = None) -> Iterator[str | Completion]:
        if abort is not None and abort.is_set():
            yield Completion("", Usage(), "aborted")
            return
        if self.model == "auto":
            choices = self.choices(abort)
            if abort is not None and abort.is_set():
                yield Completion("", Usage(), "aborted")
                return
            if not choices:
                raise ProviderError("No eligible ChatGPT model. Check plan access.")
            self.model = choices[0]["id"]
        body = self.build(system, msgs)
        parts: list[str] = []
        for force in (False, True):
            if abort is not None and abort.is_set():
                yield Completion("", Usage(), "aborted")
                return
            headers = self.headers(force)
            if abort is not None and abort.is_set():
                yield Completion("", Usage(), "aborted")
                return
            # No replay on disconnect, rate limit or stream error. Only a
            # rejected HTTP request (before the event stream) may refresh.
            try:
                events = stream_sse(self.client, f"{URL}/responses", body, headers, abort,
                                    attempts=1, include_error_body=False)
                with closing(events):
                    response = yield from _read_turn(events, parts)
            except ProviderHTTPError as exc:
                if not force and exc.status == 401 and not parts:
                    continue
                raise
            break
        text = "".join(parts)
        if abort is not None and abort.is_set():
            reported = response.get("usage") if isinstance(response, dict) else None
            yield Completion(text, _usage(reported, system, msgs, text), "aborted")
            return
        if response is None:
            raise ProviderError("ChatGPT stream ended without response.completed")
        _check_answer(response, text)
        yield Completion(text, _usage(response.get("usage"), system, msgs, text), "end_turn")


def _index(event, item_id):
    if item_id is not None and (not isinstance(item_id, str) or not item_id):
        raise ProviderError("Invalid ChatGPT item ID")
    if "output_index" not in event:
        return item_id or 0
    index = event["output_index"]
    if type(index) is not int or index < 0:
        raise ProviderError("Invalid ChatGPT output index")
    return index


def _read_turn(events, parts: list[str]):
    messages = {}
    selected = None
    sequence = -1
    for ev, d in events:
        kind = d.get("type") or ev
        if not isinstance(kind, str):
            raise ProviderError("Missing ChatGPT event type")
        if "sequence_number" in d:
            n = d["sequence_number"]
            if type(n) is not int or n <= sequence:
                raise ProviderError("Out-of-order ChatGPT stream")
            sequence = n
        # Progress messages can contain complete commands, even copies of
        # the final batch. Never feed them to the command parser.
        if kind in {"response.output_item.added", "response.output_item.done"}:
            item = d.get("item")
            if not isinstance(item, dict):
                raise ProviderError("Invalid ChatGPT output item")
            if item.get("type") == "message":
                index = _index(d, item.get("id"))
                identity = (item.get("id"), item.get("phase"))
                if index in messages and messages[index] != identity:
                    raise ProviderError("ChatGPT message identity or phase changed")
                if selected == index and identity[1] not in (None, "final_answer"):
                    raise ProviderError("ChatGPT relabeled answer as progress")
                messages[index] = identity
        elif kind == "response.output_text.delta":
            index = _index(d, d.get("item_id"))
            if messages and index not in messages:
                raise ProviderError("Unrecognized ChatGPT message")
            item_id, phase = messages.get(index, (None, None))
            if item_id is not None and d.get("item_id", item_id) != item_id:
                raise ProviderError("ChatGPT message identity changed")
            if phase not in (None, "final_answer"):
                continue
            if selected is not None and selected != index:
                raise ProviderError("Multiple ChatGPT answers in one turn")
            selected = index
            piece = d.get("delta")
            if not isinstance(piece, str):
                raise ProviderError("Invalid ChatGPT text delta")
            if piece:
                parts.append(piece)
                yield piece
        elif kind == "response.incomplete":
            raise ProviderError("Incomplete response. Check current results before continuing.")
        elif kind == "response.completed":
            return d.get("response")  # terminal event, do not wait for TCP EOF
        elif kind in ("response.failed", "error"):
            raise ProviderError("ChatGPT could not complete the request. Check plan access and limits.")


def _check_answer(response, text):
    if (not isinstance(response, dict) or response.get("status", "completed") != "completed"
            or response.get("error") or response.get("incomplete_details")):
        raise ProviderError("Invalid ChatGPT completion")
    if not text.strip():
        raise ProviderError("ChatGPT returned no final answer")
    if "output" not in response:
        return  # some responses only report usage
    output = response["output"]
    if not isinstance(output, list):
        raise ProviderError("Invalid ChatGPT output")
    # If the server supplies the final snapshot, it must match the deltas
    # exactly before a pending mutation can run.
    answers = [item for item in output if isinstance(item, dict) and item.get("type") == "message"
               and item.get("phase") in (None, "final_answer")]
    if len(answers) != 1 or answers[0].get("status", "completed") != "completed":
        raise ProviderError("Missing or ambiguous ChatGPT answer")
    content = answers[0].get("content")
    if not isinstance(content, list) or not all(isinstance(c, dict) and c.get("type") == "output_text"
                                                and isinstance(c.get("text"), str) for c in content):
        raise ProviderError("Unexpected ChatGPT answer content")
    if "".join(c["text"] for c in content) != text:
        raise ProviderError("ChatGPT answer differs from streamed text")


def _usage(u, system: str, msgs: list[Msg], text: str) -> Usage:
    """Keep confirmed counts. Estimate only missing fields, including sent images."""
    u = u if isinstance(u, dict) else {}
    prompt, output = u.get("input_tokens"), u.get("output_tokens")
    details = u.get("input_tokens_details")
    cached = details.get("cached_tokens", 0) if isinstance(details, dict) else 0
    estimated = details is not None and not isinstance(details, dict)
    if type(prompt) is not int or prompt < 0:
        prompt = tokens.count(system) + sum(tokens.count(m.text) for m in msgs)
        prompt += sum(tokens.image_tokens(i.width, i.height, "openai")
                      for m in msgs if m.role == "user" for i in m.images)
        estimated = True
    if type(output) is not int or output < 0:
        output = tokens.count(text)
        estimated = True
    if type(cached) is not int or not 0 <= cached <= prompt:
        cached = 0
        estimated = True
    return Usage(prompt - cached, output, cached, 0, estimated)
