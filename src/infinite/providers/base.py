from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    import httpx

from ..tools import Image


@dataclass
class Usage:
    input: int = 0  # uncached prompt tokens
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0

    estimated: bool = False

    @property
    def prompt(self) -> int:
        return self.input + self.cache_read + self.cache_write

    def __add__(self, o: "Usage") -> "Usage":
        return Usage(self.input + o.input, self.output + o.output,
                     self.cache_read + o.cache_read, self.cache_write + o.cache_write, self.estimated or o.estimated)


@dataclass
class Msg:
    role: str  # user | assistant
    text: str
    images: list[Image] = field(default_factory=list)


@dataclass
class Completion:
    text: str
    usage: Usage
    stop: str | None = None


class ProviderError(RuntimeError):
    pass


class Provider:
    name = "base"
    model = ""

    def complete(self, system: str, msgs: list[Msg], max_tokens: int = 1024) -> Completion:
        out = None
        for item in self.stream(system, msgs, max_tokens):
            if isinstance(item, Completion):
                out = item
        assert out is not None
        return out

    def prewarm(self, system: str) -> Usage | None:
        """Get the first real call off to a hot start while the user is still typing: open the
        connection and, where the backend supports it, put the system prompt in the prefix cache
        (or load a local model into memory). Default: nothing to warm."""
        return None

    def stream(self, system: str, msgs: list[Msg], max_tokens: int = 1024,
               abort: threading.Event | None = None) -> Iterator[str | Completion]:
        """Yield text deltas, then exactly one Completion. Setting `abort` closes the connection
        early: generation stops and no further output tokens are billed."""
        c = self.complete(system, msgs, max_tokens)
        yield c.text
        yield c


RETRY = (408, 409, 429, 500, 502, 503, 504, 529)


def stream_sse(client: "httpx.Client", url: str, body: dict, headers: dict,
               abort: threading.Event | None = None, attempts: int = 4) -> Iterator[tuple[str | None, dict]]:
    """POST and yield (event, data) from a server-sent-event stream. Retries only before the
    first event, so a retry never duplicates output."""
    import httpx

    delay = 2.0
    for i in range(attempts):
        if abort is not None and abort.is_set():
            return
        started = False
        try:
            with client.stream("POST", url, json=body, headers=headers) as r:
                if r.status_code in RETRY and i < attempts - 1:
                    r.read()
                    (abort or threading.Event()).wait(min(float(r.headers.get("retry-after", delay) or delay), 60))
                    delay *= 2
                    continue
                if r.status_code >= 400:
                    r.read()
                    raise ProviderError(f"HTTP {r.status_code}: {r.text[:500]}")
                event, fields = None, []
                for line in r.iter_lines():
                    if abort is not None and abort.is_set():
                        return
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        fields.append(line[5:].removeprefix(" "))
                    elif not line:
                        if fields:
                            data = "\n".join(fields)
                            if data == "[DONE]":
                                return
                            try:
                                payload = json.loads(data)
                            except json.JSONDecodeError as exc:
                                raise ProviderError("Malformed stream event") from exc
                            if not isinstance(payload, dict) or "\ufffd" in data:
                                raise ProviderError("Invalid stream payload")
                            started = True
                            yield event, payload
                        event, fields = None, []
                if fields and fields != ["[DONE]"]:
                    raise ProviderError("Truncated stream event")
                return
        except httpx.TransportError as e:
            if started or i == attempts - 1:
                raise ProviderError(f"network error: {e}") from e
            (abort or threading.Event()).wait(delay)
            delay *= 2
    raise ProviderError("exhausted retries")


def client(read_timeout: float):
    import httpx  # deferred: ~40ms of CLI startup

    # Long keep-alive: a prewarmed or previous run's TLS connection is reused by the next call.
    return httpx.Client(timeout=httpx.Timeout(read_timeout, connect=15), http2=False,
                        limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=240))


def post_json(client: "httpx.Client", url: str, body: dict, headers: dict, attempts: int = 4) -> dict:
    import httpx

    delay = 2.0
    for i in range(attempts):
        try:
            r = client.post(url, json=body, headers=headers)
        except httpx.TransportError as e:
            if i == attempts - 1:
                raise ProviderError(f"network error: {e}") from e
            time.sleep(delay)
            delay *= 2
            continue
        if r.status_code in (408, 409, 429, 500, 502, 503, 504, 529) and i < attempts - 1:
            wait = float(r.headers.get("retry-after", delay) or delay)
            time.sleep(min(wait, 60))
            delay *= 2
            continue
        if r.status_code >= 400:
            raise ProviderError(f"HTTP {r.status_code}: {r.text[:500]}")
        return r.json()
    raise ProviderError("exhausted retries")
