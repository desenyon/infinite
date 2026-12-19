"""infinite — command line."""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

from . import __version__, dsl, prompts, tokens
from .agent import Agent, Cascade, Limits
from .macros import MacroStore
from .tools import Context, Registry, default_toolsets

TTY = sys.stdout.isatty()


def c(code: str, s: str) -> str:
    return f"\x1b[{code}m{s}\x1b[0m" if TTY else s


def _state_dir(args) -> str:
    return os.path.abspath(args.state or os.environ.get("INFINITE_HOME") or ".infinite")


class _Hooks:
    """Bridges blocking prompts (approval, ask) with the live UI, which must pause around input()."""

    def __init__(self):
        self.tui = None

    def prompt(self, text: str) -> str:
        if self.tui:
            self.tui.pause()
        try:
            return input(text)
        finally:
            if self.tui:
                self.tui.resume()


def _registry(args, interactive: bool, hooks: _Hooks | None = None) -> Registry:
    hooks = hooks or _Hooks()

    def approve(cmd: str) -> bool:
        v = reg.ctx.policy.verdict(cmd) if reg.ctx.policy else None
        if getattr(args, "yolo", False) and not (v and v[0] == "confirm"):
            return True
        if interactive and sys.stdin.isatty():
            ans = hooks.prompt(c("33", f"\nallow risky command?\n  {cmd}\n[y/N] "))
            return ans.strip().lower() in ("y", "yes")
        return False

    from .policy import Policy

    def review(cmd, reason):
        return interactive and sys.stdin.isatty() and hooks.prompt(
            f"Review {reason}\n{cmd}\nAllow once? [y/N] ").strip().lower() in ("y", "yes")

    policy = Policy.effective(_state_dir(args))
    reg = Registry(default_toolsets(), Context(result_budget=getattr(args, "result_budget", 1200), approve=approve,
                                               policy=policy, review=review if interactive and sys.stdin.isatty() else None,
                                               allow_code=args.cmd == "exec" or getattr(args, "allow_code", False),
                                               allow_capture=args.cmd in {"exec", "observe"},
                                               allow_pointer=getattr(args, "allow_pointer", False)))
    for name in filter(None, (getattr(args, "toolsets", "") or "").split(",")):
        res = reg.load([name.strip()])
        if not res.ok:
            print(c("33", res.text), file=sys.stderr)
    return reg


def _printer(verbose: bool):
    """Plain line output for pipes, CI and logs."""
    def on(kind: str, d: dict):
        if kind == "step":
            print(c("1", f"── step {d['n']}"))
        elif kind == "step_end":
            u = d["usage"]
            print(c("2", f"   {d['latency']:.1f}s · new {u.input + u.cache_write:,} · cached {u.cache_read:,} · "
                         f"out {u.output:,}" + (" · stream cut at failure" if d.get("stop") == "aborted" else "")))
        elif kind == "action":
            print(c("36", "  " + d["command"].replace("\n", "\n  ")))
        elif kind == "result":
            mark = c("32", "✓") if d["ok"] else c("31", "✗")
            if d.get("verified"):
                mark += " verified"
            saved = f" (raw {d['raw_tokens']:,})" if (d.get("raw_tokens") or 0) > d["tokens"] else ""
            body = d["text"] if verbose else d["text"][:400] + ("…" if len(d["text"]) > 400 else "")
            print(f"  {mark} [{d['index']}] {d['tokens']:,} tok{saved}")
            if body.strip():
                print(c("2", "    " + body.replace("\n", "\n    ")))
        elif kind == "escalate":
            print(c("33", f"  ↑ escalated {d['from']} → {d['to']} ({d['reason']})"))
        elif kind == "compact":
            print(c("35", f"  ⟲ compacted context {d['before']:,} → {d['after']:,} tok"))
        elif kind == "macro":
            print(c("35", f"⟲ replaying cached trajectory {d['name']} ({d['steps']} steps, no model calls)"))
        elif kind == "replay":
            print(("  ✓ " if d["ok"] else "  ✗ ") + d["command"].splitlines()[0])
        elif kind == "macro_saved":
            print(c("35", f"saved trajectory {d['name']} ({d['steps']} steps) — identical tasks now replay free"))
        elif kind == "finish":
            print(c("1", f"\n{d['status']}: {d['answer']}"))
            print(c("2", d["summary"] + f" · run {d['run']}"))
    return on


