"""App scripting: drive Mac apps through their scripting dictionaries instead of their GUI.

A scriptable app is an API. `sdef Notes` prints its dictionary as a compact outline (a few hundred
tokens), then a single `osa <<E` call does what would take a dozen GUI steps: no observation,
no element ids, no focus changes, and nothing moves on screen. Shortcuts and the clipboard ride along.
"""
from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache

from ..dsl import Action
from . import child_env, Context, Result, Tool, Toolset, UsageError

APP_DIRS = ("/Applications", "/System/Applications", "/System/Applications/Utilities",
            "/System/Library/CoreServices", os.path.expanduser("~/Applications"), "/Applications/Utilities")
STANDARD_SUITES = {"Standard Suite", "Text Suite", "Type Definitions"}


def _check() -> str | None:
    return None if sys.platform == "darwin" else "macOS only"


def app_path(name: str) -> str | None:
    if name.endswith(".app") and os.path.isdir(name):
        return name
    for d in APP_DIRS:
        p = os.path.join(d, name if name.endswith(".app") else name + ".app")
        if os.path.isdir(p):
            return p
    try:
        from AppKit import NSWorkspace

        ws = NSWorkspace.sharedWorkspace()
        url = ws.URLForApplicationWithBundleIdentifier_(name)
        if url is not None:
            return url.path()
        p = ws.fullPathForApplication_(name)
        if p:
            return str(p)
    except Exception:
        pass
    return None


def sdef_path(app: str) -> str | None:
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except Exception:
        return None
    name = info.get("OSAScriptingDefinition")
    if not name:
        return None
    p = os.path.join(app, "Contents", "Resources", name)
    return p if os.path.exists(p) else None


def _load(path: str, depth: int = 0) -> list[ET.Element]:
    """Suites of an sdef file, with xi:include resolved (Finder, Notes… include CocoaStandard)."""
    root = ET.parse(path).getroot()
    suites: list[ET.Element] = []
    for el in root:
        tag = el.tag.split("}")[-1]
        if tag == "suite":
            suites.append(el)
        elif tag == "include" and depth < 3:
            href = el.get("href", "")
            inc = re.sub(r"^file://(localhost)?", "", href)
            if os.path.exists(inc):
                suites.extend(_load(inc, depth + 1))
    return suites


def _params(cmd: ET.Element) -> str:
    out = []
    d = cmd.find("direct-parameter")
    if d is not None:
        out.append(_type(d) + ("?" if d.get("optional") == "yes" else ""))
    for p in cmd.findall("parameter"):
        out.append(f"{p.get('name')}:{_type(p)}" + ("?" if p.get("optional") == "yes" else ""))
    r = cmd.find("result")
    tail = f" → {_type(r)}" if r is not None else ""
    return " ".join(out) + tail


def _type(el: ET.Element) -> str:
    t = el.get("type")
    if t:
        return t.replace(" ", "_")
    sub = [x.get("type", "?") for x in el.findall("type")]
    return "|".join(s.replace(" ", "_") for s in sub) or "any"


@lru_cache(maxsize=32)
def outline(path: str, full: bool = False) -> str:
    """Compact dictionary: commands with params, classes with elements and properties.

    Standard suites (open/close/count/delete/make…, text) are summarized in one line unless `full`:
    every model already knows them, and they are a third of most dictionaries."""
    lines: list[str] = []
    for s in _load(path):
        sname = s.get("name", "")
        if sname in STANDARD_SUITES and not full:
            cmds = [c.get("name") for c in s.findall("command")]
            if cmds:
                lines.append(f"[{sname}] {', '.join(cmds)}")
            continue
        body = []
        for c in s.findall("command"):
            if c.get("hidden") == "yes":
                continue
            body.append(f"  cmd {c.get('name')} {_params(c)}".rstrip())
        for c in s.findall("class") + s.findall("class-extension"):
            if c.get("hidden") == "yes":
                continue
            name = c.get("name") or "+" + (c.get("extends") or "?")
            inh = f" <{c.get('inherits')}>" if c.get("inherits") else ""
            els = [e.get("type", "?") for e in c.findall("element")]
            props = []
            for p in c.findall("property"):
                if p.get("hidden") == "yes":
                    continue
                ro = "" if p.get("access") in (None, "rw") else "°"
                props.append(f"{p.get('name')}{ro}:{_type(p)}")
            parts = [f"  class {name}{inh}"]
            if els:
                parts.append(" has " + ", ".join(els))
            if props:
                parts.append(" | " + ", ".join(props))
            body.append("".join(parts))
        for e in s.findall("enumeration"):
            vals = [x.get("name") for x in e.findall("enumerator")]
            body.append(f"  enum {e.get('name')}: {' / '.join(v for v in vals if v)}")
        if body:
            lines.append(f"[{sname}]")
            lines.extend(body)
    return "\n".join(lines)


