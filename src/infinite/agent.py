"""The loop: macro replay → (render → stream → execute-as-lines-complete → compact)*.

Pipelining: the model's reply is streamed on a reader thread while the main thread parses it.
Each command runs the moment its line (or heredoc) is complete, overlapping tool latency with
generation. If a command fails, the stream is closed immediately: the model stops generating
commands that would not run anyway, and those output tokens are never billed.
"""
from __future__ import annotations

import os
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from . import dsl, pricing, prompts, tokens
from .history import Block, History
from .ledger import Ledger
from .macros import Macro, MacroStore
from .providers.base import Completion, Provider, Usage
from .tools import Registry, Result

Event = Callable[[str, dict], None]
NATURAL_STOPS = (None, "end_turn", "stop", "stop_sequence", "aborted", "eos")


@dataclass
class RunResult:
    status: str  # done | ask | max_steps | limit | interrupted | error
    answer: str
    steps: int
    usage: Usage
    run_id: str
    replayed: bool = False
    trajectory: list[str] = field(default_factory=list)
    cost: float | None = None
    escalated: bool = False
    model: str = ""


@dataclass
class Limits:
    """Hard per-run caps. A run that reaches one stops with status "limit" before the next call."""
    max_cost: float | None = None  # USD; needs a priced model (or INFINITE_PRICE)
    max_tokens: int | None = None  # prompt + output, for unpriced/local models

    def hit(self, ledger: Ledger) -> str | None:
        c = ledger.cost()
        if self.max_cost is not None and c is not None and c >= self.max_cost:
            return f"cost cap ${self.max_cost:.2f} reached (${c:.4f})"
        used = ledger.usage.prompt + ledger.usage.output
        if self.max_tokens is not None and used >= self.max_tokens:
            return f"token cap {self.max_tokens:,} reached ({used:,})"
        return None


@dataclass
class Cascade:
    """Start on a cheap model; hand the same history to a strong one when the cheap one stalls.

    Stalling = `after` consecutive steps with a failed command or no parsable commands. Most tasks
    never stall, so they cost cheap-model prices; the hard ones pay strong-model prices only from the
    point they got hard, and the strong model inherits everything the cheap one learned."""
    strong: Provider
    after: int = 2
    on_ask: bool = False  # escalate instead of asking the user (unattended runs)


@dataclass
class StepOutcome:
    comp: Completion
    actions: list[dsl.Action]
    notes: list[str]
    blocks: list[Block]
    final: tuple[str, str] | None
    tail: str
    latency: float
    first_token: float


