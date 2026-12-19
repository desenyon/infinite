"""`infinite host`: the agent as a JSON-lines process for native front ends.

No ports, no auth surface: the app owns the process and talks over its stdin/stdout.

in  (one JSON object per line)
  {"type":"start","task":"…","provider":"anthropic","model":null,"api_key":null,"base_url":null,
   "cwd":"~","mode":"auto"|"confirm","toolsets":"ax","cache_ttl":"5m","budget":24000,"max_steps":40}
  {"type":"approve","id":3,"allow":true}      answer an approval request
  {"type":"answer","text":"…"}                answer an `ask`
  {"type":"stop"}                             cancel the running task at the next safe point
  {"type":"runs","n":12} / {"type":"macros"}  history for the app
  {"type":"quit"}

out
  ready · providers · every agent event (start, step, delta, action, result, step_end, compact,
  macro, replay, ask, macro_saved, finish) · approval · target (on-screen element or point being
  acted on) · runs · macros · error · idle
"""
from __future__ import annotations

import dataclasses
import glob
import heapq
import itertools
import json
import os
import sys
import threading
import time

from . import __version__, prompts, tokens
from .agent import Agent, Cascade, Limits
from .macros import MacroStore
from .policy import Policy
from .tools import Context, Registry, Result, default_toolsets


def _default(o):
    if dataclasses.is_dataclass(o):
        return dataclasses.asdict(o)
    if isinstance(o, (set, tuple)):
        return list(o)
    return str(o)


LABELS = {"anthropic": "Anthropic", "openai": "OpenAI", "ollama": "Ollama", "lmstudio": "LM Studio",
          "vllm": "vLLM", "openrouter": "OpenRouter", "chatgpt": "ChatGPT", "native": "Native"}


class Turn(threading.Event):
    """One unit of work on the conversation's persistent executor."""
    def join(self, timeout=None):
        self.wait(timeout)


