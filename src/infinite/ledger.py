"""Per-run token accounting, written as JSONL traces under .infinite/runs/ (the dashboard tails these)."""
from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict
from typing import Callable

from .providers.base import Usage

PREVIEW = 4000  # chars of each result kept in the trace


class Ledger:
    def __init__(self, root: str, task: str, provider: str, model: str, budget: int = 0,
                 cost_fn: Callable[[Usage], float | None] | None = None):
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        os.makedirs(root, exist_ok=True)
        self.path = os.path.join(root, f"{self.id}.jsonl")
        self.usage = Usage()
        self.steps = 0
        self.raw_obs = 0  # observation tokens before compression/diffing
        self.sent_obs = 0  # observation tokens actually placed in context
        self.cost_fn = cost_fn  # priced per step, so a mid-run model switch is billed correctly
        self.money = 0.0
        self.priced = provider == "native"
        self.unknown = False
        self.t0 = time.time()
        self._f = os.fdopen(os.open(self.path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w", buffering=1)  # line-buffered: tailers see whole events
        self._write({"type": "start", "task": task, "provider": provider, "model": model,
                     "budget": budget, "t": self.t0})

    def _write(self, rec: dict):
        rec.setdefault("t", time.time())
        self._f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")

    def cost(self) -> float | None:
        return self.money if self.priced and not self.unknown else None

    def step(self, usage: Usage, latency: float, actions: list[str], context_est: int,
             first_token: float = 0.0, stop: str | None = None, tail: str = ""):
        self.steps += 1
        self.usage = self.usage + usage
        c = self.cost_fn(usage) if self.cost_fn else None
        if c is None:
            self.unknown = True
        else:
            self.money += c
            self.priced = True
        self._write({"type": "step", "n": self.steps, "usage": asdict(usage), "latency": round(latency, 3),
                     "first_token": round(first_token, 3), "stop": stop, "actions": actions,
                     "context_est": context_est, "cost": self.cost(), "tail": tail})

    def result(self, index: int, command: str, ok: bool, sent: int, raw: int, text: str, verified=False):
        self._write({"type": "result", "step": self.steps + 1, "index": index, "command": command[:2000],
                     "ok": ok, "verified": verified, "tokens": sent, "raw_tokens": raw, "text": text[:PREVIEW]})

    def observation(self, raw: int, sent: int):
        self.raw_obs += max(raw, sent)
        self.sent_obs += sent

    def event(self, kind: str, **data):
        self._write({"type": kind, **data})

    def finish(self, status: str, answer: str):
        self._write({"type": "end", "status": status, "answer": answer, "usage": asdict(self.usage),
                     "raw_obs": self.raw_obs, "sent_obs": self.sent_obs, "steps": self.steps,
                     "cost": self.cost(), "elapsed": round(time.time() - self.t0, 2)})
        self._f.close()

    def summary(self) -> str:
        u = self.usage
        cache = f"{u.cache_read / u.prompt:.0%}" if u.prompt else "-"
        saved = self.raw_obs - self.sent_obs
        pct = f" ({pct_fmt(saved / self.raw_obs)})" if self.raw_obs else ""
        c = self.cost()
        money = f" · ${c:.4f}" if c is not None else ""
        return (f"steps {self.steps} · prompt {u.prompt:,} (cache hit {cache}) · output {u.output:,}{money} · "
                f"observations {self.sent_obs:,} sent of {self.raw_obs:,} raw, saved {saved:,}{pct}")


def pct_fmt(x: float) -> str:
    """Percent that never rounds a real remainder up to 100%."""
    p = x * 100
    return f"{p:.1f}%" if 99 < p < 100 or 0 < p < 1 else f"{p:.0f}%"


def load(path: str) -> list[dict]:
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass  # a line still being written
    return out


def summarize(events: list[dict]) -> dict:
    """Compact run summary for listings (works for runs still in progress)."""
    start = events[0] if events else {}
    end = next((e for e in reversed(events) if e.get("type") == "end"), None)
    steps = [e for e in events if e.get("type") == "step"]
    u = Usage()
    for s in steps:
        u = u + Usage(**s["usage"])
    if end and "usage" in end:
        u = Usage(**end["usage"])
    results = [e for e in events if e.get("type") == "result"]
    raw = sum(max(r["raw_tokens"], r["tokens"]) for r in results)
    sent = sum(r["tokens"] for r in results)
    cost = end.get("cost") if end else (steps[-1].get("cost") if steps else None)
    return {
        "task": start.get("task", ""), "model": start.get("model", ""), "provider": start.get("provider", ""),
        "budget": start.get("budget", 0), "t": start.get("t", 0),
        "status": end["status"] if end else "running", "answer": end.get("answer", "") if end else "",
        "steps": len(steps), "usage": asdict(u), "raw_obs": raw, "sent_obs": sent, "cost": cost,
        "elapsed": end.get("elapsed") if end else None,
        "replayed": any(e.get("type") == "macro_replay" and e.get("ok") for e in events),
    }
