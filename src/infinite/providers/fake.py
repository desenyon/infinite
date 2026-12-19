"""Scripted provider for tests and offline demos. Usage is estimated from text length."""
from __future__ import annotations

from typing import Callable

from .. import tokens
from .base import Completion, Msg, Provider, Usage


class Fake(Provider):
    name = "fake"

    def __init__(self, script: list[str] | Callable[[list[Msg]], str], chunk: int = 0, delay: float = 0.0):
        self.model = "fake"
        self.chunk, self.delay = chunk, delay
        self.script = script
        self.calls: list[tuple[str, list[Msg]]] = []
        self._prefix: list[tuple[str, str]] = []
        self._prefix_tokens = 0

    def complete(self, system: str, msgs: list[Msg], max_tokens: int = 1024) -> Completion:
        self.calls.append((system, list(msgs)))
        if callable(self.script):
            text = self.script(msgs)
        else:
            text = self.script[len(self.calls) - 1] if len(self.calls) <= len(self.script) else "done out of script"
        prompt = tokens.count(system) + sum(tokens.count(m.text) for m in msgs)
        # Simulate provider prefix caching so demos and tests show cache behaviour.
        key = [("system", system)] + [(m.role, m.text) for m in msgs]
        cached = self._prefix_tokens if self._prefix and key[: len(self._prefix)] == self._prefix else 0
        self._prefix, self._prefix_tokens = key, prompt
        return Completion(text, Usage(0, tokens.count(text), cached, prompt - cached), "end_turn")

    def stream(self, system, msgs, max_tokens=1024, abort=None):
        c = self.complete(system, msgs, max_tokens)
        if not self.chunk:
            yield c.text
            yield c
            return
        import time

        sent = []
        for i in range(0, len(c.text), self.chunk):
            if abort is not None and abort.is_set():
                u = c.usage
                c = Completion("".join(sent), Usage(u.input, tokens.count("".join(sent)), u.cache_read, u.cache_write),
                               "aborted")
                break
            piece = c.text[i : i + self.chunk]
            sent.append(piece)
            yield piece
            if self.delay:
                time.sleep(self.delay)
        yield c