def _drive(args, provider, task: str, reg: Registry, hooks: _Hooks, use_macros: bool, strong=None) -> int:
    state = _state_dir(args)
    fancy = sys.stdout.isatty() and not getattr(args, "plain", False)
    tui = None
    if fancy:
        from .tui import TUI

        tui = hooks.tui = TUI(verbose=getattr(args, "verbose", False))
    limits = _limits(args, reg)
    agent = Agent(provider, reg, budget=getattr(args, "budget", 24_000), max_steps=getattr(args, "max_steps", 40),
                  max_output=getattr(args, "max_output", 1024),
                  macros=MacroStore(os.path.join(state, "macros")), state_dir=state,
                  on_event=tui.on if tui else _printer(getattr(args, "verbose", False)),
                  ask_user=(lambda q: hooks.prompt(c("33", f"\n? {q}\n> "))) if sys.stdin.isatty() else None,
                  cache_ttl=getattr(args, "cache_ttl", "5m"),
                  cascade=Cascade(strong, after=getattr(args, "escalate_after", 2)) if strong else None,
                  limits=limits)
    follow = getattr(args, "follow", False) and sys.stdin.isatty()
    try:
        res = None
        while True:
            if tui:
                with tui:
                    res = agent.run(task, use_macros=use_macros, follow_up=res is not None)
            else:
                res = agent.run(task, use_macros=use_macros, follow_up=res is not None)
            if not follow:
                break
            task = hooks.prompt(c("36", "\n› follow-up (enter to finish) ")).strip()
            if not task:
                break
            if agent.base_provider.name == "native" and args.provider != "native":
                from .tools.objects import resolve_request
                from .providers import make
                if not resolve_request(task):
                    agent.provider = agent.base_provider = make(args.provider, args.model, args.base_url,
                                                                cache_ttl=args.cache_ttl)
                    if args.cascade:
                        strong = make(args.provider, args.cascade, args.base_url, cache_ttl=args.cache_ttl)
                        agent.cascade = Cascade(strong, after=args.escalate_after)
    finally:
        reg.close()
    return 0 if res and res.status == "done" else 1


def _limits(args, reg: Registry) -> Limits:
    p = reg.ctx.policy
    cap = lambda a, b: b if a is None else a if b is None else min(a, b)
    if p and p.max_steps:
        args.max_steps = min(getattr(args, "max_steps", 40), p.max_steps)
    return Limits(max_cost=cap(getattr(args, "max_cost", None), p.max_cost if p else None),
                  max_tokens=cap(getattr(args, "max_tokens", None), p.max_tokens if p else None))


def cmd_run(args):
    from .providers import make

    task = " ".join(args.task) or sys.stdin.read()
    from .tools.objects import resolve_request
    direct = resolve_request(task)
    provider = make("native") if direct else make(args.provider, args.model, args.base_url, cache_ttl=args.cache_ttl)
    strong = make(args.provider, args.cascade, args.base_url, cache_ttl=args.cache_ttl) if args.cascade and not direct else None
    hooks = _Hooks()
    reg = _registry(args, interactive=True, hooks=hooks)
    return _drive(args, provider, task, reg, hooks, use_macros=not args.no_macros, strong=strong)


def cmd_demo(args):
    from . import demo

    root = demo.workspace()
    hooks = _Hooks()
    reg = Registry(default_toolsets(), Context(cwd=root))
    print(c("2", f"demo workspace: {root} (scripted model, real tools)"))
    return _drive(args, demo.provider(args.pace), demo.TASK, reg, hooks, use_macros=False)


