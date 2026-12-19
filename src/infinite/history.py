"""Cache-aware context management.

Between sweeps the history is append-only, so each request's prefix matches the previous one and
providers bill it at cache rates. When the estimate crosses `budget`, one sweep:
  1. replaces superseded observations (same stale_key observed again later) with a stub,
  2. drops all but the newest `max_images` images,
  3. trims old results (outside the last `keep_recent` turns) to their first/last lines,
  4. if still over target, folds the oldest turns into a zero-LLM progress log in the task message.
The target is soft. Preserve the task, user instructions and recent turns even if they exceed it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import tokens
from .compress import clip_line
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
    # Owned by History. Invalidate on edits, never cache user data globally.
    cost: int | None = field(default=None, init=False, repr=False, compare=False)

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
        self.keep_recent = max(0, keep_recent)
        self.max_images = max(0, max_images)
        self.hard_images = max(max_images, 3) if self.max_images else 0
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
        if any(b.images for b in blocks) and sum(
                len(b.images) for t in self.turns for b in t.blocks) > self.hard_images:
            self._cap_images()

    def add_user(self, text: str):
        last = self.turns[-1] if self.turns else None
        if last is None:
            # An interrupted first request can have no assistant turn yet.
            self.task = self.first_message() + "\n" + text
            self.progress.clear()
        elif last.role == "user":  # keep roles alternating (a run can end on its results)
            last.cost = None
            last.tail = (last.tail + "\n" if last.tail else "") + text
        else:
            self.turns.append(Turn("user", tail=text))
        # Direct native operations finish without a model step or sweep.
        # Check before the next request can send their accumulated history.
        self.maybe_compact()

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

    def _turn_cost(self, turn: Turn) -> int:
        if turn.cost is None:
            turn.cost = tokens.count(turn.render()) + 4 + sum(
                tokens.image_tokens(i.width, i.height, self.image_provider)
                for b in turn.blocks for i in b.images
            )
        return turn.cost

    def estimate(self) -> int:
        return tokens.count(self.first_message()) + sum(map(self._turn_cost, self.turns))

    # ------------------------------------------------------------------ compaction
    def _cap_images(self):
        remaining = self.max_images
        for t in reversed(self.turns):
            for b in reversed(t.blocks):
                if len(b.images) > remaining:
                    b.images = b.images[-remaining:] if remaining else []
                    b.text += " [older images dropped]" if remaining else " [image dropped]"
                    t.cost = None
                remaining -= len(b.images)

    def maybe_compact(self) -> dict | None:
        before = self.estimate()
        if before <= self.budget:
            return None
        self.sweeps += 1
        old = self.turns[: max(len(self.turns) - self.keep_recent, 0)]
        # A diff needs the previous snapshot. Neither it nor an error
        # constitutes a replacement, even within a multi-command batch.
        replaced = set()
        superseded = 0
        for t in reversed(self.turns):
            for b in reversed(t.blocks):
                if not b.stale_key or not b.ok or b.elided:
                    continue
                # File ranges may share the same start offset. OCR and
                # screenshots also share a key despite different evidence.
                key = (b.stale_key, b.command if b.stale_key.startswith("read:") else "", bool(b.images))
                if key in replaced:
                    b.text, b.images, b.elided = "(stale)", [], True
                    t.cost = None
                    superseded += 1
                elif "[diff vs last " not in b.text and " screen diff]" not in b.text:
                    replaced.add(key)
        self._cap_images()
        trimmed = 0
        for t in old:
            for b in t.blocks:
                if b.elided or b.images:
                    continue
                original = tokens.count(b.text)
                if original <= 60:
                    continue
                # A single minified line can be larger than the entire budget.
                lines = b.text.splitlines()
                keep = lines[:1] + lines[-2:] if len(lines) > 3 else lines
                summary = clip_line("\n".join(keep), 160) + " [trimmed]"
                if tokens.count(summary) < original:
                    b.text, b.elided = summary, True
                    t.cost = None
                    trimmed += 1
        folded = self._fold()
        return {"before": before, "after": self.estimate(), "superseded": superseded,
                "trimmed": trimmed, "folded_turns": folded}

    def _fold(self) -> int:
        # Subtract whole turn costs. Recount the combined progress only at
        # the target boundary, since tokens can merge across line breaks.
        end = len(self.turns) - self.keep_recent
        removed = 0
        remaining = sum(map(self._turn_cost, self.turns))
        progress = tokens.count(self.first_message())
        while removed + 2 <= end:
            if remaining + progress <= self.target:
                progress = tokens.count(self.first_message())
                if remaining + progress <= self.target:
                    break
            a, u = self.turns[removed:removed + 2]
            if a.role != "assistant" or u.role != "user":
                break
            start = len(self.progress)
            if u.blocks:
                for b in u.blocks:
                    first = b.command.partition("\n")[0]
                    self.progress.append(f"{'✓' if b.ok else '✗'} {first[:140]}")
            else:
                self.progress.extend(f"· {line[:140]}" for line in a.text.splitlines()[:4] if line.strip())
            # User clarifications, follow-ups and stop instructions can be
            # appended after a failure note. Never truncate them to make room.
            if u.tail:
                self.progress.append(u.tail)
            remaining -= self._turn_cost(a) + self._turn_cost(u)
            progress += sum(tokens.count(line) + 1 for line in self.progress[start:])
            removed += 2
        del self.turns[:removed]
        return removed // 2
