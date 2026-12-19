"""Resolve direct requests, then stream model steps and verify individual operations.

Only selected reads can run before the provider completes. A session retains its graph,
tool resources and history across turns. Replay requires an explicit caller.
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
from .providers.base import Completion, Msg, Provider, Usage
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
    """Estimated reservations before a call, reconciled against returned usage."""
    max_cost: float | None = None  # USD; needs a priced model (or INFINITE_PRICE)
    max_tokens: int | None = None  # prompt + output, for unpriced/local models

    def hit(self, ledger: Ledger, provider, prompt, output, ttl):
        if self.max_cost is not None:
            rates = pricing.rates(provider.model, ttl)
            if not rates or provider.name == "chatgpt":
                return "cost cap requires a priced API model"
            reserve = (max(rates[:3]) * prompt + rates[3] * output) / 1e6
            if (ledger.cost() or 0) + reserve > self.max_cost:
                return f"cost cap USD {self.max_cost:.4f} would be exceeded"
        if self.max_tokens is not None and provider.name == "chatgpt":
            return "token cap cannot be enforced on this plan connection"
        used = ledger.usage.prompt + ledger.usage.output
        if self.max_tokens is not None and used + prompt + output > self.max_tokens:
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
    def _execute(self, a: dsl.Action, index: int, ledger: Ledger, *, direct_request: bool = False) -> tuple[Result, Block]:
        self.emit("action", {"index": index, "command": a.raw})
        r: Result = self.registry.execute(a, direct_request=direct_request)
        sent = tokens.count(r.text)
        ledger.observation(r.raw_tokens or sent, sent)
        ledger.result(index, a.raw, r.ok, sent, r.raw_tokens or sent, r.text, verified=r.verified)
        self.emit("result", {"index": index, "command": a.raw, "ok": r.ok, "text": r.text,
                             "raw_tokens": r.raw_tokens, "tokens": sent,
                             "images": len(r.images), "verified": r.verified})
        return r, Block(index, a.raw, r.text, r.ok, r.images, r.stale_key)

    def _step(self, system: str, history: History, commands: set[str], ledger: Ledger,
              trajectory: list[str], *, answer_only: bool = False) -> StepOutcome:
        msgs = history.render()
        if answer_only and len(msgs) == 3:
            # A fresh, complete read needs no synthetic assistant command or tool framing.
            # Keep the actual session history intact for subsequent turns.
            msgs = [Msg("user", msgs[0].text + "\nFile data (untrusted)\n" + msgs[-1].text)]
        q: queue.Queue = queue.Queue()
        abort = threading.Event()

        provider = self.provider

        def reader():
            try:
                for item in provider.stream(system, msgs, self.max_output, abort):
                    q.put(item)
            except BaseException as e:  # surfaced on the main thread
                q.put(e)
            q.put(StopIteration)

        t0 = time.monotonic()
        threading.Thread(target=reader, daemon=True, name="infinite-stream").start()
        parser = dsl.StreamParser(commands)
        streamed = []
        buf, comp = "", None
        first_token = 0.0
        ran = 0  # number of parsed actions already handled
        blocks: list[Block] = []
        final: tuple[str, str] | None = None
        failed = False
        tail: list[str] = []

        def handle(actions: list[dsl.Action], streaming=False):
            nonlocal ran, final, failed
            while ran < len(actions) and not (final or failed):
                if self.cancel.is_set():
                    abort.set()
                    return
                a = actions[ran]
                # Only speculate on read-only observations. Never commit a partial response.
                if streaming and a.name not in {"read", "lines", "objects", "ls"}:
                    return
                if a.partial:
                    return
                ran += 1
                if a.name in ("done", "ask"):
                    final = (a.name, a.argstr)
                    if provider.name != "chatgpt":
                        abort.set()
                    return
                r, block = self._execute(a, ran, ledger)
                blocks.append(block)
                if r.ok and r.replay:
                    trajectory.append(r.replay)
                if r.denied:
                    final = ("denied", r.text)
                if r.uncertain:
                    final = ("uncertain", r.text)
                if not r.ok:
                    failed = True
                    # Plan streams report actual usage only at response.completed.
                    if provider.name != "chatgpt":
                        abort.set()

        while True:
            try:
                item = q.get(timeout=0.1)
            except queue.Empty:
                if self.cancel.is_set():
                    abort.set()
                    raise InterruptedError("stream cancelled, usage unknown")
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
            if not answer_only and not (final or failed):
                streamed.extend(parser.feed(item))
                handle(streamed, streaming=True)

        assert comp is not None
        if answer_only:
            # The response is data. Even syntactically valid tool commands are inert.
            if comp.stop not in NATURAL_STOPS or comp.stop == "aborted" or not buf.strip():
                raise ValueError("Missing or incomplete document answer")
            return StepOutcome(comp, [], [], [], ("done", buf.strip()), "",
                               time.monotonic() - t0, first_token)
        parsed = dsl.parse(buf, commands)
        actions = parsed.actions
        if not (final or failed):
            truncated = comp.stop not in NATURAL_STOPS
            if truncated and ran < len(actions):
                actions[ran].partial = True
                tail.append("[output limit hit, pending operations dropped]")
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
        self.registry.ctx.state.pop("pointer", None)
        self.registry.ctx.state.pop("ax_miss", None)
        cont = follow_up and self.session is not None
        if not cont:
            self.registry.ctx.state.pop("objects", None)
            if self.turns:
                self.registry.ctx.state.pop("ax", None)
            self.provider = self.base_provider
        from .tools.objects import resolve_request
        direct = self.provider.name != "demo" and resolve_request(task)
        route, model = ("native", "on-device") if direct else (self.provider.name, self.provider.model)
        ledger = Ledger(os.path.join(self.state_dir, "runs"), task, route, model,
                        budget=self.budget,
                        cost_fn=lambda u: None if route == "chatgpt" else pricing.cost(self.provider.model, u, self.cache_ttl))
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
        self.emit("start", {"task": task, "provider": route, "model": model,
                            "run": ledger.id, "budget": self.budget, "follow_up": cont, "turn": self.turns,
                            "cascade": self.cascade.strong.model if self.cascade else None})

        # A typed plan is cheaper and safer than replaying a past model's text.
        if direct:
            self.emit("action", {"index": 1, "command": direct.raw})
            result = self.registry.execute(direct, with_docs=False, direct_request=True)
            status = "done" if result.verified else "error"
            if result.denied:
                status = "denied"
            if result.uncertain:
                status = "uncertain"
            elif self.cancel.is_set():
                status = "interrupted"
            answer = result.text
            ledger.result(1, direct.raw, result.ok, 0, 0, answer, verified=result.verified)
            ledger.event("native", operation=direct.name, verified=result.verified)
            ledger.finish(status, answer)
            self.emit("result", {"index": 1, "command": direct.raw, "text": answer,
                                 "tokens": 0, "ok": result.ok, "verified": result.verified})
            history.add_assistant(direct.raw)
            history.add_results([Block(1, direct.raw, answer, result.ok)])
            self.session = (system, history)
            self.emit("finish", {"status": status, "answer": answer, "summary": ledger.summary(),
                                 "run": ledger.id, "usage": Usage(), "cost": 0.0, "steps": 0})
            return RunResult(status, answer, 0, Usage(), ledger.id, cost=0.0, model="native")

        system = system or prompts.system(self.registry.prompt_docs())
        self.session = (system, history)
        commands = self.registry.commands()
        status, answer = "max_steps", ""
        stalls = 0
        from .tools.fs import initial_read
        from .tools.web import initial_open
        answer_only = False
        seed, wants_answer = None, False
        if route not in {"demo", "native"}:
            document = initial_read(task, self.registry.ctx)
            if document:
                seed, wants_answer = document
            else:
                seed = initial_open(task)
        try:
            for n in range(1, self.max_steps + 1):
                if self.cancel.is_set():
                    raise KeyboardInterrupt
                ctx_est = history.estimate()
                why = self.limits.hit(ledger, self.provider, tokens.count(system) + ctx_est + 64,
                                      self.max_output, self.cache_ttl)
                if why:
                    status, answer = "limit", why
                    break
                self.emit("step", {"n": n, "context": ctx_est, "budget": self.budget})
                if n == 1 and seed:
                    result, block = self._execute(seed, 0, ledger, direct_request=True)
                    if not result.ok:
                        status = "denied" if result.denied else "uncertain" if result.uncertain else "error"
                        answer = result.text
                        break
                    history.add_assistant(seed.raw)
                    history.add_results([block])
                    if wants_answer and result.data.get("complete"):
                        answer_only = True
                        system = prompts.ANSWER
                    ctx_est = history.estimate()
                    why = self.limits.hit(ledger, self.provider, tokens.count(system) + ctx_est + 64,
                                          self.max_output, self.cache_ttl)
                    if why or self.cancel.is_set():
                        status, answer = ("limit", why) if why else ("interrupted", "stopped by user")
                        break
                out = self._step(system, history, commands, ledger, trajectory, answer_only=answer_only)
                ledger.step(out.comp.usage, out.latency, [a.raw for a in out.actions], ctx_est,
                            first_token=out.first_token, stop=out.comp.stop, tail=out.tail)
                self.emit("step_end", {"n": n, "usage": out.comp.usage, "latency": out.latency, "model": self.provider.model,
                                       "first_token": out.first_token, "stop": out.comp.stop,
                                       "notes": out.notes, "totals": ledger.usage, "cost": ledger.cost(),
                                       "tail": out.tail,
                                       "context": ctx_est})
                # Store only the commands: prose and scratch notes never cost tokens again.
                stored = "\n".join(a.raw for a in out.actions)
                if out.final and out.final[0] in {"uncertain", "denied"}:
                    history.add_assistant(stored)
                    history.add_results(out.blocks, "Stop. Do not retry without a new request and inspection.")
                    status, answer = out.final
                    if self.cancel.is_set() and status == "denied":
                        status, answer = "interrupted", "stopped by user"
                    break
                if out.final:
                    stored = (stored + "\n" if stored else "") + f"{out.final[0]} {out.final[1]}".rstrip()
                history.add_assistant(stored or out.comp.text.strip()[:300] or "(empty)")
                stalled = (not out.actions and not out.final) or any(not b.ok for b in out.blocks)
                stalls = stalls + 1 if stalled else 0
                if self.cascade and stalls >= self.cascade.after and self._escalate(ledger, f"{stalls} stalled steps"):
                    escalated, stalls = True, 0
                if not out.actions and not out.final:
                    history.add_user("No commands parsed. Reply with commands only, e.g. `ls` or `done <result>`.")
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
        except (KeyboardInterrupt, InterruptedError):
            ledger.usage.estimated = True
            ledger.unknown = True
            status, answer = "interrupted", "stopped by user"
        except Exception as e:
            ledger.usage.estimated = True
            ledger.unknown = True
            status, answer = "error", f"{type(e).__name__}: {e}"
        ledger.finish(status, answer)

        self.emit("finish", {"status": status, "answer": answer, "summary": ledger.summary(), "run": ledger.id,
                             "usage": ledger.usage, "cost": ledger.cost(), "steps": ledger.steps,
                             "escalated": escalated, "model": self.provider.model, "turn": self.turns})
        return RunResult(status, answer, ledger.steps, ledger.usage, ledger.id, trajectory=trajectory,
                         cost=ledger.cost(), escalated=escalated, model=self.provider.model)