def cmd_exec(args):
    """Run protocol commands directly, no model: for humans, scripts and debugging."""
    text = " ".join(args.commands) if args.commands else sys.stdin.read()
    reg = _registry(args, interactive=True)
    reg.loaded |= {n for n, ts in reg.toolsets.items() if ts.check() is None}  # humans need no docs
    parsed = dsl.parse(text.replace("\\n", "\n"), reg.commands())
    rc = 0
    try:
        for i, a in enumerate(parsed.actions, 1):
            if a.name in ("done", "ask"):
                continue
            r = reg.execute(a)
            n = tokens.count(r.text)
            raw = f", raw {r.raw_tokens:,}" if r.raw_tokens > n else ""
            print(c("2", f"[{i}{'' if r.ok else ' ✗'}] {a.raw.splitlines()[0]}  ({n:,} tok{raw})"))
            print(r.text)
            if not r.ok:
                rc = 1
                break
    finally:
        reg.close()
    return rc


def cmd_prompt(args):
    reg = _registry(args, interactive=False)
    system = prompts.system(reg.prompt_docs())
    print(system)
    print(c("2", f"\n— system prompt: {tokens.count(system):,} tokens"))
    for ts in reg.toolsets.values():
        print(c("2", f"  {ts.name:7} docs {tokens.count(ts.render()):>4} tok{' (core)' if ts.core else ' (lazy)'}"))
    return 0


def cmd_observe(args):
    """Show what the model would see for a UI, with token costs vs a screenshot."""
    from .tools.screen import display_points

    reg = _registry(args, interactive=False)
    reg.loaded |= {n for n, ts in reg.toolsets.items() if ts.check() is None}
    w, h = display_points()
    shot = tokens.image_tokens(int(w * 2), int(h * 2))
    try:
        if args.kind == "ax":
            line = "ax tree " + " ".join(args.target)
        elif args.kind == "web":
            line = "web open " + " ".join(args.target)
        else:
            line = "screen ocr"
        r = reg.execute(dsl.parse(line, reg.commands()).actions[0])
        print(r.text)
        n = tokens.count(r.text)
        print(c("2", f"\n— {n:,} tokens as text vs ~{shot:,} for one full-screen screenshot ({shot / max(n, 1):.1f}x)"))
        return 0 if r.ok else 1
    finally:
        reg.close()


def cmd_macro(args):
    store = MacroStore(os.path.join(_state_dir(args), "macros"))
    if args.action == "ls":
        for m in store.all():
            p = f" params={','.join(m.params)}" if m.params else ""
            print(f"{m.name:24} {len(m.steps):>3} steps  runs {m.runs} fail {m.failures}{p}  — {m.task[:60]}")
        return 0
    if not args.name:
        print("name required", file=sys.stderr)
        return 2
    if args.action == "show":
        m = store.get(args.name)
        print(json.dumps(m.__dict__, indent=1, ensure_ascii=False) if m else "not found")
        return 0 if m else 1
    if args.action == "rm":
        return 0 if store.delete(args.name) else 1
    if args.action == "save":  # from a run trace
        from .ledger import load

        runs = sorted(glob.glob(os.path.join(_state_dir(args), "runs", f"{args.run or '*'}*.jsonl")))
        if not runs:
            print("no run found", file=sys.stderr)
            return 1
        ev = load(runs[-1])
        steps = [a for e in ev if e["type"] == "step" for a in e["actions"]
                 if not a.split(" ", 1)[0] in ("read", "grep", "ls", "use")]
        task = ev[0]["task"]
        m = store.save(args.name, task, steps)
        print(f"saved {m.name}: {len(steps)} steps; edit {store._path(m.name)} to add {{params}}")
        return 0
    if args.action == "run":
        m = store.get(args.name)
        if not m:
            print("not found", file=sys.stderr)
            return 1
        values = dict(kv.split("=", 1) for kv in args.params)
        reg = _registry(args, interactive=True)
        agent = Agent(None, reg, on_event=_printer(False))  # type: ignore[arg-type]
        try:
            ok, done, note = agent.replay(m, values)
        finally:
            reg.close()
        print(("ok" if ok else f"failed: {note}") + f" ({len(done)} steps, 0 tokens)")
        return 0 if ok else 1
    return 2


