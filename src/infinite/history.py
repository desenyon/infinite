"""Cache-aware context management.

Between sweeps the history is append-only, so each request's prefix matches the previous one and
providers bill it at cache rates. When the estimate crosses `budget`, one sweep:
  1. replaces superseded observations (same stale_key observed again later) with a stub,
  2. drops all but the newest `max_images` images,
  3. trims old results (outside the last `keep_recent` turns) to their first/last lines,
  4. if still over target, folds the oldest turns into a zero-LLM progress log in the task message.
The sweep overshoots down to `target` (60% of budget) so the next several steps append cleanly.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import tokens
from .providers.base import Msg
from .tools import Image


@dataclass
class Block:
    index: int
    command: str
    text: str
    ok: bool = True
    images: list[Image] = field(default_factory=list)
    stale_key: str | None = None
    elided: bool = False

    def render(self) -> str:
        mark = "" if self.ok else " ✗"
        return f"[{self.index}{mark}] {self.text}" if "\n" not in self.text else f"[{self.index}{mark}]\n{self.text}"


@dataclass
class Turn:
    role: str
    text: str = ""
    blocks: list[Block] = field(default_factory=list)
    tail: str = ""

    def render(self) -> str:
        if self.role == "assistant":
            return self.text
        parts = [b.render() for b in self.blocks]
        if self.tail:
            parts.append(self.tail)
        return "\n".join(parts) if parts else "(ok)"

    def images(self) -> list[Image]:
        return [i for b in self.blocks for i in b.images]


class History:
    def __init__(self, task: str, budget: int = 24_000, keep_recent: int = 4, max_images: int = 1,
                 image_provider: str = "anthropic"):
        self.task = task
        self.progress: list[str] = []
        self.turns: list[Turn] = []
        self.budget = budget
        self.target = int(budget * 0.6)
        self.keep_recent = keep_recent
        self.max_images = max_images
        self.hard_images = max(max_images, 3)
        self.image_provider = image_provider
        self.sweeps = 0

    # ------------------------------------------------------------------ building
    def add_assistant(self, text: str):
        self.turns.append(Turn("assistant", text=text))

    def add_results(self, blocks: list[Block], tail: str = ""):
        self.turns.append(Turn("user", blocks=blocks, tail=tail))
        # Dropping an old image rewrites every cached token after it (1.25x) to save a cache read
        # (0.05-0.1x) per step, which rarely pays off. So images are pruned in sweeps, plus a hard
        # cap that keeps runaway screenshot loops bounded.
        if sum(len(t.images()) for t in self.turns) > self.hard_images:
            self._cap_images()

    def add_user(self, text: str):
        last = self.turns[-1] if self.turns else None
        if last and last.role == "user":  # keep roles alternating (a run can end on its results)
            last.tail = (last.tail + "\n" if last.tail else "") + text
        else:
            self.turns.append(Turn("user", tail=text))

    def seed_progress(self, lines: list[str]):
        self.progress.extend(lines)

    # ------------------------------------------------------------------ rendering
    def first_message(self) -> str:
        if not self.progress:
            return self.task
        return self.task + "\n\nProgress so far (earlier turns compacted):\n" + "\n".join(self.progress)

    def render(self) -> list[Msg]:
        msgs = [Msg("user", self.first_message())]
        for t in self.turns:
            msgs.append(Msg(t.role, t.render(), t.images()))
        return msgs

    def estimate(self) -> int:
        n = tokens.count(self.first_message())
        for t in self.turns:
            n += tokens.count(t.render()) + 4
            n += sum(tokens.image_tokens(i.width, i.height, self.image_provider) for i in t.images())
        return n

    # ------------------------------------------------------------------ compaction
    def _cap_images(self):
        seen = 0
        for t in reversed(self.turns):
            for b in t.blocks:
                if b.images:
                    if seen >= self.max_images:
                        b.images = []
                        b.text += " [image dropped]"
                    else:
                        seen += len(b.images)

    def maybe_compact(self) -> dict | None:
        before = self.estimate()
        if before <= self.budget:
            return None
        self.sweeps += 1
        old = self.turns[: max(len(self.turns) - self.keep_recent, 0)]
        # 1. superseded observations
        latest: dict[str, int] = {}
        for ti, t in enumerate(self.turns):
            for b in t.blocks:
                if b.stale_key:
                    latest[b.stale_key] = ti
        superseded = 0
        for ti, t in enumerate(self.turns):
            for b in t.blocks:
                if b.stale_key and latest[b.stale_key] > ti and not b.elided:
                    b.text, b.images, b.elided = "(superseded by a later observation)", [], True
                    superseded += 1
        self._cap_images()
        # 2. trim old outputs
        trimmed = 0
        for t in old:
            for b in t.blocks:
                if b.elided:
                    continue
                n = tokens.count(b.text)
                if n > 60:
                    lines = b.text.splitlines()
                    keep = lines[-3:] if not b.ok else lines[:2]
                    b.text = "\n".join(keep) + f"\n… ({n} tok elided)"
                    b.images, b.elided = [], True
                    trimmed += 1
        # 3. fold oldest turn pairs into the progress log
        folded = 0
        while self.estimate() > self.target and len(self.turns) > self.keep_recent + 1:
            a, u = self.turns[0], self.turns[1] if len(self.turns) > 1 else None
            if u and u.blocks:
                for b in u.blocks:
                    first = (b.command.splitlines() or [""])[0]
                    self.progress.append(f"{'✓' if b.ok else '✗'} {first[:140]}")
            else:
                self.progress.extend(f"· {l[:140]}" for l in a.text.splitlines()[:4] if l.strip())
            if u and u.tail and u.tail.startswith("[user]"):
                self.progress.append(u.tail[:300])
            self.turns = self.turns[2:]
            folded += 1
        return {"before": before, "after": self.estimate(), "superseded": superseded,
                "trimmed": trimmed, "folded_turns": folded}
