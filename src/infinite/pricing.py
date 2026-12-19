"""USD per million tokens: (input, cache write 5m, cache write 1h, cache read, output).

Claude prices from platform.claude.com/docs/en/build-with-claude/prompt-caching (Dec 2026).
Other vendors change often; set INFINITE_PRICE="in,write,read,out" to price any model.
"""
from __future__ import annotations

import os

from .providers.base import Usage

CLAUDE = {
    "claude-fable-5-2": (8, 10, 16, 0.20, 40),
    "claude-fable-5-1": (10, 12.5, 20, 0.25, 50),
    "claude-fable-5": (10, 12.5, 20, 1, 50),
    "claude-opus-5-5": (4, 5, 8, 0.20, 20),
    "claude-opus-5": (5, 6.25, 10, 0.50, 25),
    "claude-sonnet-5-5": (2, 2.5, 4, 0.10, 10),
    "claude-sonnet-5": (2, 2.5, 4, 0.20, 10),
    "claude-haiku-5-5": (0.10, 0.125, 0.20, 0.01, 0.50),
    "claude-opus-4-8": (5, 6.25, 10, 0.50, 25),
    "claude-sonnet-4-6": (3, 3.75, 6, 0.30, 15),
    "claude-haiku-4-5": (1, 1.25, 2, 0.10, 5),
}


def rates(model: str, ttl: str = "5m") -> tuple[float, float, float, float] | None:
    """(input, cache_write, cache_read, output) per MTok, or None if unknown."""
    env = os.environ.get("INFINITE_PRICE")
    if env:
        a, b, c, d = (float(x) for x in env.split(","))
        return a, b, c, d
    m = model.split("/")[-1].replace(".", "-")
    best = max((k for k in CLAUDE if m.startswith(k)), key=len, default=None)
    if not best:
        return None
    i, w5, w1, r, o = CLAUDE[best]
    return i, (w1 if ttl == "1h" else w5), r, o


def cost(model: str, u: Usage, ttl: str = "5m") -> float | None:
    r = rates(model, ttl)
    if r is None:
        return None
    i, w, c, o = r
    return (u.input * i + u.cache_write * w + u.cache_read * c + u.output * o) / 1e6
