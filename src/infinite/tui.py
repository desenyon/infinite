"""Live terminal UI: streaming commands, per-command status, animated token meters.

Finished steps are printed into scrollback; only the active step and the status bar stay live.
Numbers ease toward their targets and bars use eighth-blocks, so meters glide instead of jumping.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from rich.console import Console, Group
from rich.live import Live
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

from .ledger import pct_fmt
from .providers.base import Usage

ACCENT = "#8B9DFF"
CACHED = "#2DD4BF"
WRITE = "#A78BFA"
OUTPUT = "#F5A524"
OK = "#3DD68C"
ERR = "#FF6B6B"
DIM = "#6B7280"
FAINT = "#3F444D"
TEXT = "#E5E7EB"
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
EIGHTHS = " ▏▎▍▌▋▊▉█"
SPARK = "▁▂▃▄▅▆▇█"


def human(n: float) -> str:
    n = float(n)
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}M"
    if n >= 10_000:
        return f"{n / 1e3:.0f}k"
    if n >= 1_000:
        return f"{n / 1e3:.1f}k"
    return f"{n:.0f}"


def bar(segments: list[tuple[float, str]], total: float, width: int) -> Text:
    """Stacked bar with sub-cell resolution. segments: (value, colour)."""
    t = Text()
    cells_used = 0.0
    for value, colour in segments:
        if total <= 0 or value <= 0:
            continue
        cells = min(value / total * width, width - cells_used)
        full = int(cells)
        frac = int((cells - full) * 8)
        t.append("█" * full, style=colour)
        if frac and cells_used + full < width:
            t.append(EIGHTHS[frac], style=colour)
            cells_used += 1
        cells_used += full
    pad = width - int(cells_used)
    if pad > 0:
        t.append("─" * pad, style=FAINT)
    return t


def spark(values: list[float], width: int = 12) -> Text:
    vals = values[-width:]
    if not vals:
        return Text("")
    hi = max(vals) or 1
    return Text("".join(SPARK[min(7, int(v / hi * 7.99))] for v in vals), style=ACCENT)


@dataclass
class Tween:
    value: float = 0.0
    target: float = 0.0

    def set(self, v: float):
        self.target = float(v)

    def tick(self, rate: float = 0.28) -> float:
        d = self.target - self.value
        self.value = self.target if abs(d) < 0.5 else self.value + d * rate
        return self.value


@dataclass
class ActionView:
    index: int
    command: str
    t0: float = field(default_factory=time.monotonic)
    status: str = "running"  # running | ok | err
    tokens: int = 0
    raw: int = 0
    dt: float = 0.0
    preview: list[str] = field(default_factory=list)
    images: int = 0


class TUI:
    def __init__(self, console: Console | None = None, verbose: bool = False, preview_lines: int = 3):
        self.console = console or Console(highlight=False)
        self.verbose = verbose
        self.preview_lines = 12 if verbose else preview_lines
        self.lock = threading.RLock()
        self.t_start = time.monotonic()
        self.model = self.provider = self.task = ""
        self.budget = 24_000
        self.step = 0
        self.step_t0 = 0.0
        self.first_token = 0.0
        self.stream = ""
        self.actions: list[ActionView] = []
        self.totals = Usage()
        self.cost: float | None = None
        self.prompts: list[float] = []
        self.raw_obs = 0
        self.sent_obs = 0
        self.context = Tween()
        self.cache_pct = Tween()
        self.out = Tween()
        self.saved = Tween()
        self.frame = 0
        self.active = False
        self.live = Live(self, console=self.console, refresh_per_second=15, transient=True,
                         redirect_stdout=False, redirect_stderr=False)

    # ---------------------------------------------------------------- lifecycle
    def __enter__(self):
        self.live.start()
        return self

    def __exit__(self, *exc):
        self.live.stop()

    def pause(self):
        self.live.stop()

    def resume(self):
        self.live.start()

    # ---------------------------------------------------------------- events
    def on(self, kind: str, d: dict):
        with self.lock:
            getattr(self, f"_on_{kind}", lambda d: None)(d)

    def _on_start(self, d):
        self.task, self.model, self.provider = d["task"], d["model"], d["provider"]
        self.budget = d.get("budget") or self.budget
        head = Text()
        head.append("◆ ", style=f"bold {ACCENT}")
        head.append("infinite", style=f"bold {TEXT}")
        head.append(f"  {self.model}", style=ACCENT)
        head.append(f" · {self.provider} · budget {human(self.budget)} · run {d['run']}", style=DIM)
        task = Text("› ", style=f"bold {ACCENT}")
        task.append(self.task.strip(), style=TEXT)
        self.console.print(head)
        self.console.print(Padding(task, (0, 0, 1, 0)))

    def _on_macro(self, d):
        self.step_t0 = time.monotonic()
        self.active = True
        t = Text("⟲ ", style=f"bold {CACHED}")
        t.append(f"replaying cached trajectory {d['name']}", style=TEXT)
        t.append(f" · {d['steps']} steps · no model calls", style=DIM)
        self.console.print(t)

    def _on_replay(self, d):
        for a in self.actions:
            if a.index == d["index"] and a.status == "running":
                a.status = "ok" if d["ok"] else "err"
                a.dt = time.monotonic() - a.t0
        self.console.print(self._action_line(self.actions[-1]) if self.actions else Text(d["command"]))
        self.actions.clear()

    def _on_step(self, d):
        self.step = d["n"]
        self.step_t0 = time.monotonic()
        self.first_token = 0.0
        self.stream = ""
        self.actions = []
        self.active = True
        self.context.set(d["context"])

    def _on_delta(self, d):
        if not self.first_token:
            self.first_token = time.monotonic() - self.step_t0
        self.stream += d["text"]

    def _on_action(self, d):
        self.actions.append(ActionView(d["index"], d["command"]))
        # the streamed text up to this command is now represented by the action row
        cut = self.stream.find(d["command"].splitlines()[-1])
        if cut >= 0:
            self.stream = self.stream[cut + len(d["command"].splitlines()[-1]):]

    def _on_result(self, d):
        for a in self.actions:
            if a.index == d["index"]:
                a.status = "ok" if d["ok"] else "err"
                a.tokens, a.raw = d["tokens"], d.get("raw_tokens") or d["tokens"]
                a.dt = time.monotonic() - a.t0
                a.images = d.get("images", 0)
                lines = [l for l in d["text"].splitlines() if l.strip()]
                a.preview = lines[: self.preview_lines] + (
                    [f"… {len(lines) - self.preview_lines} more line{'s' if len(lines) - self.preview_lines > 1 else ''}"]
                    if len(lines) > self.preview_lines else [])
        self.raw_obs += max(d.get("raw_tokens") or 0, d["tokens"])
        self.sent_obs += d["tokens"]
        if self.raw_obs:
            self.saved.set(100 * (1 - self.sent_obs / self.raw_obs))

    def _on_step_end(self, d):
        u: Usage = d["usage"]
        self.totals = d["totals"]
        self.cost = d.get("cost")
        self.prompts.append(u.prompt)
        if self.totals.prompt:
            self.cache_pct.set(100 * self.totals.cache_read / self.totals.prompt)
        self.out.set(self.totals.output)
        self.active = False
        self.console.print(self._step_block(final=True, usage=u, latency=d["latency"], stop=d.get("stop"),
                                            notes=d.get("notes") or [], tail=d.get("tail") or ""))

    def _on_escalate(self, d):
        self.model = d["to"]
        t = Text("  ↑ ", style=f"bold {WRITE}")
        t.append(f"escalated {d['from']} → {d['to']}", style=TEXT)
        t.append(f"  ({d['reason']}; history carried over)", style=DIM)
        self.console.print(t)

    def _on_compact(self, d):
        t = Text("  ⟲ ", style=WRITE)
        t.append(f"compacted context {human(d['before'])} → {human(d['after'])}", style=TEXT)
        t.append(f"  ({d['superseded']} superseded · {d['trimmed']} trimmed · {d['folded_turns']} turns folded)", style=DIM)
        self.console.print(t)
        self.context.set(d["after"])

    def _on_ask(self, d):
        pass

    def _on_macro_saved(self, d):
        t = Text("  ⟲ ", style=CACHED)
        t.append(f"saved trajectory {d['name']}", style=TEXT)
        t.append(f" · {d['steps']} steps · this exact task now reruns with 0 tokens", style=DIM)
        self.console.print(t)

    def _on_finish(self, d):
        self.active = False
        self.console.print(self._summary(d))

    # ---------------------------------------------------------------- rendering
    def _action_line(self, a: ActionView) -> Table:
        first, *more = a.command.splitlines()
        t = Text("  ", no_wrap=True, overflow="ellipsis")
        if a.status == "running":
            t.append(SPIN[self.frame % len(SPIN)] + " ", style=ACCENT)
        elif a.status == "ok":
            t.append("✓ ", style=OK)
        else:
            t.append("✗ ", style=ERR)
        t.append_text(_command(first))
        if more:
            t.append(f"  +{len(more)} lines", style=DIM)
        meta = Text()
        if a.status == "running":
            meta.append(f"  {time.monotonic() - a.t0:.1f}s", style=DIM)
        else:
            meta.append(f"  {human(a.tokens)} tok", style=TEXT if a.tokens else DIM)
            if a.raw > a.tokens * 1.15 and a.raw - a.tokens > 20:
                meta.append(f" ← {human(a.raw)}", style=CACHED)
            if a.images:
                meta.append(f" · {a.images} img", style=OUTPUT)
            meta.append(f"  {a.dt:.2f}s", style=DIM)
        row = Table.grid(expand=True)
        row.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
        row.add_column(justify="right", no_wrap=True)
        row.add_row(t, meta)
        return row

    def _step_block(self, final: bool = False, usage: Usage | None = None, latency: float = 0.0,
                    stop: str | None = None, notes: list[str] | None = None, tail: str = ""):
        rows: list = []
        head = Text()
        head.append(f"── step {self.step} ", style=f"bold {ACCENT}")
        if final and usage is not None:
            head.append(f"{latency:.1f}s", style=DIM)
            if self.first_token >= 0.01:
                head.append(f" · first token {self.first_token:.2f}s", style=DIM)
            head.append(" · ", style=FAINT)
            head.append(f"{human(usage.cache_read)} cached", style=CACHED)
            head.append(" · ", style=FAINT)
            head.append(f"{human(usage.input + usage.cache_write)} new", style=ACCENT)
            head.append(" · ", style=FAINT)
            head.append(f"{human(usage.output)} out", style=OUTPUT)
            if stop == "aborted":
                head.append("  ✂ stream cut early", style=WRITE)
        else:
            elapsed = time.monotonic() - self.step_t0
            phase = "running" if any(a.status == "running" for a in self.actions) else (
                "streaming" if self.stream.strip() or self.actions else "thinking")
            head.append(f"{SPIN[self.frame % len(SPIN)]} {phase} {elapsed:.1f}s", style=DIM)
        rows.append(head)
        if self.verbose and notes:
            for n in notes:
                rows.append(Text(f"  # {n}", style=f"italic {DIM}"))
        for a in self.actions:
            rows.append(self._action_line(a))
            for line in a.preview:
                rows.append(Text("    " + line[:200], style=DIM if a.status == "ok" else ERR, overflow="ellipsis",
                                 no_wrap=True))
        for line in tail.splitlines():
            rows.append(Text("  ↳ " + line.strip("[]"), style=WRITE))
        if not final:
            partial = self.stream.strip("\n").splitlines()[-1:] if self.stream.strip() else []
            if partial:
                t = Text("  ")
                t.append_text(_command(partial[0][-160:]))
                t.append("▍" if self.frame % 8 < 5 else " ", style=ACCENT)
                rows.append(t)
        return Group(*rows)

    def _status(self) -> Text:
        width = self.console.size.width
        ctx = self.context.tick()
        cache = self.cache_pct.tick()
        out = self.out.tick()
        saved = self.saved.tick()
        t = Text()
        t.append(" ◆ ", style=f"bold {ACCENT}")
        t.append(f"step {self.step}", style=TEXT)
        t.append(f"  {time.monotonic() - self.t_start:.1f}s", style=DIM)
        t.append("   context ", style=DIM)
        w = 14 if width >= 110 else 8
        t.append_text(bar([(ctx, ACCENT)], max(self.budget, 1), w))
        t.append(f" {human(ctx)}/{human(self.budget)}", style=TEXT)
        t.append("   cache ", style=DIM)
        t.append(f"{cache:.0f}%", style=CACHED)
        if len(self.prompts) > 1 and width >= 100:
            t.append(" ")
            t.append_text(spark(self.prompts))
        t.append("   out ", style=DIM)
        t.append(human(out), style=OUTPUT)
        if self.raw_obs:
            t.append("   obs saved ", style=DIM)
            t.append(f"{saved:.0f}%", style=CACHED)
        if self.cost is not None:
            t.append(f"   ${self.cost:.4f}", style=TEXT)
        return t

    def __rich__(self):
        with self.lock:
            self.frame += 1
            parts = []
            if self.active:
                parts.append(self._step_block())
            parts.append(Text(""))
            parts.append(self._status())
            return Group(*parts)

    def _summary(self, d: dict):
        u: Usage = d.get("usage") or self.totals
        ok = d["status"] == "done"
        title = Text()
        title.append("● " if ok else "● ", style=OK if ok else ERR)
        title.append(d["status"], style=f"bold {OK if ok else ERR}")
        title.append("  " + (d.get("answer") or ""), style=TEXT)
        grid = Table.grid(padding=(0, 2))
        grid.add_column(style=DIM, justify="right")
        grid.add_column()
        elapsed = time.monotonic() - self.t_start
        money = f"   ${d['cost']:.4f}" if d.get("cost") is not None else ""
        grid.add_row("run", Text(f"{d.get('steps', 0)} model calls   {elapsed:.1f}s{money}", style=TEXT))
        if u.prompt:
            seg = Text()
            seg.append_text(bar([(u.cache_read, CACHED), (u.cache_write, WRITE), (u.input, ACCENT)], u.prompt, 28))
            seg.append(f"  {human(u.prompt)}  ", style=TEXT)
            seg.append(f"{u.cache_read / u.prompt:.0%} cached", style=CACHED)
            grid.add_row("prompt", seg)
            grid.add_row("output", Text(f"{human(u.output)}", style=OUTPUT))
        if self.raw_obs:
            seg = Text()
            seg.append_text(bar([(max(self.sent_obs, self.raw_obs / 224), ACCENT),
                                 (self.raw_obs - self.sent_obs, "#1E4D47")], self.raw_obs, 28))
            seg.append(f"  {human(self.raw_obs)} raw → {human(self.sent_obs)} sent  ", style=TEXT)
            seg.append(f"{pct_fmt(1 - self.sent_obs / self.raw_obs)} kept out of context", style=CACHED)
            grid.add_row("observed", seg)
        grid.add_row("trace", Text(f".infinite/runs/{d['run']}.jsonl", style=DIM))
        return Padding(Group(title, Padding(grid, (1, 0, 0, 2))), (1, 0, 0, 0))


TOOL_STYLE = {"ax": "#C084FC", "web": "#60A5FA", "screen": OUTPUT, "read": CACHED, "grep": CACHED,
              "ls": CACHED, "write": "#F472B6", "edit": "#F472B6", "use": DIM}


def _command(line: str) -> Text:
    t = Text(no_wrap=True, overflow="ellipsis")
    s = line.strip()
    if s.startswith("$"):
        t.append("$ ", style=f"bold {OK}")
        t.append(s[1:].strip(), style=TEXT)
        return t
    head, _, rest = s.partition(" ")
    style = TOOL_STYLE.get(head)
    if style:
        t.append(head, style=f"bold {style}")
        if head in ("ax", "web", "screen") and rest:
            sub, _, rest = rest.partition(" ")
            t.append(" " + sub, style=style)
        if rest:
            t.append(" " + rest, style=TEXT)
        return t
    t.append(s, style=DIM)
    return t
