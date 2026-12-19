"""Tool registry with lazily-loaded toolsets.

The prompt carries full docs only for core toolsets plus a one-line index of the rest. A model
loads a toolset with `use NAME` (or implicitly by calling one of its commands), paying for its docs
once, appended to history so the cached prefix is never invalidated.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, replace
from typing import Callable

from .. import compress, tokens

if False:  # typing only
    from ..policy import Policy
from ..dsl import Action

# Fixed, foreground-only browser operations validate a concrete destination
# and request their own review before dispatch.
_NAVIGATION = {"chrome open", "browse", "launch"}


@dataclass
class Image:
    data_b64: str
    media_type: str
    width: int
    height: int


@dataclass
class Result:
    text: str
    ok: bool = True
    images: list[Image] = field(default_factory=list)
    stale_key: str | None = None  # a later result with the same key supersedes this one
    raw_tokens: int = 0  # size before compression/diffing (for savings accounting)
    replay: str | None = None  # stable re-executable form for macros ("" = skip on replay)
    denied: bool = False
    uncertain: bool = False
    verified: bool = False
    data: dict = field(default_factory=dict)
    observe: bool = False  # pure observation; skipped when replaying a macro


@dataclass
class Tool:
    name: str  # "read" or "ax press"
    usage: str
    help: str
    fn: Callable[[Action, "Context"], Result]
    observe: bool = False


@dataclass
class Toolset:
    name: str
    summary: str
    tools: list[Tool]
    doc: str = ""
    core: bool = False
    check: Callable[[], str | None] = lambda: None  # None = available, else reason
    close: Callable[["Context"], None] | None = None

    def render(self) -> str:
        width = max(len(t.usage) for t in self.tools)
        lines = [f"{t.usage.ljust(width)}  {t.help}" for t in self.tools]
        if self.doc:
            lines.append(self.doc.strip())
        return "\n".join(lines)


DANGEROUS = re.compile(
    r"(^|[;&|]\s*)(sudo|su)\s|rm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+(/|~|\$HOME|\*)(\s|$)|"
    r"\bmkfs\b|\bdd\s+if=|>\s*/dev/(sd|disk)|\bshutdown\b|\breboot\b|"
    r"git\s+push\s+.*(--force|-f)\b|curl[^|]*\|\s*(ba|z)?sh|wget[^|]*\|\s*(ba|z)?sh|"
    r"\bchmod\s+-R\s+777\s+/|:\(\)\s*\{\s*:\|:&\s*\};:"
)


@dataclass
class Context:
    cwd: str = field(default_factory=os.getcwd)
    result_budget: int = 1200  # max tokens per command result
    state: dict = field(default_factory=dict)  # per-toolset scratch (shell, ax ids, browser...)
    approve: Callable[[str], bool] | None = None  # asked for risky commands; None = deny
    on_event: Callable[[str, dict], None] | None = None  # UI side-channel (e.g. on-screen targets)
    policy: "Policy | None" = None
    review: Callable[[str, str], bool] | None = None  # interactive only, never bypassed by Auto
    allow_code: bool = False
    wait_for_desktop: Callable[[str], bool] | None = None
    allow_pointer: bool = False
    allow_capture: bool = False
    confirm: bool = False
    policy_review: bool = False
    cancelled: Callable[[], bool] = lambda: False

    # Per-turn preference from the desktop host. Only a deterministic match
    # of the user's current request creates a one-operation authorization.
    hands_off_navigation: bool = False
    direct_navigation: bool = False
    desktop_available: Callable[[], bool] = lambda: True

    def review_navigation(self, text: str) -> None:
        rule = self.policy.verdict(text) if self.policy else None
        if rule and rule[0] == "deny":
            raise Denied("denied by policy")
        if not self.direct_navigation or self.policy_review or (rule and rule[0] == "confirm"):
            self.require_review(text, "foreground")
        if self.cancelled() or not self.desktop_available():
            raise Denied("desktop no longer available")

    def require_review(self, text: str, reason: str):
        if not self.review or not self.review(text, reason) or self.cancelled():
            raise Denied(f"{reason} requires explicit approval")

    def signal(self, event: str, **data) -> None:
        """Tell a UI what a tool is touching. Never affects the result the model sees."""
        if self.on_event:
            try:
                self.on_event(event, data)
            except Exception:
                pass

    def guard(self, what: str) -> str | None:
        """Return a denial message unless the command may run. Order: policy deny > policy allow >
        policy confirm > built-in risky-command policy; confirmations go to `approve`."""
        v = self.policy.verdict(what) if self.policy else None
        if v and v[0] == "deny":
            return f"denied by policy rule /{v[1]}/; choose another approach"
        if v and v[0] == "allow":
            return None
        if not (v or DANGEROUS.search(what)):
            return None
        if self.approve and self.approve(what):
            return None
        why = f"policy rule /{v[1]}/ needs approval" if v else "command matches the risky-command policy"
        return f"denied: {why}; choose a safer approach"

    def app_guard(self, app: str | None) -> None:
        if self.policy and self.policy.app_blocked(app):
            raise UsageError(f"{app} is off-limits by policy")

    def fit(self, text: str, budget: int | None = None) -> tuple[str, int]:
        raw = tokens.count(text)
        return compress.compress(text, budget or self.result_budget), raw


class Registry:
    def __init__(self, toolsets: list[Toolset], ctx: Context | None = None):
        self.ctx = ctx or Context()
        self.toolsets = {}
        self.blocked = set()
        for ts in toolsets:
            enabled = []
            for tool in ts.tools:
                code = ts.name in {"shell", "term"} or tool.name in {"osa", "jxa", "shortcuts run", "web eval"}
                capture = tool.name in {"screen shot", "screen ocr"}
                pointer = tool.name in {"screen fallback", "screen click"}
                if ((code and not self.ctx.allow_code) or (capture and not self.ctx.allow_capture)
                        or (pointer and not (self.ctx.allow_pointer and self.ctx.review))):
                    self.blocked.add(tool.name)
                else:
                    enabled.append(tool)
            if enabled:
                if len(enabled) != len(ts.tools):
                    summary = {"app": "app dictionaries, Shortcuts list and clipboard",
                               "screen": "reviewed visual fallback after ax find"}.get(ts.name, ts.summary)
                    ts = replace(ts, tools=enabled, summary=summary, doc="")
                self.toolsets[ts.name] = ts
        self.loaded = {t.name for t in self.toolsets.values() if t.core}
        self.by_name: dict[str, tuple[Toolset, Tool]] = {}
        for ts in toolsets:
            for tool in ts.tools:
                self.by_name[tool.name] = (ts, tool)

    def commands(self) -> set[str]:
        return {n.split(" ", 1)[0] for n in self.by_name} | {"use"}

    def prompt_docs(self) -> str:
        parts = []
        for ts in self.toolsets.values():
            if ts.name in self.loaded:
                parts.append(ts.render())
        lazy = [ts for ts in self.toolsets.values() if ts.name not in self.loaded]
        if lazy:
            parts.append("Load more with `use NAME` (docs appear once):")
            for ts in lazy:
                parts.append(f"  {ts.name:7} {ts.summary}")
        return "\n".join(parts)

    def resolve(self, action: Action) -> tuple[Toolset, Tool, Action] | None:
        if action.args:
            key = f"{action.name} {action.args[0]}"
            if key in self.by_name:
                ts, tool = self.by_name[key]
                rest = action.argstr.split(None, 1)[1] if " " in action.argstr.strip() else ""
                return ts, tool, replace(action, args=action.args[1:], argstr=rest)
        if action.name in self.by_name:
            ts, tool = self.by_name[action.name]
            return ts, tool, action
        return None

    def load(self, names: list[str]) -> Result:
        out = []
        for name in names:
            ts = self.toolsets.get(name)
            if not ts:
                return Result(f"unknown toolset {name!r}; have: {', '.join(self.toolsets)}", ok=False)
            why = ts.check()
            if why:
                return Result(f"{name} unavailable: {why}", ok=False)
            if name not in self.loaded:
                self.loaded.add(name)
                out.append(f"[{name}]\n{ts.render()}")
            else:
                out.append(f"[{name}] already loaded")
        return Result("\n".join(out), observe=True, replay="")

    def execute(self, action: Action, *, with_docs: bool = True, direct_request: bool = False) -> Result:
        # One command can consume the previous observation. Even an invalid
        # intervening command burns both kinds of evidence.
        miss = self.ctx.state.pop("ax_miss", None)
        permit = self.ctx.state.pop("pointer", None)
        if action.partial or self.ctx.cancelled():
            return Result("partial or cancelled action", ok=False)
        if action.name == "use":
            return self.load(action.args)
        hit = self.resolve(action)
        if not hit:
            return Result(f"unknown command {action.name!r}", ok=False)
        ts, tool, sub = hit
        ctx = self.ctx
        if tool.name in self.blocked:
            return Result(f"{tool.name} is disabled for this session", ok=False, denied=True, replay="")
        verdict = ctx.policy.verdict(action.raw) if ctx.policy else None
        if verdict and verdict[0] == "deny":
            ctx.state.pop("pointer", None)
            return Result("denied by policy", ok=False, denied=True, replay="")
        if ts.name in {"shell", "term", "app"} and re.search(
                r"\b(pyautogui|cliclick|CGEventPost|CGEventCreateMouseEvent|MouseClick|pynput)\b"
                r"|System Events.*?\b(click|keystroke|key\s*code)\b", action.raw, re.I | re.S):
            return Result("desktop input must go through reviewed native tools", ok=False, denied=True, replay="")
        interactive = (ts.name in {"ax", "screen", "term", "shell"}
                       or tool.name in {"osa", "jxa", "shortcuts run", "clip", "clip set"}
                       or tool.name in _NAVIGATION
                       or ts.name == "web" and (os.getenv("INFINITE_CDP") or os.getenv("INFINITE_HEADLESS") == "0"))
        if interactive and ctx.wait_for_desktop and not ctx.wait_for_desktop(tool.name):
            return Result("desktop unavailable or stopped", ok=False, denied=True, replay="")
        prefix = ""
        if ts.name not in self.loaded and not with_docs:
            # Native receipts go directly to the user. Keep model docs lazy
            # for any later turn that actually needs the toolset.
            if why := ts.check():
                return Result(f"{ts.name} unavailable: {why}", ok=False)
        elif ts.name not in self.loaded:
            loaded = self.load([ts.name])
            if not loaded.ok:
                return loaded
            prefix = loaded.text + "\n---\n"
        try:
            focused = tool.name in {"ax type", "ax key", "ax focus", "ax open"}
            if tool.name in _NAVIGATION:
                ctx = replace(ctx, direct_navigation=direct_request and ctx.hands_off_navigation,
                              policy_review=ctx.policy_review or bool(verdict and verdict[0] == "confirm"))
            elif tool.name in {"write", "edit", "copy", "object"}:
                if verdict and verdict[0] == "confirm":
                    ctx = replace(ctx, confirm=True, policy_review=True)
            elif tool.name not in {"screen click", "ax key", "ax type"}:
                if focused:
                    ctx.require_review(action.raw, "foreground")
                elif verdict and verdict[0] == "confirm" and ts.name not in {"shell", "term"}:
                    ctx.require_review(action.raw, "policy")
                elif ctx.confirm and not tool.observe and ts.name != "objects":
                    # Only the explicit URL at the start of a user's read
                    # request may open in an isolated headless browser.
                    auto_read = (direct_request and ctx.hands_off_navigation and not interactive
                                 and tool.name == "web open" and len(sub.args) == 1
                                 and sub.args[0].lower().startswith("https://"))
                    if not auto_read:
                        ctx.require_review(action.raw, "confirm")
            if ctx.cancelled():
                return Result("cancelled", ok=False)
            if tool.name not in {"object", "lines", "copy"} and tool.name not in _NAVIGATION:
                ctx.signal("route", route=ts.name, operation=tool.name, foreground=focused or tool.name == "screen click")
            if tool.name == "screen fallback" and miss:
                ctx.state["ax_miss"] = miss
            if tool.name == "screen click" and permit:
                ctx.state["pointer"] = permit
            res = tool.fn(sub, ctx)
        except Denied as e:
            res = Result(str(e), ok=False, denied=True, replay="")
        except UncertainEffect as e:
            res = Result(f"Outcome uncertain. Inspect before retrying. {e}", ok=False, uncertain=True, replay="")
        except UsageError as e:
            res = Result(f"usage: {tool.usage}" + (f" ({e})" if str(e) else ""), ok=False)
        except Exception as e:  # tools must never crash the loop
            uncertain = not tool.observe
            note = "Outcome uncertain. Inspect before retrying. " if uncertain else ""
            res = Result(f"{note}error: {type(e).__name__}: {e}", ok=False, uncertain=uncertain)
        res.observe = res.observe or tool.observe
        if prefix:
            res.text = prefix + res.text
        if res.replay is None:
            res.replay = "" if res.observe else action.raw
        return res

    def close(self):
        for ts in self.toolsets.values():
            if ts.close:
                try:
                    ts.close(self.ctx)
                except Exception:
                    pass


class Denied(Exception):
    """Stop an agent turn when the reviewer declines a proposed effect."""


class UncertainEffect(Exception):
    """Dispatch may have succeeded, so further mutations must stop."""


class UsageError(Exception):
    pass


def default_toolsets() -> list[Toolset]:
    from . import fs, shell, ax_macos, web, screen, script, term, objects

    return [objects.toolset(), shell.toolset(), fs.toolset(), term.toolset(), script.toolset(), ax_macos.toolset(), web.toolset(),
            screen.toolset()]


def child_env():
    """Avoid passing provider credentials directly to subprocesses. This is not a sandbox."""
    import os
    return {k: v for k, v in os.environ.items()
            if not k.upper().endswith(("_API_KEY", "_TOKEN", "_PASSWORD", "_SECRET", "_AUTH"))}