class Host:
    def __init__(self, out=None, state_dir: str | None = None, make_provider=None):
        self.out = out or sys.stdout
        self.make_provider = make_provider  # tests inject scripted providers
        self.closed = False
        self.desktop = threading.Event()
        self.desktop.set()
        self.revision = 0
        self.connecting = False
        self.lock = threading.Lock()
        self.state = os.path.abspath(os.path.expanduser(
            state_dir or os.environ.get("INFINITE_HOME") or "~/.infinite"))
        self.agent: Agent | None = None
        self.worker: Turn | None = None
        self.ids = itertools.count(1)
        self.replies = threading.Condition()
        self.waits: dict[int, bool | None] = {}  # unanswered until a single valid decision
        self.desktop_epoch = 0
        self.asking = False
        self.answer: str | None = None
        self.provider_cache: dict[tuple, object] = {}  # keeps warm connections across runs
        self.warmed: dict[tuple, float] = {}
        self.prepared: dict | None = None  # registry + glance built while the user types
        self.prep_lock = threading.Lock()
        self.prep_epoch = 0
        self.prep_running = False
        self.prep_pending = None
        self.session_reg: Registry | None = None  # kept alive between turns for follow-ups

    # ------------------------------------------------------------ io
    def send(self, kind: str, /, **data):
        line = json.dumps({"type": kind, **data}, default=_default, ensure_ascii=False)
        with self.lock:
            if self.closed:
                return
            try:
                self.out.write(line + "\n")
                self.out.flush()
            except (BrokenPipeError, ValueError, OSError):
                self.closed = True  # the app went away: stop working for nobody
                self._stop()

    @property
    def busy(self) -> bool:
        return bool(self.worker and not self.worker.is_set())

    # ------------------------------------------------------------ providers
    def providers(self, keys: dict | None = None) -> list[dict]:
        from .providers import PRESETS

        keys = keys or {}
        out = [{"id": "demo", "label": "Demo", "model": "scripted-demo", "ready": True, "local": True,
                "note": "scripted model, real tools, no key"}]
        from . import auth

        linked = auth.load()
        for name, (kind, url, key_env, model_env, fallback) in PRESETS.items():
            local = name == "native" or url.startswith("http://localhost")
            account = name if name in auth.ACCOUNTS else None
            connected = bool(linked.get(name))
            has_key = bool(keys.get(name) or (key_env and os.environ.get(key_env))) or connected
            if name == "native":
                ready = True
            elif account and not key_env:
                ready = connected
            else:
                ready = has_key if key_env and not local else not local  # local: probed below
            note = "" if ready else ("checking…" if local else "connect your account" if account and not key_env
                                     else f"needs {key_env}")
            out.append({"id": name, "label": LABELS.get(name, name.capitalize()),
                        "model": os.environ.get(model_env) or fallback, "ready": ready, "local": local,
                        "key_env": key_env, "account": account, "connected": connected,
                        "subscription": (auth.ACCOUNTS.get(name) or {}).get("kind") == "subscription",
                        "note": note})
        return out

    def accounts(self):
        from . import auth

        self.send("accounts", accounts=auth.status(), refused=auth.REFUSED)

    def login(self, name: str, disconnect=False, new=False):
        from . import auth

        if self.busy or self.connecting:
            self.send("login_done", account=name, ok=False, error="Wait for the current task to finish.")
            return
        self.connecting = True
        self._discard_prepared()
        self.end_session()

        def run():
            try:
                def opener(url):
                    self.send("login_url", account=name, url=url)
                if disconnect:
                    auth.logout(name)
                    info = {}
                elif new and name == "chatgpt":
                    info = auth.login_chatgpt(opener, new=True)
                else:
                    info = auth.login(name, opener=opener)
                self.send("login_done", account=name, ok=True, disconnect=disconnect, **info)
            except BaseException as e:
                self.send("login_done", account=name, ok=False, error=str(e))
            self.provider_cache.clear()
            self.revision += 1
            self.connecting = False
            self.accounts()
            self._probe_local()

        threading.Thread(target=run, daemon=True, name=f"login-{name}").start()

    def _probe_local(self):
        """Mark local servers that are actually listening (fast, off the main thread)."""
        import socket

        found = {}
        for name, port in (("ollama", 11434), ("lmstudio", 1234), ("vllm", 8000)):
            s = socket.socket()
            s.settimeout(0.15)
            try:
                found[name] = s.connect_ex(("127.0.0.1", port)) == 0
            finally:
                s.close()
        provs = self.providers()
        for p in provs:
            if p["id"] in found:
                p["ready"] = found[p["id"]]
                p["note"] = "" if p["ready"] else "not running"
        self.send("providers", providers=provs)

    def _warm_up(self):
        self.send("permissions", **self.permissions())
        try:
            import httpx  # noqa: F401  first request should not pay for imports
        except Exception:
            pass
        self._probe_local()

    @staticmethod
    def permissions() -> dict:
        perms = {"accessibility": None, "screen": None}
        if sys.platform != "darwin":
            return perms
        try:
            from .tools.ax_macos import trusted

            perms["accessibility"] = trusted()
        except Exception:
            pass
        try:
            import Quartz

            perms["screen"] = bool(Quartz.CGPreflightScreenCaptureAccess())
        except Exception:
            pass
        return perms

    # ------------------------------------------------------------ waits
    def _stop(self):
        with self.replies:
            if self.agent:
                self.agent.cancel.set()
            self.replies.notify_all()

    def _cancelled(self):
        return self.closed or (self.agent is not None and self.agent.cancel.is_set())

    def _wait_for_desktop(self, operation):
        if self.desktop.is_set():
            return not self._cancelled()
        self.send("desktop_wait", operation=operation)
        try:
            with self.replies:
                self.replies.wait_for(lambda: self.desktop.is_set() or self._cancelled())
                return not self._cancelled()
        finally:
            self.send("desktop_wait", operation="")

    def _approve(self, command: str, reason: str = "risky") -> bool:
        interactive = reason in {"foreground", "capture", "pointer"}
        with self.replies:
            if self._cancelled() or (interactive and not self.desktop.is_set()):
                return False
            epoch = self.desktop_epoch
            i = next(self.ids)
            self.waits[i] = None
        self.send("approval", id=i, command=command, reason=reason)
        with self.replies:
            def revoked():
                return self._cancelled() or (interactive and self.desktop_epoch != epoch)
            self.replies.wait_for(lambda: self.waits[i] is not None or revoked())
            ok = self.waits.pop(i) is True and not revoked()
        self.send("approval_done", id=i, allow=ok)
        return ok

    def _agent_event(self, kind, data):
        if kind == "ask":
            # Arm the question before publishing it so an immediate reply is safe.
            with self.replies:
                self.asking = True
                self.answer = None
        self.send(kind, **data)

    def _ask(self, question: str) -> str:
        with self.replies:
            self.replies.wait_for(lambda: self.answer is not None or self._cancelled())
            self.asking = False
            text, self.answer = self.answer, None
            if self._cancelled():
                return "(user stopped the task)"
            return text or "(no answer)"

    # ------------------------------------------------------------ run
    def _provider(self, msg: dict):
        from . import demo
        from .providers import make

        name = msg.get("provider") or "anthropic"
        if self.make_provider:
            return self.make_provider(msg)
        if name == "openrouter":
            return make(name, msg.get("model"), msg.get("base_url"), api_key=msg.get("api_key"))
        if name == "chatgpt":
            from . import auth
            record = auth.get(name) or {}
            key = (name, msg.get("model"), msg.get("base_url"), record.get("subject"), record.get("client_id"))
            # Reuse the plan model selection and HTTP pool between independent tasks.
            # The provider checks the active account on every request.
            cached = self.provider_cache.get(key)
            if cached is None or time.monotonic() - cached[0] >= 240:
                cached = (time.monotonic(), make(name, msg.get("model"), msg.get("base_url")))
                self.provider_cache[key] = cached
            return cached[1]
        if name == "demo":
            return demo.provider(float(msg.get("pace", 0.012)))
        key = (name, msg.get("model") or None, msg.get("base_url") or None, msg.get("api_key") or None,
               msg.get("cache_ttl", "5m"))
        p = self.provider_cache.get(key)
        if p is None:
            p = self.provider_cache[key] = make(name, key[1], key[2], api_key=key[3], cache_ttl=key[4])
        return p

    @staticmethod
    def _toolsets(msg: dict) -> list[str]:
        preload = sys.platform == "darwin" and msg.get("provider") not in {"demo", "native"} and msg.get("context_pid")
        raw = msg.get("toolsets", "ax" if preload else "") or ""
        return [t.strip() for t in raw.split(",") if t.strip()]

    def _registry(self, msg: dict, cwd: str) -> Registry:
        policy = Policy.effective(self.state)
        yolo = msg.get("yolo") is True

        def approve(cmd: str) -> bool:
            v = policy.verdict(cmd) if policy else None
            if yolo and not (v and v[0] == "confirm"):  # policy confirmations hold even in yolo mode
                return True
            return self._approve(cmd, "policy" if v else "risky")

        ctx = Context(cwd=cwd, result_budget=int(msg.get("result_budget", 1200)), approve=approve,
                      on_event=lambda event, data: self.send(event, **data), policy=policy,
                      wait_for_desktop=self._wait_for_desktop, desktop_available=self.desktop.is_set,
                      allow_code=msg.get("allow_code") is True or msg.get("provider") == "demo",
                      allow_pointer=msg.get("allow_pointer") is True and msg.get("provider") != "demo",
                      review=self._approve, confirm=msg.get("mode") == "confirm")
        reg = Registry(default_toolsets(), ctx)
        for ts in self._toolsets(msg):
            reg.load([ts])  # unavailable toolsets just stay lazy
        return reg

    def _glance(self, reg: Registry, pid: int) -> dict | None:
        if not self.desktop.is_set():
            return None
        if not pid or "ax" not in reg.loaded or reg.toolsets["ax"].check() is not None:
            return None
        from .tools import ax_macos

        try:
            return ax_macos.glance(reg.ctx, pid, deep=True)
        except Exception:
            return None

    def _schedule_prepare(self, msg: dict):
        """At most one background job and the newest queued request per host."""
        with self.prep_lock:
            if self.busy or self.connecting or self.closed:
                return
            self.prep_pending = (msg, self.prep_epoch)
            if self.prep_running:
                return
            self.prep_running = True

        def drain():
            while True:
                with self.prep_lock:
                    if self.prep_pending is None:
                        self.prep_running = False
                        return
                    request, epoch = self.prep_pending
                    self.prep_pending = None
                try:
                    self.prepare(request, epoch)
                except Exception as e:
                    self.send("prewarmed", provider=request.get("provider"), ok=False, error=str(e)[:200])

        threading.Thread(target=drain, daemon=True, name="infinite-prepare").start()

    def _detach_prepared(self):
        """Invalidate in-flight work without waiting on AX or a local model."""
        with self.prep_lock:
            self.prep_epoch += 1
            self.prep_pending = None
            old, self.prepared = self.prepared, None
            return old

    def _discard_prepared(self):
        old = self._detach_prepared()
        if old:
            old["reg"].close()

    def prepare(self, msg: dict, epoch=None):
        """Build a registry and prewarm local models while the user types."""
        with self.prep_lock:
            if epoch is None:
                epoch = self.prep_epoch
            if epoch != self.prep_epoch or self.busy or self.connecting or self.closed:
                return
        cwd = os.path.abspath(os.path.expanduser(msg.get("cwd") or "~"))
        key = (cwd, tuple(self._toolsets(msg)), int(msg.get("context_pid") or 0), self._identity(msg))
        t0 = time.monotonic()
        with self.prep_lock:
            if epoch != self.prep_epoch:
                return
            old = self.prepared
            reuse = old and old["key"] == key and t0 - old["t"] < 2
        if not reuse:
            reg = self._registry(msg, cwd)
            try:
                g = self._glance(reg, key[2])
                # Only the name is needed for the typing indicator. Read live
                # AX targets again at submit, never carry an earlier snapshot.
                reg.ctx.state.pop("ax", None)
                app = g["app"] if g else None
            except Exception:
                reg.close()
                raise
            with self.prep_lock:
                current = epoch == self.prep_epoch
                if current:
                    old = self.prepared
                    self.prepared = {"key": key, "reg": reg, "t": t0, "app": app}
            if not current:
                reg.close()
                return
            if old:
                old["reg"].close()
        name = msg.get("provider") or "anthropic"
        warm = system = None
        with self.prep_lock:
            if epoch != self.prep_epoch:
                return
            app = self.prepared["app"]
            if name in {"ollama", "lmstudio", "vllm"} and not msg.get("base_url"):
                wkey = (name, msg.get("model"), msg.get("cache_ttl", "5m"))
                if t0 - self.warmed.get(wkey, -1e9) > 60:
                    system = prompts.system(self.prepared["reg"].prompt_docs())
                    self.warmed[wkey] = t0
        if system is not None:
            try:
                warm = self._provider(msg).prewarm(system)
            except Exception as e:
                with self.prep_lock:
                    if self.warmed.get(wkey) == t0:
                        self.warmed.pop(wkey, None)
                self.send("prewarmed", provider=name, ok=False, error=str(e)[:200])
                return
        if epoch == self.prep_epoch:
            self.send("prewarmed", provider=name, ok=True, ms=round((time.monotonic() - t0) * 1000),
                      usage=warm, app=app)

    def _take_prepared(self, msg: dict, cwd: str) -> Registry | None:
        p = self._detach_prepared()
        if not p:
            return None  # voice requests skip prepare and its extra account/policy reads
        reg = p["reg"]
        reuse = False
        try:
            if time.monotonic() - p["t"] < 2:
                key = (cwd, tuple(self._toolsets(msg)), int(msg.get("context_pid") or 0), self._identity(msg))
                reuse = (p["key"] == key and reg.ctx.policy == Policy.effective(self.state)
                         and reg.ctx.result_budget == int(msg.get("result_budget", 1200)))
            return reg if reuse else None
        finally:
            if not reuse:
                reg.close()

    def _identity(self, msg):
        from . import auth
        import hashlib
        account = msg.get("provider", "anthropic")
        fields = ("provider", "model", "base_url", "api_key", "cache_ttl", "cascade", "escalate_after",
                  "toolsets", "cwd", "yolo", "allow_code", "allow_pointer", "budget", "result_budget")
        values = [msg.get(key) for key in fields]
        if account in auth.ACCOUNTS:
            record = auth.get(account) or {}
            values.extend(record.get(key) for key in ("subject", "client_id", "key"))
        values.extend([self.revision, repr(Policy.effective(self.state))])
        return hashlib.sha256(json.dumps(values).encode()).digest()

    def start(self, msg: dict):
        if self.closed:
            return
        if self.busy or self.connecting:
            self.send("error", message="a task or account change is already running")
            return
        if msg.get("follow_up"):
            self._discard_prepared()
            if not self.agent or not self.agent.session or self.session_reg is None:
                self.send("error", message="No active conversation. Start a new session.")
                return
            # Never inherit navigation consent from a preceding turn.
            merged = {**self.config, "hands_off_navigation": False, **msg}
            if self._identity(merged) != self.identity:
                self.send("error", message="Provider, account, workspace or policy changed. Start a new session.")
                return
            return self._follow_up(merged)
        from . import demo

        name = msg.get("provider") or "anthropic"
        task = (msg.get("task") or "").strip()
        cwd = os.path.abspath(os.path.expanduser(msg.get("cwd") or "~"))
        from .tools.objects import resolve_request
        direct = name != "demo" and resolve_request(task)
        try:
            provider = self._provider({"provider": "native"} if direct else msg)
            strong = self._provider({**msg, "model": msg["cascade"]}) if msg.get("cascade") and name != "demo" and not direct else None
        except ValueError as e:
            self.send("error", message=str(e), provider=name)
            return
        if name == "demo" and not self.make_provider:
            cwd = demo.workspace()
            task = task or demo.TASK
        if not task:
            self.send("error", message="empty task")
            return
        self.end_session()

        hit = self._take_prepared(msg, cwd)
        reg = hit or self._registry(msg, cwd)
        context = "" if direct or name == "native" else self._context(reg, None, task, msg, name, hit is not None)
        reg.ctx.confirm = msg.get("mode") == "confirm"
        reg.ctx.hands_off_navigation = msg.get("hands_off_navigation") is True and name != "demo"

        policy = reg.ctx.policy
        cap = lambda a, b: b if a is None else a if b is None else min(a, b)
        limits = Limits(max_cost=cap(_num(msg.get("max_cost")), policy.max_cost if policy else None),
                        max_tokens=cap(_num(msg.get("max_tokens"), int), policy.max_tokens if policy else None))
        requested_steps = _num(msg.get("max_steps"), int)
        max_steps = int(cap(40 if requested_steps is None else requested_steps, policy.max_steps if policy else None))
        self.agent = Agent(provider, reg, budget=int(msg.get("budget", 24_000)),
                           max_steps=max_steps, max_output=int(msg.get("max_output", 1024)),
                           macros=MacroStore(os.path.join(self.state, "macros")), state_dir=self.state,
                           on_event=self._agent_event,
                           ask_user=self._ask, cache_ttl=msg.get("cache_ttl", "5m"),
                           cascade=Cascade(strong, after=int(msg.get("escalate_after", 2))) if strong else None,
                           limits=limits)
        self.config = {k: v for k, v in msg.items() if k not in {"task", "context_pid", "api_key"}}
        self.identity = self._identity(msg)
        self.session_reg = reg
        self._launch(task, context, use_macros=name != "demo" and not msg.get("no_macros"))

    def _context(self, reg: Registry, g: dict | None, task: str, msg: dict, name: str, prepared: bool) -> str:
        pid = int(msg.get("context_pid") or 0)
        if g is None and pid and name != "demo":
            g = self._glance(reg, pid)
        if not g:
            return ""
        from .tools import ax_macos

        deep = ax_macos.wants_detail(task, g["app"]) and g["detail"]
        if not deep:
            ax_macos.forget(reg.ctx, g["app"])
        context = g["header"] + ("\n" + g["detail"] if deep else "")
        self.send("context", app=g["app"], detail=bool(deep), tokens=tokens.count(context), prepared=prepared)
        return context

    def _follow_up(self, msg: dict):
        """Continue the last conversation: same registry (shell cwd, terminals, AX ids, browser tabs),
        same history, so the provider re-reads everything before the new task from its prompt cache."""
        task = (msg.get("task") or "").strip()
        if not task:
            self.send("error", message="empty task")
            return
        reg = self.session_reg
        from .tools.objects import resolve_request
        agent = self.agent
        if agent.base_provider.name == "native" and msg.get("provider") != "native" and not resolve_request(task):
            try:
                provider = self._provider(msg)
                cascade = None
                if msg.get("cascade"):
                    cascade = Cascade(self._provider({**msg, "model": msg["cascade"]}),
                                      after=int(msg.get("escalate_after", 2)))
                agent.base_provider = agent.provider = provider
                agent.cascade = cascade
            except ValueError as e:
                self.send("error", message=str(e))
                return
        reg.ctx.confirm |= msg.get("mode") == "confirm"
        reg.ctx.hands_off_navigation = msg.get("hands_off_navigation") is True and msg.get("provider") != "demo"
        for field in ("max_cost", "max_tokens", "max_steps", "max_output"):
            value = _num(msg.get(field), float if field == "max_cost" else int)
            obj = agent.limits if field in ("max_cost", "max_tokens") else agent
            old = getattr(obj, field)
            if value is not None:
                setattr(obj, field, min(old, value) if old is not None else value)
        g = None
        pid = int(msg.get("context_pid") or 0)
        if pid and msg.get("provider") not in ("demo", "native") and not resolve_request(task):
            g = self._glance(reg, pid)
        context = self._context(reg, g, task, {}, "", False) if g else ""
        self._launch(task, context, use_macros=False, follow_up=True)

    def _launch(self, task: str, context: str, use_macros: bool, follow_up: bool = False):
        agent = self.agent
        agent.cancel.clear()
        turn = self.worker = Turn()

        def run():
            t0 = time.monotonic()
            try:
                agent.run(task, use_macros=use_macros, context=context, follow_up=follow_up)
            except Exception as e:  # never kill the host
                self.send("error", message=f"{type(e).__name__}: {e}")
            finally:
                turn.set()
                self.send("idle", elapsed=time.monotonic() - t0, session=bool(agent.session), turn=agent.turns)

        if not follow_up:
            from concurrent.futures import ThreadPoolExecutor
            self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="infinite-session")
        self.executor.submit(run)

    def end_session(self):
        """Close the kept-alive registry (shell, terminals, browser) of the previous conversation."""
        reg, self.session_reg = self.session_reg, None
        if reg:
            closing = self.executor.submit(reg.close)
            self.executor.shutdown(wait=False)
            if not self.busy:
                closing.result()
        if self.agent:
            self.agent.session = None
            if not self.busy:
                self.agent = None
                self.config = {}
                self.identity = None

    # ------------------------------------------------------------ history
    @staticmethod
    def _run_edges(path):
        """The app needs only the first and last record, even for long transcripts."""
        with open(path, "rb") as stream:
            start = json.loads(stream.readline())
            if not isinstance(start, dict) or start.get("type") != "start":
                raise ValueError("invalid run")
            offset = stream.tell()
            length = stream.seek(0, os.SEEK_END)
            if length <= offset:
                return start, {}
            # Read the final line in one small operation for normal answers.
            # Grow only when the final record is itself unusually large.
            size = 4096
            while True:
                pos = max(offset, length - size)
                stream.seek(pos)
                chunk = stream.read(length - pos).rstrip(b"\r\n")
                boundary = chunk.rfind(b"\n")
                if boundary >= 0 or pos == offset:
                    break
                size *= 2
            try:
                last = json.loads(chunk[boundary + 1:])
            except (ValueError, UnicodeError):
                last = {}  # another host can be writing a partial line
            return start, last if isinstance(last, dict) and last.get("type") == "end" else {}

    def runs(self, n: int = 12) -> list[dict]:
        out = []
        paths = glob.iglob(os.path.join(glob.escape(self.state), "runs", "*.jsonl"))
        for f in heapq.nlargest(n, paths):
            try:
                start, end = self._run_edges(f)
            except (OSError, ValueError, RecursionError):
                continue
            u = end.get("usage") or {}
            if not isinstance(u, dict) or any(not isinstance(u.get(k, 0), int)
                                               for k in ("input", "cache_read", "cache_write", "output")):
                continue
            out.append({"id": os.path.basename(f)[:-6], "task": start.get("task", ""),
                        "provider": start.get("provider"), "model": start.get("model"), "t": start.get("t"),
                        "status": end.get("status", "running"), "steps": end.get("steps", 0),
                        "prompt": sum(u.get(k, 0) for k in ("input", "cache_read", "cache_write")),
                        "cached": u.get("cache_read", 0), "output": u.get("output", 0),
                        "raw_obs": end.get("raw_obs", 0), "sent_obs": end.get("sent_obs", 0),
                        "cost": end.get("cost"), "answer": end.get("answer", "")})
        return out

    # ------------------------------------------------------------ loop
    def handle(self, msg: dict):
        t = msg.get("type")
        if t == "start":
            self.start(msg)
        elif t == "desktop":
            # Local app signal, never sourced from model output or added to history.
            with self.replies:
                if msg.get("available") is True:
                    self.desktop.set()
                else:
                    self.desktop.clear()
                    self.desktop_epoch += 1
                self.replies.notify_all()
            if not self.desktop.is_set():
                self._discard_prepared()
        elif t == "approve":
            i = msg.get("id")
            with self.replies:
                if type(i) is int and i in self.waits and self.waits[i] is None:
                    self.waits[i] = msg.get("allow") is True
                    self.replies.notify_all()
        elif t == "answer":
            with self.replies:
                if self.asking and self.answer is None and isinstance(msg.get("text"), str):
                    self.answer = msg["text"]
                    self.replies.notify_all()
        elif t == "stop":
            self._stop()
            self._discard_prepared()
        elif t == "runs":
            self.send("runs", runs=self.runs(int(msg.get("n", 12))))
        elif t == "macros":
            store = MacroStore(os.path.join(self.state, "macros"))
            self.send("macros", macros=[{"name": m.name, "task": m.task, "steps": len(m.steps), "runs": m.runs}
                                        for m in store.all()])
        elif t == "providers":
            threading.Thread(target=self._probe_local, daemon=True).start()
        elif t == "prepare":
            self._schedule_prepare(msg)
        elif t == "env":
            allowed = {k: str(v) for k, v in (msg.get("vars") or {}).items()
                       if k == "PATH" or k.endswith("_API_KEY") or k.startswith("INFINITE_")}
            if any(os.environ.get(k) != v for k, v in allowed.items()):
                self.revision += 1
                os.environ.update(allowed)
                self.provider_cache.clear()
                self._discard_prepared()
                self.warmed.clear()
            threading.Thread(target=self._probe_local, daemon=True).start()
        elif t == "accounts":
            threading.Thread(target=self.accounts, daemon=True).start()
        elif t in ("login", "logout"):
            self.login(str(msg.get("account", "")), t == "logout", bool(msg.get("new")))
        elif t == "models":
            def models():
                try:
                    provider = self._provider({"provider": "chatgpt"})
                    self.send("models", provider="chatgpt", choices=provider.choices())
                except Exception as e:
                    self.send("models", provider="chatgpt", choices=[], error=str(e))
            threading.Thread(target=models, daemon=True).start()
        elif t == "reset":
            self._discard_prepared()
            if self.busy:
                self.send("session", active=True)
                return
            self.end_session()
            self.send("session", active=False)
        elif t == "ping":
            self.send("pong", busy=self.busy)
        else:
            self.send("error", message=f"unknown message type {t!r}")

    def serve(self, inp=None) -> int:
        inp = inp or sys.stdin
        # Ready first; the 200 ms macOS bridge import and port probes happen behind it.
        self.send("ready", version=__version__, pid=os.getpid(), state=self.state, cwd=os.path.expanduser("~"),
                  providers=self.providers(), platform=sys.platform)
        threading.Thread(target=self._warm_up, daemon=True, name="infinite-warm").start()
        try:
            self._read_messages(inp)
        finally:
            self.closed = True
            self._stop()
            self._discard_prepared()
            if self.worker:
                self.worker.join(timeout=3)
            self.end_session()
        return 0

    def _read_messages(self, inp):
        for line in inp:
            if self.closed:
                break
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    raise ValueError("expected a message object")
            except (ValueError, RecursionError) as e:
                self.send("error", message=f"bad json: {e}")
                continue
            if msg.get("type") == "quit":
                break
            try:
                self.handle(msg)
            except Exception as e:
                self.send("error", message=f"{type(e).__name__}: {e}")


def _num(v, kind=float):
    try:
        import math
        if v in (None, ""):
            return None
        number = kind(v)
        return number if math.isfinite(number) and number >= 0 else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def main(state_dir: str | None = None) -> int:
    # stdout is the protocol channel: anything else a library prints must go to stderr.
    proto = sys.stdout
    sys.stdout = sys.stderr
    return Host(out=proto, state_dir=state_dir).serve()