def cmd_login(args):
    from . import auth

    if args.account in auth.REFUSED:
        print(c("33", auth.REFUSED[args.account]))
        return 1

    def opener(url):
        import webbrowser

        print(c("2", "Opening your browser to sign in…"))
        webbrowser.open(url)

    try:
        info = auth.login(args.account, opener=opener)
    except Exception as e:
        print(c("31", f"✗ {e}"))
        return 1
    who = info.get("who") or ""
    plan = f" ({info['plan']})" if info.get("plan") else ""
    print(c("32", f"✓ connected {auth.ACCOUNTS[args.account]['label']}") + (f" as {who}{plan}" if who else ""))
    print(c("2", f"use it: infinite run -p {args.account} \"…\""))
    return 0


def cmd_logout(args):
    from . import auth

    try:
        auth.logout(args.account)
    except RuntimeError as err:
        print(str(err), file=sys.stderr)
        return 1
    print(f"disconnected {args.account}")
    return 0


def cmd_accounts(args):
    from . import auth

    for a in auth.status():
        mark = c("32", "●") if a["connected"] else c("2", "○")
        who = f"  {a['who']}" if a["who"] else ""
        print(f"{mark} {a['id']:<11} {a['detail']}{who}")
    for name, why in auth.REFUSED.items():
        print(c("2", f"– {name:<11} {why}"))
    return 0