def _sdef(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    name = a.args[0]
    rest = [x for x in a.args[1:] if x != "--full"]
    ctx.app_guard(name)
    app = app_path(name)
    if not app:
        return Result(f"no app named {name!r}", ok=False)
    sp = sdef_path(app)
    if not sp:
        return Result(f"{os.path.basename(app)} has no scripting dictionary; use `ax` (UI as text) instead", ok=False)
    text = outline(sp, "--full" in a.args)
    if rest:
        pat = " ".join(rest).lower()
        keep, suite = [], ""
        for line in text.splitlines():
            if line.startswith("["):
                suite = line
            elif pat in line.lower():
                if suite:
                    keep.append(suite)
                    suite = ""
                keep.append(line)
        text = "\n".join(keep) or f"(nothing matching {pat!r})"
    text, raw = ctx.fit(f"{os.path.basename(app)[:-4]} dictionary (° read-only):\n{text}", max(ctx.result_budget, 1500))
    return Result(text, raw_tokens=raw, observe=True)


def run_osa(script: str, lang: str = "AppleScript", timeout: float = 30) -> tuple[bool, str]:
    try:
        p = subprocess.run(env=child_env(), args=["osascript", "-l", lang, "-"], input=script, capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout:.0f}s (the app may be waiting on a dialog)"
    out = (p.stdout or "").rstrip("\n")
    if p.returncode != 0:
        err = (p.stderr or "").strip()
        # "execution error: Notes got an error: Can’t get note \"x\". (-1728)" → keep the useful part
        err = re.sub(r"^\d+:\d+: (execution error: )?", "", err)
        return False, err or f"osascript exited {p.returncode}"
    return True, out


def _osa_cmd(lang: str):
    def fn(a: Action, ctx: Context) -> Result:
        script = a.body if a.body is not None else a.argstr
        if not script.strip():
            raise UsageError()
        if ctx.policy:
            blocked = ctx.policy.apps_in_script(script)
            if blocked:
                return Result(f"{', '.join(blocked)} is off-limits by policy", ok=False)
        # `do shell script` reaches the shell: hold it to the same risky-command policy.
        for sh in re.findall(r'do shell script\s+"((?:[^"\\]|\\.)*)"', script) + re.findall(r"doShellScript\((['\"])(.*?)\1", script):
            cmd = sh if isinstance(sh, str) else sh[1]
            denied = ctx.guard(cmd)
            if denied:
                return Result(denied, ok=False, denied=True)
        ok, out = run_osa(script, lang)
        text, raw = ctx.fit(out or "(ok)")
        return Result(text, ok=ok, raw_tokens=raw)
    return fn


def _shortcuts_list(a: Action, ctx: Context) -> Result:
    p = subprocess.run(env=child_env(), args=["shortcuts", "list"], capture_output=True, text=True, timeout=20)
    names = [n for n in p.stdout.splitlines() if n.strip()]
    if a.args:
        pat = " ".join(a.args).lower()
        names = [n for n in names if pat in n.lower()]
    text, raw = ctx.fit("\n".join(names) or "(no shortcuts)")
    return Result(text, raw_tokens=raw, observe=True)


def _shortcuts_run(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    name = a.argstr.strip().strip("'\"") if a.body is None else a.argstr.split("<<")[0].strip().strip("'\"")
    cmd = ["shortcuts", "run", name, "--output-path", "-"]
    try:
        p = subprocess.run(env=child_env(), args=cmd, input=a.body or "", capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return Result("shortcut timed out after 120s", ok=False)
    out = (p.stdout or "").strip() or (p.stderr or "").strip() or "(ok)"
    text, raw = ctx.fit(out)
    return Result(text, ok=p.returncode == 0, raw_tokens=raw)


def _clip(a: Action, ctx: Context) -> Result:
    p = subprocess.run(env=child_env(), args=["pbpaste"], capture_output=True, text=True, timeout=5)
    text, raw = ctx.fit(p.stdout or "(clipboard is empty or not text)")
    return Result(text, raw_tokens=raw, observe=True)


def _clip_set(a: Action, ctx: Context) -> Result:
    data = a.body if a.body is not None else a.argstr
    subprocess.run(env=child_env(), args=["pbcopy"], input=data, text=True, timeout=5, check=True)
    return Result(f"copied {len(data)} chars")


def toolset() -> Toolset:
    from .chrome import open_profile, PROFILE
    from .launch import open_app
    from .navigation import browse

    return Toolset(
        name="app",
        summary="scriptable apps as APIs: dictionaries, AppleScript/JXA, Shortcuts, clipboard",
        check=_check,
        tools=[
            Tool("launch", "launch BUNDLE_ID", "open one supported Mac app", open_app),
            Tool("browse", "browse news|web 'QUERY'", "review a search in the default browser", browse),
            Tool("chrome open", "chrome open " + PROFILE, "open your LinkedIn profile in Chrome", open_profile),
            Tool("sdef", "sdef APP [FILTER] [--full]", "an app's scripting dictionary, compact", _sdef, observe=True),
            Tool("osa", "osa <<E … E", "run AppleScript, returns the result", _osa_cmd("AppleScript")),
            Tool("jxa", "jxa <<E … E", "run JavaScript for Automation", _osa_cmd("JavaScript")),
            Tool("shortcuts list", "shortcuts list [FILTER]", "the user's Shortcuts", _shortcuts_list, observe=True),
            Tool("shortcuts run", "shortcuts run NAME [<<E input E]", "run a Shortcut", _shortcuts_run),
            Tool("clip", "clip", "read the clipboard", _clip, observe=True),
            Tool("clip set", "clip set <<E … E", "write the clipboard", _clip_set),
        ],
        doc="Prefer this over `ax` for any app with a dictionary (Notes, Mail, Calendar, Reminders, Finder, "
            "Safari, Music, Messages…): `sdef App FILTER` once, then one `osa` script does the whole job off-screen.",
    )