class Agent:
    def __init__(self, provider: Provider, registry: Registry, *, budget: int = 24_000,
                 max_steps: int = 40, max_output: int = 1024, macros: MacroStore | None = None,
                 state_dir: str = ".infinite", on_event: Event | None = None,
                 ask_user: Callable[[str], str] | None = None, cache_ttl: str = "5m",
                 cascade: Cascade | None = None, limits: Limits | None = None):
        self.provider = provider
        self.base_provider = provider
        self.cascade = cascade
        self.limits = limits or Limits()
        self.session: tuple[str, History] | None = None  # (system, history) kept for follow-ups
        self.turns = 0
        self.registry = registry
        self.budget = budget
        self.max_steps = max_steps
        self.max_output = max_output
        self.macros = macros
        self.state_dir = state_dir
        self.emit = on_event or (lambda kind, data: None)
        self.ask_user = ask_user
        self.cache_ttl = cache_ttl
        self.cancel = threading.Event()
        self.registry.ctx.cancelled = self.cancel.is_set  # set from any thread to stop at the next safe point

    # -------------------------------------------------------------- replay
    def replay(self, macro: Macro, values: dict | None = None) -> tuple[bool, list[str], str]:
        """Run a macro with no model calls. Returns (ok, completed_steps, failure_note)."""
        done: list[str] = []
        parsed = dsl.parse("\n".join(macro.render(values)), self.registry.commands())
        for i, a in enumerate(parsed.actions, 1):
            if self.cancel.is_set() or a.partial or a.name == "screen":
                return False, done, "replay cannot use the screen, partial commands or cancelled work"
            if a.name in ("done", "ask"):
                continue
            self.emit("action", {"index": i, "command": a.raw})
            r = self.registry.execute(a)
            self.emit("replay", {"index": i, "command": a.raw, "ok": r.ok, "text": r.text})
            if not r.ok:
                return False, done, f"{a.raw} failed: {r.text[:400]}"
            done.append(a.raw)
        return True, done, ""

    # -------------------------------------------------------------- one model call
    def _step(self, system: str, history: History, commands: set[str], ledger: Ledger,
              trajectory: list[str]) -> StepOutcome:
        msgs = history.render()
        q: queue.Queue = queue.Queue()
        abort = threading.Event()

        def reader():
            try:
                for item in self.provider.stream(system, msgs, self.max_output, abort):
                    q.put(item)
            except BaseException as e:  # surfaced on the main thread
                q.put(e)
            q.put(StopIteration)

        t0 = time.monotonic()
        threading.Thread(target=reader, daemon=True, name="infinite-stream").start()
        buf, comp = "", None
        first_token = 0.0
        ran = 0  # number of parsed actions already handled
        blocks: list[Block] = []
        final: tuple[str, str] | None = None
        failed = False
        tail: list[str] = []

        def handle(actions: list[dsl.Action]):
            nonlocal ran, final, failed
            while ran < len(actions) and not (final or failed):
                if self.cancel.is_set():
                    abort.set()
                    return
                a = actions[ran]
                if a.partial:
                    return
                ran += 1
                if a.name in ("done", "ask"):
                    final = (a.name, a.argstr)
                    abort.set()  # anything after done/ask is ignored: stop paying for it
                    return
                self.emit("action", {"index": ran, "command": a.raw})
                r: Result = self.registry.execute(a)
                sent = tokens.count(r.text)
                ledger.observation(r.raw_tokens or sent, sent)
                ledger.result(ran, a.raw, r.ok, sent, r.raw_tokens or sent, r.text)
                blocks.append(Block(ran, a.raw, r.text, r.ok, r.images, r.stale_key))
                self.emit("result", {"index": ran, "command": a.raw, "ok": r.ok, "text": r.text,
                                     "raw_tokens": r.raw_tokens, "tokens": sent,
                                     "images": len(r.images)})
                if r.ok and r.replay:
                    trajectory.append(r.replay)
                if not r.ok:
                    failed = True
                    abort.set()

        while True:
            try:
                item = q.get(timeout=0.1)
            except queue.Empty:
                if self.cancel.is_set():
                    abort.set()
                continue
            if item is StopIteration:
                break
            if isinstance(item, BaseException):
                raise item
            if isinstance(item, Completion):
                comp = item
                continue
            if not first_token:
                first_token = time.monotonic() - t0
            buf += item
            self.emit("delta", {"text": item})
            if "\n" in item and not (final or failed):
                handle(dsl.parse(buf[: buf.rfind("\n") + 1], commands).actions)

        assert comp is not None
        parsed = dsl.parse(buf, commands)
        actions = parsed.actions
        if not (final or failed):
            truncated = comp.stop not in NATURAL_STOPS
            if truncated and actions and actions[-1].name not in ("done", "ask") and ran < len(actions):
                actions[-1].partial = True
                tail.append("[output limit hit; last command dropped: send fewer/shorter commands]")
            handle(actions)
            if ran < len(actions) and actions[ran].partial:
                tail.append("[unterminated heredoc/fence ignored]")
        if failed:
            # Commands the model emitted after the failure (before the abort landed) never ran.
            later = len([a for a in actions[ran:] if a.name not in ("done", "ask")])
            tail.append("[batch stopped at failure" + (f"; {later} later command(s) not run]" if later else "]"))
        executed = [a for a in actions[:ran] if a.name not in ("done", "ask")]
        return StepOutcome(comp, executed, parsed.notes, blocks, final, "\n".join(tail),
                           time.monotonic() - t0, first_token)

    # -------------------------------------------------------------- cascade
    def _escalate(self, ledger: Ledger, reason: str) -> bool:
        if not self.cascade or self.provider is self.cascade.strong:
            return False
        old = self.provider
        self.provider = self.cascade.strong
        ledger.event("escalate", reason=reason, model_from=old.model, model_to=self.provider.model)
        self.emit("escalate", {"from": old.model, "to": self.provider.model, "reason": reason})
        return True

    # -------------------------------------------------------------- main loop
    def run(self, task: str, use_macros: bool = True, context: str = "", follow_up: bool = False) -> RunResult:
        """Run a task. With follow_up=True (after a previous run), the task continues the same
        conversation: same system prompt, same history, so the provider's prompt cache still covers
        everything before it, and the model keeps every observation it already paid for."""
        cont = follow_up and self.session is not None
        if not cont:
            self.provider = self.base_provider
        ledger = Ledger(os.path.join(self.state_dir, "runs"), task, self.provider.name, self.provider.model,
                        budget=self.budget,
                        cost_fn=lambda u: pricing.cost(self.provider.model, u, self.cache_ttl))
        if cont:
            system, history = self.session
            history.add_user(prompts.follow_up(task, context))
            ledger.event("follow_up", turn=self.turns + 1)
        else:
            system, history = None, History(prompts.task_message(task, self.registry.ctx.cwd, context), self.budget,
                                            image_provider="anthropic" if self.provider.name == "anthropic" else "openai")
            self.turns = 0
        self.turns += 1
        trajectory: list[str] = []
        escalated = False
        self.emit("start", {"task": task, "provider": self.provider.name, "model": self.provider.model,
                            "run": ledger.id, "budget": self.budget, "follow_up": cont, "turn": self.turns,
                            "cascade": self.cascade.strong.model if self.cascade else None})

        # Follow-ups lean on the conversation ("now do the same for X"), so they never replay or teach macros.
        use_macros = use_macros and not cont
        if use_macros and self.macros:
            hit = self.macros.match(task)
            macro, values = hit if hit else (None, {})
            if macro:
                self.emit("macro", {"name": macro.name, "steps": len(macro.steps), "params": values})
                ok, done, note = self.replay(macro, values)
                macro.runs += 1
                if ok:
                    self.macros.put(macro)
                    ledger.event("macro_replay", name=macro.name, ok=True, steps=len(done))
                    answer = f"replayed cached trajectory {macro.name} ({len(done)} steps, 0 tokens)"
                    ledger.finish("done", answer)
                    self.emit("finish", {"status": "done", "answer": answer, "summary": ledger.summary(),
                                         "run": ledger.id, "usage": Usage(), "cost": 0.0, "steps": 0})
                    return RunResult("done", answer, 0, Usage(), ledger.id, replayed=True, trajectory=done, cost=0.0)
                macro.failures += 1
                self.macros.put(macro)
                ledger.event("macro_replay", name=macro.name, ok=False, note=note)
                history.seed_progress([f"✓ {d.splitlines()[0][:140]}" for d in done] +
                                      [f"✗ (cached replay stopped here) {note}", "Continue from this state."])
                trajectory.extend(done)

        system = system or prompts.system(self.registry.prompt_docs())
        self.session = (system, history)
        commands = self.registry.commands()
        status, answer = "max_steps", ""
        stalls = 0
        try:
            for n in range(1, self.max_steps + 1):
                if self.cancel.is_set():
                    raise KeyboardInterrupt
                why = self.limits.hit(ledger)
                if why:
                    status, answer = "limit", why
                    break
                ctx_est = history.estimate()
                self.emit("step", {"n": n, "context": ctx_est, "budget": self.budget})
                out = self._step(system, history, commands, ledger, trajectory)
                ledger.step(out.comp.usage, out.latency, [a.raw for a in out.actions], ctx_est,
                            first_token=out.first_token, stop=out.comp.stop, tail=out.tail)
                self.emit("step_end", {"n": n, "usage": out.comp.usage, "latency": out.latency, "model": self.provider.model,
                                       "first_token": out.first_token, "stop": out.comp.stop,
                                       "notes": out.notes, "totals": ledger.usage, "cost": ledger.cost(),
                                       "tail": out.tail,
                                       "context": ctx_est})
                # Store only the commands: prose and scratch notes never cost tokens again.
                stored = "\n".join(a.raw for a in out.actions)
                if out.final:
                    stored = (stored + "\n" if stored else "") + f"{out.final[0]} {out.final[1]}".rstrip()
                history.add_assistant(stored or out.comp.text.strip()[:300] or "(empty)")
                stalled = (not out.actions and not out.final) or any(not b.ok for b in out.blocks)
                stalls = stalls + 1 if stalled else 0
                if self.cascade and stalls >= self.cascade.after and self._escalate(ledger, f"{stalls} stalled steps"):
                    escalated, stalls = True, 0
                if not out.actions and not out.final:
                    history.add_user("No commands parsed. Reply with commands only, e.g. `$ ls` or `done <result>`.")
                    continue
                if out.final and out.final[0] == "ask" and self.cascade and self.cascade.on_ask and \
                        self._escalate(ledger, "asked instead of acting"):
                    escalated = True
                    history.add_results(out.blocks, "[no user available: decide yourself and continue]")
                    continue
                if out.final and out.final[0] == "ask" and self.ask_user:
                    self.emit("ask", {"question": out.final[1]})
                    reply = self.ask_user(out.final[1])
                    if self.cancel.is_set():
                        raise KeyboardInterrupt
                    history.add_results(out.blocks, (out.tail + "\n" if out.tail else "") + f"[user] {reply}")
                    continue
                if out.final:
                    status, answer = out.final
                    break
                history.add_results(out.blocks, out.tail)
                stats = history.maybe_compact()
                if stats:
                    ledger.event("compact", **stats)
                    self.emit("compact", stats)
        except KeyboardInterrupt:
            status, answer = "interrupted", "stopped by user"
        except Exception as e:
            status, answer = "error", f"{type(e).__name__}: {e}"
        ledger.finish(status, answer)

        if status == "done" and use_macros and self.macros and trajectory and \
                any(not s.startswith("use ") for s in trajectory):
            m = self.macros.learn(task, trajectory)
            self.emit("macro_saved", {"name": m.name, "steps": len(m.steps)})
        self.emit("finish", {"status": status, "answer": answer, "summary": ledger.summary(), "run": ledger.id,
                             "usage": ledger.usage, "cost": ledger.cost(), "steps": ledger.steps,
                             "escalated": escalated, "model": self.provider.model, "turn": self.turns})
        return RunResult(status, answer, ledger.steps, ledger.usage, ledger.id, trajectory=trajectory,
                         cost=ledger.cost(), escalated=escalated, model=self.provider.model)