def cmd_runs(args):
    from .ledger import load

    files = sorted(glob.glob(os.path.join(_state_dir(args), "runs", "*.jsonl")))
    if args.id:
        files = [f for f in files if os.path.basename(f).startswith(args.id)]
    for f in files[-args.n:]:
        ev = load(f)
        end = next((e for e in reversed(ev) if e["type"] == "end"), None)
        start = ev[0]
        if end:
            u = end["usage"]
            prompt = u["input"] + u["cache_read"] + u["cache_write"]
            print(f"{os.path.basename(f)[:-6]}  {end['status']:9} steps {end['steps']:>3}  prompt {prompt:>8,} "
                  f"out {u['output']:>6,}  obs {end['sent_obs']:,}/{end['raw_obs']:,}  — {start['task'][:50]}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="infinite", description="Token-frugal computer-use runtime.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--state", help="state dir (default ./.infinite or $INFINITE_HOME)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("-t", "--toolsets", default="", help="preload toolsets, e.g. ax,web")
        sp.add_argument("--result-budget", type=int, default=1200, help="max tokens per command result")
        sp.add_argument("--allow-code", action="store_true", help="enable arbitrary code including scripts and shell")
        sp.add_argument("--allow-pointer", action="store_true", help="allow interactive review after a failed AX search")
        sp.add_argument("--yolo", action="store_true", help="allow risky commands without asking")

    r = sub.add_parser("run", help="run a task with a model")
    r.add_argument("task", nargs="*")
    r.add_argument("-p", "--provider", default=os.environ.get("INFINITE_PROVIDER", "anthropic"))
    r.add_argument("-m", "--model")
    r.add_argument("--base-url")
    r.add_argument("--budget", type=int, default=24_000, help="context token budget before compaction")
    r.add_argument("--max-steps", type=int, default=40)
    r.add_argument("--max-output", type=int, default=1024)
    r.add_argument("--no-macros", action="store_true")
    r.add_argument("--cascade", metavar="MODEL", help="start on --model, escalate to MODEL when it stalls")
    r.add_argument("--escalate-after", type=int, default=2, help="stalled steps before escalating")
    r.add_argument("--max-cost", type=float, help="estimate the next call against a USD budget, requires pricing")
    r.add_argument("--max-tokens", type=int, help="estimated prompt plus output reservation")
    r.add_argument("-f", "--follow", action="store_true", help="keep the session open for follow-up tasks")
    r.add_argument("-v", "--verbose", action="store_true")
    r.add_argument("--plain", action="store_true", help="line output instead of the live UI")
    r.add_argument("--cache-ttl", choices=["5m", "1h"], default="5m",
                   help="Anthropic cache lifetime; 1h pays off when steps wait on you")
    common(r)
    r.set_defaults(fn=cmd_run)

    dm = sub.add_parser("demo", help="scripted session with real tools; no API key needed")
    dm.add_argument("--pace", type=float, default=0.012, help="seconds per streamed chunk")
    dm.add_argument("--plain", action="store_true")
    dm.add_argument("-v", "--verbose", action="store_true")
    dm.set_defaults(fn=cmd_demo)

    e = sub.add_parser("exec", help="run protocol commands directly (no model)")
    e.add_argument("commands", nargs="*")
    common(e)
    e.set_defaults(fn=cmd_exec)

    pr = sub.add_parser("prompt", help="print the system prompt and its token cost")
    common(pr)
    pr.set_defaults(fn=cmd_prompt)

    o = sub.add_parser("observe", help="show a UI as the model sees it, with token costs")
    o.add_argument("kind", choices=["ax", "web", "screen"])
    o.add_argument("target", nargs="*")
    common(o)
    o.set_defaults(fn=cmd_observe)

    m = sub.add_parser("macro", help="cached trajectories")
    m.add_argument("action", choices=["ls", "show", "run", "rm", "save"])
    m.add_argument("name", nargs="?")
    m.add_argument("params", nargs="*", help="k=v for run")
    m.add_argument("--run", help="run id prefix for save (default latest)")
    common(m)
    m.set_defaults(fn=cmd_macro)

    lg = sub.add_parser("login", help="connect a subscription or account (chatgpt, openrouter)")
    lg.add_argument("account", choices=["chatgpt", "openrouter", "github", "anthropic"])
    lg.set_defaults(fn=cmd_login)
    lo = sub.add_parser("logout", help="disconnect an account")
    lo.add_argument("account", choices=["chatgpt", "openrouter"])
    lo.set_defaults(fn=cmd_logout)
    sub.add_parser("accounts", help="connected accounts").set_defaults(fn=cmd_accounts)

    rs = sub.add_parser("runs", help="token reports of past runs")
    rs.add_argument("id", nargs="?")
    rs.add_argument("-n", type=int, default=20)
    rs.set_defaults(fn=cmd_runs)

    u = sub.add_parser("ui", help="live dashboard of runs, tokens and trajectories")
    u.add_argument("--port", type=int, default=7878)
    u.add_argument("--no-open", action="store_true", help="do not open a browser")
    u.set_defaults(fn=lambda a: __import__("infinite.ui.server").ui.server.serve(
        _state_dir(a), a.port, not a.no_open))

    sub.add_parser("host", help="JSON-lines agent host for native front ends (stdio)").set_defaults(
        fn=lambda a: __import__("infinite.host").host.main(a.state))
    sub.add_parser("mcp", help="serve tools over MCP stdio").set_defaults(fn=lambda a: __import__("infinite.mcp").mcp.serve())
    sub.add_parser("bench", help="measure token savings on this machine").set_defaults(fn=lambda a: __import__("infinite.bench").bench.main())

    args = p.parse_args(argv)
    try:
        sys.exit(args.fn(args) or 0)
    except KeyboardInterrupt:
        sys.exit(130)
    except ValueError as err:
        print(c("31", f"error: {err}"), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
