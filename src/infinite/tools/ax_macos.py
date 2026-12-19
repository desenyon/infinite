"""macOS accessibility tree as a compact, diffable, id-addressed outline.

A 1440x900 screenshot costs ~1.7k tokens and tells the model *where* things are; the AX tree costs a
few hundred and tells it *what* they are, with ids it can act on directly (no coordinates, no
misclicks). Re-observations and post-action observations are diffs.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
import threading
from dataclasses import dataclass, field

from .. import diff, tokens
from ..dsl import Action
from . import Context, Result, Tool, Toolset, UsageError

ROLE = {
    "AXStaticText": "text", "AXTextField": "field", "AXTextArea": "textarea", "AXButton": "button",
    "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXPopUpButton": "popup",
    "AXMenuButton": "menubutton", "AXComboBox": "combo", "AXMenuItem": "menuitem",
    "AXMenuBarItem": "menu", "AXWindow": "window", "AXSheet": "sheet", "AXDialog": "dialog",
    "AXTabGroup": "tabs", "AXTab": "tab", "AXTable": "table", "AXOutline": "outline", "AXRow": "row",
    "AXCell": "cell", "AXColumn": "col", "AXList": "list", "AXImage": "img", "AXLink": "link",
    "AXSlider": "slider", "AXToolbar": "toolbar", "AXWebArea": "web", "AXHeading": "h",
    "AXSearchField": "search", "AXDisclosureTriangle": "disclose", "AXIncrementor": "stepper",
    "AXColorWell": "color", "AXSegmentedControl": "segments", "AXBrowser": "browser",
}
# Containers that add structure but no meaning: flattened when unlabeled.
LAYOUT = {"AXGroup", "AXSplitGroup", "AXScrollArea", "AXLayoutArea", "AXLayoutItem", "AXUnknown",
          "AXGenericElement", "AXRadioGroup", "AXCellContainer", "AXList", "AXSection"}
SKIP = {"AXSplitter", "AXGrowArea", "AXScrollBar", "AXValueIndicator", "AXRuler", "AXMenuBar",
        "AXColumn", "AXHandle"}
INERT = {"AXStaticText", "AXHeading", "AXToolbar", "AXWebArea"}  # no id: not actionable
CHROMIUM = ("com.google.chrome", "com.microsoft.edgemac", "com.brave.browser", "company.thebrowser",
            "org.chromium", "com.vivaldi", "com.operasoftware")
ID_RE = re.compile(r"^\s*#\d+ ")
ATTRS = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXEnabled", "AXFocused",
         "AXPlaceholderValue", "AXIdentifier", "AXChildren"]


_bridge = threading.Lock()


def trusted():
    # PyObjC resolves framework attributes lazily. Serialize first access with the host probe.
    with _bridge:
        import ApplicationServices as AS
        return bool(AS.AXIsProcessTrusted())


def _check() -> str | None:
    if sys.platform != "darwin":
        return "macOS only"
    try:
        import ApplicationServices as AS  # noqa: F401
        import AppKit  # noqa: F401
    except ImportError:
        return "install extras: uv pip install 'infinite[macos]'"
    if not trusted():
        return "grant Accessibility to this terminal (System Settings > Privacy & Security > Accessibility)"
    return None


@dataclass
class AXState:
    ids: dict[str, int] = field(default_factory=dict)  # path key -> id
    els: dict[int, tuple] = field(default_factory=dict)  # id -> (element, key, app)
    last: dict[str, str] = field(default_factory=dict)  # scope -> last outline sent
    next_id: int = 1
    web_enabled: set = field(default_factory=set)

    def id_for(self, key: str) -> int:
        if key not in self.ids:
            self.ids[key] = self.next_id
            self.next_id += 1
        return self.ids[key]


def _state(ctx: Context) -> AXState:
    return ctx.state.setdefault("ax", AXState())


# ---------------------------------------------------------------- AX primitives

def _is_err(v) -> bool:
    import ApplicationServices as AS

    if type(v).__name__ != "AXValueRef":
        return False
    err_t = getattr(AS, "kAXValueTypeAXError", getattr(AS, "kAXValueAXErrorType", 5))
    try:
        return AS.AXValueGetType(v) == err_t
    except Exception:
        return True


def _attrs(el) -> dict:
    import ApplicationServices as AS

    out = {}
    try:
        err, vals = AS.AXUIElementCopyMultipleAttributeValues(el, ATTRS, 0, None)
    except Exception:
        err, vals = 1, None
    if err == 0 and vals is not None:
        for k, v in zip(ATTRS, vals):
            if v is not None and not _is_err(v):
                out[k] = v
        return out
    for k in ATTRS:
        try:
            e, v = AS.AXUIElementCopyAttributeValue(el, k, None)
        except Exception:
            continue
        if e == 0 and v is not None:
            out[k] = v
    return out


def _get(el, attr):
    import ApplicationServices as AS

    try:
        e, v = AS.AXUIElementCopyAttributeValue(el, attr, None)
    except Exception:
        return None
    return v if e == 0 else None


def _scalar(v):
    if v is None or type(v).__name__ == "AXValueRef":
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v
    try:
        s = str(v)
    except Exception:
        return None
    return s


def _label(a: dict) -> str:
    for k in ("AXTitle", "AXDescription"):
        s = _scalar(a.get(k))
        if isinstance(s, str) and s.strip():
            return s.strip()
    if a.get("AXRole") in ("AXStaticText", "AXHeading"):
        s = _scalar(a.get("AXValue"))
        if isinstance(s, str) and s.strip():
            return s.strip()
    for k in ("AXPlaceholderValue", "AXIdentifier"):
        s = _scalar(a.get(k))
        if isinstance(s, str) and s.strip() and not s.startswith("_NS:"):
            return s.strip()
    return ""


def _clip(s: str, n: int = 80) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _apps():
    from AppKit import NSWorkspace

    return [a for a in NSWorkspace.sharedWorkspace().runningApplications() if a.activationPolicy() == 0]


def _find_app(name: str | None):
    from AppKit import NSWorkspace

    if not name:
        return NSWorkspace.sharedWorkspace().frontmostApplication()
    low = name.lower()
    # Regular apps first; then menu-bar (accessory) apps, which only match when named explicitly.
    regular = _apps()
    accessory = [a for a in NSWorkspace.sharedWorkspace().runningApplications() if a.activationPolicy() == 1]
    for apps in (regular, accessory):
        for pred in (lambda a: (a.localizedName() or "").lower() == low,
                     lambda a: (a.bundleIdentifier() or "").lower() == low,
                     lambda a: (a.localizedName() or "").lower().startswith(low)):
            matches = [a for a in apps if pred(a)]
            if len(matches) > 1:
                raise UsageError("ambiguous application, use a unique bundle identifier")
            if matches:
                return matches[0]
    raise UsageError(f"no running app {name!r}; try `ax apps` or `ax open {name}`")


def _app_el(app):
    import ApplicationServices as AS

    el = AS.AXUIElementCreateApplication(app.processIdentifier())
    try:
        AS.AXUIElementSetMessagingTimeout(el, 1.5)
    except Exception:
        pass
    return el


def _seg(a: dict, idx: int) -> str:
    return f"{a.get('AXRole', '?')}:{_label(a).replace('>', '›')[:60]}[{idx}]"


# ---------------------------------------------------------------- outline

@dataclass
class Walk:
    st: AXState
    app: str
    max_nodes: int = 300
    max_depth: int = 14
    lines: list[str] = field(default_factory=list)
    count: int = 0
    truncated: int = 0
    match: str | None = None  # find mode: only emit lines containing this
    max_chars: int = 6000  # token budget expressed in chars (~3.6 chars/token)
    chars: int = 0
    visits: int = 0

    def node(self, el, key: str, depth: int, indent: int, a: dict | None = None, parent_label: str = ""):
        # Web/Electron DOMs nest dozens of unlabeled wrappers: limit *visible* depth, not raw depth.
        if indent > self.max_depth or depth > 80:
            self.truncated += 1
            return
        if self.count >= self.max_nodes or self.chars >= self.max_chars:
            self.truncated += 1  # stop descending: walking hidden subtrees costs IPC per node
            return
        self.visits += 1
        a = a if a is not None else _attrs(el)
        role = a.get("AXRole", "")
        if self.match and not role:
            self.truncated += 1  # unreadable is not evidence that a control is absent
            return
        if role in SKIP:
            return
        label = _label(a)
        show = not ((role in LAYOUT and (not label or label == parent_label))
                    or (role == "AXImage" and not label)
                    or (role == "AXStaticText" and label and label in parent_label))  # echo of parent
        if show:
            line = self._line(el, key, a, role, label, indent)
            if self.match is None or self.match in label.lower() or self.match in ID_RE.sub("", line).lower():
                self.lines.append(line)
                self.count += 1
                self.chars += len(line) + 1
        seen: dict[str, int] = {}
        for child in a.get("AXChildren") or []:
            if depth >= 80 or indent + int(show) > self.max_depth:
                self.truncated += 1
                break
            if self.visits >= max(128, self.max_nodes * 4) or self.count >= self.max_nodes or self.chars >= self.max_chars:
                self.truncated += 1
                break
            ca = _attrs(child)
            base = f"{ca.get('AXRole', '?')}:{_label(ca)[:60]}"
            i = seen.get(base, 0)
            seen[base] = i + 1
            self.node(child, f"{key}>{_seg(ca, i)}", depth + 1, indent + (1 if show else 0), ca,
                      label or parent_label)

    def _line(self, el, key, a, role, label, indent) -> str:
        short = ROLE.get(role, role[2:].lower() if role.startswith("AX") else role)
        sub = a.get("AXSubrole")
        if sub in ("AXCloseButton", "AXMinimizeButton", "AXZoomButton", "AXFullScreenButton"):
            short = sub[2:-6].lower() + "-btn"
        parts = [" " * indent]
        if role not in INERT and not (role == "AXImage" and not label):
            i = self.st.id_for(key)
            self.st.els[i] = (el, key, self.app)
            parts.append(f"#{i} ")
        parts.append(short)
        flags = ""
        if a.get("AXEnabled") is False:
            flags += "!"
        if a.get("AXFocused") is True:
            flags += "*"
        parts.append(flags)
        if label:
            parts.append(f' "{_clip(label)}"')
        if role not in ("AXStaticText", "AXHeading"):
            v = _scalar(a.get("AXValue"))
            if isinstance(v, bool) or isinstance(v, (int, float)):
                parts.append(f" ={int(v)}")
            elif isinstance(v, str) and v.strip() and v.strip() != label:
                parts.append(f' ="{_clip(v, 120)}"')
        return "".join(parts)


def snapshot(ctx: Context, app_name: str | None, all_windows=False, from_id: int | None = None,
             max_nodes=300, match: str | None = None) -> tuple[str, str]:
    st = _state(ctx)
    if from_id is not None:
        el, key, app = _el(st, from_id)
        w = Walk(st, app, max_nodes=max_nodes, match=match, max_chars=int(ctx.result_budget * 5))
        w.node(el, key, 0, 0)
        scope = f"{app}#{from_id}"
    else:
        app = _find_app(app_name)
        name = app.localizedName()
        ctx.app_guard(name)
        root = _app_el(app)
        _enable_web_ax(st, app, root)
        w = Walk(st, name, max_nodes=max_nodes, match=match, max_chars=int(ctx.result_budget * 5))
        header = [f"app {name}" + (" (front)" if app.isActive() else "")]
        mb = _get(root, "AXMenuBar")
        if mb is not None and match is None:
            titles = [_label(_attrs(c)) for c in (_get(mb, "AXChildren") or [])[1:]]
            header.append("menus: " + " · ".join(t for t in titles if t))
        allw = list(_get(root, "AXWindows") or []) or [
            c for c in (_get(root, "AXChildren") or []) if _get(c, "AXRole") == "AXWindow"]
        if all_windows:
            wins = allw
        else:
            fw = _get(root, "AXFocusedWindow") or _get(root, "AXMainWindow")
            wins = [fw] if fw is not None else allw[:1]
        if not wins and (fw := _get(root, "AXFocusedWindow")) is not None:
            wins = [fw]
        base = f"{name}"
        seen: dict[str, int] = {}
        for win in wins:
            wa = _attrs(win)
            k = f"{wa.get('AXRole')}:{_label(wa)}"
            idx = seen.get(k, 0)
            seen[k] = idx + 1
            w.node(win, f"{base}>{_seg(wa, idx)}", 0, 0, wa)
        if not wins:
            header.append("(no windows)")
        w.lines = header + w.lines
        scope = name + (":all" if all_windows else "")
    if w.truncated:
        w.lines.append(f"… {w.truncated}+ more nodes; narrow with `ax find TEXT` or `ax tree --from #ID`")
    return "\n".join(w.lines), scope


def _enable_web_ax(st: AXState, app, root):
    """Chromium/Electron apps expose web content to AX only when a client asks for it."""
    pid = app.processIdentifier()
    if pid in st.web_enabled:
        return
    st.web_enabled.add(pid)
    import ApplicationServices as AS

    bundle = (app.bundleIdentifier() or "").lower()
    # Electron honours AXManualAccessibility. AXEnhancedUserInterface is global app state that
    # changes behaviour in non-browser apps (Finder exposes a recursive tree), so it is only
    # used for Chromium browsers.
    attrs = ["AXManualAccessibility"]
    if any(b in bundle for b in CHROMIUM):
        attrs.append("AXEnhancedUserInterface")
    ok = False
    for attr in attrs:
        try:
            ok = AS.AXUIElementSetAttributeValue(root, attr, True) == 0 or ok
        except Exception:
            continue
    if ok:
        time.sleep(0.25)  # the renderer builds its tree asynchronously


def _el(st: AXState, i: int):
    if i not in st.els:
        raise UsageError(f"unknown id #{i}; re-run `ax tree`")
    return st.els[i]


def resolve_path(key: str):
    """Re-find an element from a stable path key (used by macro replay)."""
    app_name, *segs = key.split(">")
    el = _app_el(_find_app(app_name))
    for seg in segs:
        role_label, _, idx = seg.rpartition("[")
        idx = int(idx.rstrip("]"))
        role, _, label = role_label.partition(":")
        seen = 0
        for child in _get(el, "AXChildren") or []:
            ca = _attrs(child)
            if ca.get("AXRole") == role and _label(ca).replace(">", "›")[:60] == label:
                if seen == idx:
                    el = child
                    break
                seen += 1
        else:
            raise UsageError(f"locator segment not found: {seg}")
    return el, key, app_name


def frame(el) -> tuple[float, float, float, float] | None:
    """Element frame in global top-left points, or None."""
    import ApplicationServices as AS

    pos, size = _get(el, "AXPosition"), _get(el, "AXSize")
    if pos is None or size is None:
        return None
    try:
        ok1, p = AS.AXValueGetValue(pos, AS.kAXValueCGPointType, None)
        ok2, s = AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
    except Exception:
        return None
    if not (ok1 and ok2) or s.width <= 0 or s.height <= 0:
        return None
    return float(p.x), float(p.y), float(s.width), float(s.height)


def _target(ctx: Context, ref: str, verb: str = ""):
    st = _state(ctx)
    hit = resolve_path(ref[1:]) if ref.startswith("@") else _el(st, int(ref.lstrip("#")))
    ctx.app_guard(hit[2])
    if verb and ctx.on_event:
        f = frame(hit[0])
        if f:
            ctx.signal("target", kind="ax", verb=verb, x=f[0], y=f[1], w=f[2], h=f[3],
                       label=_clip(_label(_attrs(hit[0])), 60), app=hit[2])
    return hit


def _observe(ctx: Context, app: str | None, scope_hint: str | None = None, **kw) -> tuple[str, int]:
    """Snapshot and return a diff against the last snapshot sent for the same scope."""
    st = _state(ctx)
    text, scope = snapshot(ctx, app, **kw)
    raw = tokens.count(text)
    prev = st.last.get(scope)
    st.last[scope] = text
    if prev is not None:
        d = diff.outline_diff(prev, text)
        if d is not None:
            return f"[diff vs last {scope}]\n{d}", raw
    return text, raw


DEICTIC = re.compile(r"\b(this|these|here|current(ly)?|selected|selection|highlighted|focused|"
                     r"window|page|tab|screen|on screen|open (one|doc|file|page))\b", re.I)


def glance(ctx: Context, pid: int, deep: bool = True, budget: int = 900) -> dict | None:
    """What the user was looking at when they invoked the agent, for the first message.

    `header` is always cheap: the app, its window title and what the window shows (document/URL).
    `detail` adds the selection and a compact AX outline, seeded as the last snapshot so the model's
    next `ax tree` is a diff. With it the first step acts instead of looking: one round trip, and that
    round trip's whole prompt, saved. Returns None when the pid is not a regular app.
    """
    from AppKit import NSRunningApplication

    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None or app.activationPolicy() != 0:
        return None
    name = app.localizedName() or "?"
    if ctx.policy and ctx.policy.app_blocked(name):
        return None  # never read a blocked app, not even its window title
    root = _app_el(app)
    win = _get(root, "AXFocusedWindow") or _get(root, "AXMainWindow")
    header = f"Frontmost app when invoked: {name}"
    if win is not None:
        title = _scalar(_get(win, "AXTitle"))
        if title:
            header += f' — window "{_clip(str(title), 100)}"'
        doc = _scalar(_get(win, "AXDocument"))
        if doc:
            header += f" · showing {_clip(str(doc), 160)}"
    detail = ""
    if deep:
        parts = []
        focused = _get(root, "AXFocusedUIElement")
        sel = _scalar(_get(focused, "AXSelectedText")) if focused is not None else None
        if isinstance(sel, str) and sel.strip():
            parts.append(f"selected text: {_clip(sel, 600)!r}")
        old = ctx.result_budget
        ctx.result_budget = budget
        try:
            text, _raw = _observe(ctx, name)
        finally:
            ctx.result_budget = old
        text, _ = ctx.fit(text, budget)
        parts.append("ax tree (ids valid):\n" + text)
        detail = "\n".join(parts)
    return {"app": name, "header": header, "detail": detail}


def wants_detail(task: str, app: str) -> bool:
    """Does the task point at what is on screen?"""
    return bool(DEICTIC.search(task)) or (len(app) > 2 and app.lower() in task.lower())


def forget(ctx: Context, app: str):
    """Drop a seeded snapshot the model never saw, so its next `ax tree` is full, not a diff."""
    _state(ctx).last.pop(app, None)


# ---------------------------------------------------------------- commands

def _flags(args: list[str]) -> tuple[list[str], dict]:
    pos, kw = [], {}
    it = iter(args)
    for a in it:
        if a == "--all":
            kw["all_windows"] = True
        elif a == "--full":
            kw["full"] = True
        elif a == "--from":
            kw["from_id"] = int(next(it).lstrip("#"))
        elif a == "--max":
            kw["max_nodes"] = int(next(it))
        else:
            pos.append(a)
    return pos, kw


def _tree(a: Action, ctx: Context) -> Result:
    pos, kw = _flags(a.args)
    full = kw.pop("full", False)
    app = pos[0] if pos else None
    if full:
        text, scope = snapshot(ctx, app, **kw)
        _state(ctx).last[scope] = text
        raw = tokens.count(text)
    else:
        text, raw = _observe(ctx, app, **kw)
    return Result(text, raw_tokens=raw, observe=True, stale_key=f"ax:{app or 'front'}")


def _find(a: Action, ctx: Context) -> Result:
    pos, kw = _flags(a.args)
    if not pos:
        raise UsageError()
    eligible = ctx.allow_pointer and ctx.review and len(a.args) == 1 and pos[0].strip() == pos[0]
    window = None
    if eligible:
        from . import screen
        try:
            window = screen.front_window()
        except Exception:
            pass  # foreground metadata is optional for structured queries
    text, scope = snapshot(ctx, pos[1] if len(pos) > 1 else None, match=pos[0].lower(),
                       max_nodes=kw.get("max_nodes", 40), all_windows=True)
    lines = [l.strip() for l in text.splitlines()[1:]]
    if window and not lines and scope == window[0] + ":all" and screen.front_window() == window:
        ctx.state["ax_miss"] = window, pos[0], time.monotonic() + 20
    return Result("\n".join(lines) or "(no match)", observe=True)


def _after(ctx: Context, app: str, delay: float = 0.35) -> str:
    until = time.monotonic() + delay
    try:
        text, _ = _observe(ctx, app)
        while text.endswith("(no change)") and time.monotonic() < until and not ctx.cancelled():
            time.sleep(0.04)
            text, _ = _observe(ctx, app)
        return "\n" + text
    except Exception as e:
        return f"\n(observe failed: {e})"


def _press(a: Action, ctx: Context) -> Result:
    import ApplicationServices as AS

    if not a.args:
        raise UsageError()
    el, key, app = _target(ctx, a.args[0], "press")
    for action in ("AXPress", "AXConfirm", "AXPick", "AXShowMenu"):
        if ctx.cancelled():
            return Result("cancelled", ok=False)
        status = AS.AXUIElementPerformAction(el, action)
        if status == 0:
            return Result(f"pressed{_after(ctx, app)}", replay=f"ax press @{key}")
        if status != -25206:  # kAXErrorActionUnsupported is the only safe fallback
            return Result(f"AX press uncertain ({status}), inspect before retrying", ok=False, uncertain=True)
    return Result("press failed (element has no press action); try `ax focus` + `ax key return`", ok=False)


def _set(a: Action, ctx: Context) -> Result:
    import ApplicationServices as AS

    if len(a.args) < 2:
        raise UsageError()
    el, key, app = _target(ctx, a.args[0], "set")
    text = a.argstr.split(None, 1)[1]
    if len(a.args) == 2:
        text = a.args[1]
    err = AS.AXUIElementSetAttributeValue(el, "AXValue", text)
    if err == -25204:
        return Result("AX set timed out, inspect before retrying", ok=False, uncertain=True)
    if err != 0:
        return Result(f"set failed (AX error {err}); try `ax focus {a.args[0]}` then `ax type`", ok=False)
    if _get(el, "AXValue") != text:
        return Result("set uncertain, inspect current value", ok=False, uncertain=True)
    return Result(f"set{_after(ctx, app, 0.15)}", verified=True)


def _q(s: str) -> str:
    import shlex

    return shlex.quote(s)


def _focus(a: Action, ctx: Context) -> Result:
    import ApplicationServices as AS

    if not a.args:
        raise UsageError()
    el, key, app = _target(ctx, a.args[0], "focus")
    AS.AXUIElementPerformAction(el, "AXRaise")
    AS.AXUIElementSetAttributeValue(el, "AXFocused", True)
    return Result("focused", replay=f"ax focus @{key}")


KEYCODES = {"return": 36, "enter": 76, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
            "esc": 53, "escape": 53, "left": 123, "right": 124, "down": 125, "up": 126,
            "fwddelete": 117, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
            **{f"f{i}": c for i, c in zip(range(1, 13), [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111])}}
MODS = {"cmd": "command down", "command": "command down", "shift": "shift down",
        "opt": "option down", "alt": "option down", "option": "option down",
        "ctrl": "control down", "control": "control down", "fn": "function down"}


def _osa(script: str) -> str:
    p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
    if p.returncode:
        raise RuntimeError(p.stderr.strip())
    return p.stdout.strip()


def keystroke_script(combo: str) -> str:
    *mods, key = combo.lower().split("+") if combo not in ("+",) else ("+",)
    if any(m not in MODS for m in mods) or (key not in KEYCODES and (len(key) != 1 or not key.isprintable())):
        raise UsageError("invalid key combination")
    key = key.replace(chr(92), chr(92) * 2).replace('"', chr(92) + '"')
    using = ", ".join(MODS[m] for m in mods)
    using = f" using {{{using}}}" if using else ""
    if key in KEYCODES:
        return f'tell application "System Events" to key code {KEYCODES[key]}{using}'
    return f'tell application "System Events" to keystroke "{key}"{using}'


def _input_target(ctx):
    app = _find_app(None)
    name = app.localizedName()
    ctx.app_guard(name)
    root = _app_el(app)
    win = _get(root, "AXFocusedWindow")
    field = _get(root, "AXFocusedUIElement")
    if win is None or field is None:
        raise UsageError("no identifiable focused window and control")
    return name, app.processIdentifier(), win, field, _get(win, "AXTitle"), _get(field, "AXRole")


def _review_input(ctx, a, commands, app=None):
    target = _input_target(ctx)
    if app and _find_app(app).processIdentifier() != target[1]:
        raise UsageError("target app is not frontmost")
    ctx.require_review(f"{target[0]} · {target[4]} · {target[5]}\n{a.raw}", "foreground")
    for command in commands:
        if ctx.cancelled() or _input_target(ctx) != target:
            raise UsageError("focused target changed")
        _osa(command)
    return target[0]


def _key(a: Action, ctx: Context) -> Result:
    if not a.args or len(a.args) > 2:
        raise UsageError()
    app = a.args[1] if len(a.args) > 1 else None
    commands = [keystroke_script(combo.strip()) for combo in a.args[0].split(",")]
    front = _review_input(ctx, a, commands, app)
    return Result(f"sent {a.args[0]}{_after(ctx, front)}")


def _type(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    text = a.argstr if len(a.args) > 1 else a.args[0]
    esc = text.replace("\\", "\\\\").replace('"', '\\"')
    _review_input(ctx, a, [f'tell application "System Events" to keystroke "{esc}"'])
    return Result(f"typed {len(text)} chars")


def _menu(a: Action, ctx: Context) -> Result:
    import ApplicationServices as AS

    if len(a.args) < 2:
        raise UsageError()
    app = _find_app(a.args[0])
    ctx.app_guard(app.localizedName())
    path = [p.strip() for p in a.args[1].split(">")]
    el = _get(_app_el(app), "AXMenuBar")
    for depth, title in enumerate(path):
        found = None
        for child in _get(el, "AXChildren") or []:
            ca = _attrs(child)
            if ca.get("AXRole") == "AXMenu":
                for item in ca.get("AXChildren") or []:
                    if _label(_attrs(item)).lower() == title.lower():
                        found = item
                        break
            elif _label(ca).lower() == title.lower():
                found = child
            if found is not None:
                break
        if found is None:
            return Result(f"menu item {title!r} not found", ok=False)
        el = found
    if AS.AXUIElementPerformAction(el, "AXPress") != 0:
        return Result("menu press failed", ok=False)
    return Result(f"chose {a.args[1]}{_after(ctx, app.localizedName(), 0.5)}")


def _apps_cmd(a: Action, ctx: Context) -> Result:
    rows = []
    for app in _apps():
        rows.append(("*" if app.isActive() else " ") + f"{app.localizedName()}  {app.bundleIdentifier() or ''}")
    return Result("\n".join(rows), observe=True, stale_key="ax:apps")


def _open(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    ctx.app_guard(a.argstr)
    subprocess.run(["open", "-a", a.argstr], check=True, capture_output=True, timeout=30)
    for _ in range(20):
        time.sleep(0.25)
        try:
            app = _find_app(a.argstr)
            if _get(_app_el(app), "AXFocusedWindow") is not None:
                break
        except UsageError:
            continue
    text, raw = _observe(ctx, a.argstr)
    return Result(text, raw_tokens=raw, stale_key=f"ax:{a.argstr}")


def toolset() -> Toolset:
    T = Tool
    return Toolset(
        name="ax",
        summary="macOS apps via accessibility tree (ids, diffs; no pixels)",
        check=_check,
        tools=[
            T("ax apps", "ax apps", "running apps (* = front)", _apps_cmd, observe=True),
            T("ax open", "ax open APP", "launch/activate, returns its tree", _open),
            T("ax tree", "ax tree [APP] [--all] [--from #ID] [--full]", "focused window outline; repeats return diffs", _tree, observe=True),
            T("ax find", "ax find TEXT [APP]", "matching elements only (cheapest lookup)", _find, observe=True),
            T("ax press", "ax press #ID", "press; returns diff of effect", _press),
            T("ax set", "ax set #ID TEXT", "set field value directly", _set),
            T("ax focus", "ax focus #ID", "focus/raise", _focus),
            T("ax type", "ax type TEXT", "keystrokes into focused element", _type),
            T("ax key", "ax key COMBO[,COMBO] [APP]", "e.g. cmd+s, return, cmd+shift+g", _key),
            T("ax menu", "ax menu APP 'File>Save As…'", "choose menu item without opening menus", _menu),
        ],
        doc="Outline: `#id role[!disabled][*focused] \"label\" =value`. Prefer `ax set` over typing, `ax menu` over clicking menus.",
    )
