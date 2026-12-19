"""Last-resort pixel path: OCR-as-text first, downscaled screenshots second, coordinate clicks."""
from __future__ import annotations

import base64
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

from .. import tokens
from ..dsl import Action
from . import Context, Image, Result, Tool, Toolset, UsageError


def _check() -> str | None:
    if sys.platform != "darwin":
        return "macOS only for now"
    return None


def display_points() -> tuple[float, float]:
    try:
        import Quartz

        b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
        return float(b.size.width), float(b.size.height)
    except Exception:
        return 1440.0, 900.0


@contextmanager
def capture(region):
    with tempfile.TemporaryDirectory(prefix="infinite-scr-") as root:
        yield _capture(region, root)


def _capture(region: str | None, root: str) -> str:
    path = os.path.join(root, "s.png")
    cmd = ["screencapture", "-x", "-t", "png"]
    if region:
        cmd += ["-R", region]
    cmd.append(path)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if p.returncode or not os.path.exists(path):
        raise RuntimeError(p.stderr.strip() or "screencapture failed (grant Screen Recording permission)")
    return path


def _dims(path: str) -> tuple[int, int]:
    out = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", path],
                         capture_output=True, text=True).stdout
    vals = [int(l.split()[-1]) for l in out.splitlines() if "pixel" in l]
    return vals[0], vals[1]


def _region_points(region: str | None) -> tuple[float, float, float, float]:
    if region:
        x, y, w, h = (float(v) for v in region.split(","))
        return x, y, w, h
    w, h = display_points()
    return 0.0, 0.0, w, h


def _opt(args: list[str], name: str, default=None):
    if name in args:
        i = args.index(name)
        return args[i + 1]
    return default


def _shot(a: Action, ctx: Context) -> Result:
    region = _opt(a.args, "--region")
    max_px = int(_opt(a.args, "--max", "1280"))
    with capture(region) as path:
        subprocess.run(["sips", "-Z", str(max_px), path], capture_output=True, check=True)
        w, h = _dims(path)
        with open(path, "rb") as f:
            data = base64.b64encode(f.read()).decode()
    _, _, pw, ph = _region_points(region)
    k = pw / w
    ctx.state["screen_scale"] = k
    tok = tokens.image_tokens(w, h)
    full_tok = tokens.image_tokens(int(pw * 2), int(ph * 2))
    return Result(
        f"screenshot {w}x{h}px (~{tok} tok). point = px×{k:.3f}" + (f" + region origin" if region else ""),
        images=[Image(data, "image/png", w, h)], observe=True, stale_key="screen", raw_tokens=full_tok,
    )


def ocr(path: str) -> list[tuple[float, float, float, float, str]]:
    """Vision text recognition -> [(cx, cy, w, h, text)] in normalized top-left coords."""
    import Vision
    from Foundation import NSURL

    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(path), None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(0)  # accurate
    req.setUsesLanguageCorrection_(True)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"OCR failed: {err}")
    out = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        bb = obs.boundingBox()
        x, y, w, h = bb.origin.x, bb.origin.y, bb.size.width, bb.size.height
        out.append((x + w / 2, 1 - (y + h / 2), w, h, str(cands[0].string())))
    return out


def _ocr(a: Action, ctx: Context) -> Result:
    try:
        import Vision  # noqa: F401
    except ImportError:
        return Result("OCR needs extras: uv pip install 'infinite[macos]'", ok=False)
    region = _opt(a.args, "--region")
    return ocr_region(ctx, region)


def _raw_rows(region):
    rx, ry, pw, ph = _region_points(region)
    with capture(region) as path:
        items = ocr(path)
        w, h = _dims(path)
    items.sort(key=lambda t: (round(t[1] * 60), t[0]))  # rows, then left-to-right
    rows = [f"{int(rx + cx * pw)},{int(ry + cy * ph)} {text}" for cx, cy, _, _, text in items]
    return rows, w, h


def ocr_region(ctx, region):
    rows, w, h = _raw_rows(region)
    text = "\n".join(rows) or "(no text)"
    raw = tokens.image_tokens(w, h)
    text, _ = ctx.fit(text, max(ctx.result_budget, 1800))
    return Result("x,y(points) text\n" + text, observe=True, stale_key="screen", raw_tokens=raw)


def click(x: float, y: float, button: str = "left", count: int = 1):
    import Quartz

    pt = Quartz.CGPointMake(x, y)
    btn = {"left": Quartz.kCGMouseButtonLeft, "right": Quartz.kCGMouseButtonRight}[button]
    down_t = Quartz.kCGEventLeftMouseDown if button == "left" else Quartz.kCGEventRightMouseDown
    up_t = Quartz.kCGEventLeftMouseUp if button == "left" else Quartz.kCGEventRightMouseUp
    move = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, pt, btn)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, move)
    for n in range(1, count + 1):
        for t in (down_t, up_t):
            ev = Quartz.CGEventCreateMouseEvent(None, t, pt, btn)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, n)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def front_window():
    import Quartz as Q
    from AppKit import NSWorkspace

    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    pid = app.processIdentifier()
    windows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID)
    for window in windows:
        if window["kCGWindowOwnerPID"] == pid and window["kCGWindowLayer"] == 0:
            b = window["kCGWindowBounds"]
            return app.localizedName(), pid, window["kCGWindowNumber"], tuple(
                int(b[k]) for k in ("X", "Y", "Width", "Height"))
    raise UsageError("no identifiable foreground window")


def inspect_target(ctx, name, label):
    from . import ax_macos, script

    if ax_macos._check():
        raise UsageError("need Accessibility to rule out a structured target")
    from .objects import APPS
    app = ax_macos._find_app(name)
    bundle = (app.bundleIdentifier() or "").lower()
    if not app.isActive() or app.processIdentifier() != front_window()[1]:
        raise UsageError("foreground changed")
    if (not bundle or name in APPS.values() or ctx.state.get("web") is not None
            or bundle.startswith(ax_macos.CHROMIUM + ("com.apple.safari", "org.mozilla.firefox", "com.apple.finder"))):
        raise UsageError("use the app, file or web interface")
    text, _ = ax_macos.snapshot(ctx, name, match=label.lower(), max_nodes=300, all_windows=True)
    if len(text.splitlines()) > 1:
        return text
    menu = ax_macos._get(ax_macos._app_el(app), "AXMenuBar")
    if menu is not None:
        pending = [menu]
        for _ in range(1000):
            if not pending:
                break
            attrs = ax_macos._attrs(pending.pop())
            if not attrs.get("AXRole") or label.casefold() in ax_macos._label(attrs).casefold():
                return "inspect the application menu"
            pending.extend(attrs.get("AXChildren") or [])
        if pending:
            raise UsageError("incomplete menu inspection")
    path = app.bundleURL().path()
    dictionary = script.sdef_path(path)
    if dictionary and label.casefold() in script.outline(dictionary).casefold():
        return f"inspect sdef for {name}"
    return None


def unobstructed(window, x, y):
    import Quartz as Q
    windows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID)
    for item in windows:
        b = item["kCGWindowBounds"]
        if (b["X"] <= x < b["X"] + b["Width"] and b["Y"] <= y < b["Y"] + b["Height"]
                and item.get("kCGWindowAlpha", 1) > 0):
            return item["kCGWindowNumber"] == window[2]
    return False


def _inaccessible(window, x, y):
    """Reject even unlabeled controls that expose an AX action at the observed point."""
    import ApplicationServices as AS
    from . import ax_macos

    err, el = AS.AXUIElementCopyElementAtPosition(AS.AXUIElementCreateSystemWide(), x, y, None)
    if err or el is None:
        return False
    err, pid = AS.AXUIElementGetPid(el, None)
    if err or pid != window[1]:
        return False
    for _ in range(24):
        role = ax_macos._get(el, "AXRole")
        if role == "AXWindow":
            return True
        if not role or role == "AXWebArea":
            return False
        err, actions = AS.AXUIElementCopyActionNames(el, None)
        if err or actions:
            return False
        el = ax_macos._get(el, "AXParent")
        if el is None:
            return False
    return False


def _observed_point(ctx, window, label):
    region = ",".join(map(str, window[3]))
    rows, _, _ = _raw_rows(region)
    matches = []
    for line in rows:
        coords, _, text = line.partition(" ")
        if text.strip().casefold() == label.casefold():
            matches.append(tuple(map(int, coords.split(","))))
    if len(matches) != 1 or len(matches[0]) != 2:
        raise UsageError("need one unique visible text match, use structured tools or ask the user")
    return matches[0]


def _fallback(a: Action, ctx: Context) -> Result:
    miss = ctx.state.pop("ax_miss", None)
    if not ctx.allow_pointer or not miss:
        raise UsageError("requires an immediately preceding ax find TARGET miss in the foreground app")
    if len(a.args) != 1 or not a.args[0].strip() or not ctx.review:
        raise UsageError("requires one target description and an interactive reviewer")
    label = a.args[0].strip()
    window, searched, expiry = miss
    if label != searched or time.monotonic() > expiry or window != front_window():
        raise UsageError("stale or mismatched search")
    ctx.app_guard(window[0])
    found = inspect_target(ctx, window[0], label)
    if found:
        return Result("Use structured target instead: " + found, ok=False)
    ctx.require_review(f"{window[0]} · {label}\nRead this window locally with OCR now and again before clicking?", "capture")
    if front_window() != window or time.monotonic() > expiry or inspect_target(ctx, window[0], label):
        raise UsageError("structured search expired or invalid")
    point = _observed_point(ctx, window, label)
    if (front_window() != window or not unobstructed(window, *point) or not _inaccessible(window, *point)
            or ctx.cancelled()):
        return Result("window changed", ok=False)
    ctx.state["pointer"] = (window, label, time.monotonic() + 20, point)
    return Result(f"{window[0]} · no exposed match for {label}. Review required for one click.\n"
                  + f"screen click {point[0]} {point[1]}", observe=True, replay="")


def _click(a: Action, ctx: Context) -> Result:
    permit = ctx.state.pop("pointer", None)
    if not ctx.allow_pointer or not permit:
        return Result("No pointer access. Use objects, scripting, web or AX first. "
                      "Only for inaccessible controls: screen fallback TARGET", ok=False)
    window, label, expiry, point = permit
    if len(a.args) != 2:
        raise UsageError("single left click in global points only")
    x, y = map(float, a.args)
    if (x, y) != point:
        raise UsageError("coordinates differ from observed target")
    left, top, w, h = window[3]
    if not (left <= x < left + w and top <= y < top + h):
        raise UsageError("outside inspected window")
    ctx.app_guard(window[0])
    if time.monotonic() > expiry or front_window() != window:
        raise UsageError("stale target")
    ctx.require_review(f"{window[0]} · {label}\nNo matching AX or scripting target. "
                       f"Move pointer and click once at {x:g}, {y:g}?", "pointer")
    if time.monotonic() > expiry or front_window() != window or inspect_target(ctx, window[0], label):
        raise UsageError("target changed or structured action available")
    if (_observed_point(ctx, window, label) != point or time.monotonic() > expiry or ctx.cancelled()
            or not _inaccessible(window, x, y) or front_window() != window or not unobstructed(window, x, y)):
        raise UsageError("target moved, obscured or expired")
    if time.monotonic() > expiry or ctx.cancelled():
        raise UsageError("expired or cancelled")
    click(x, y, "left", 1)
    ctx.signal("target", kind="point", verb="click", x=x, y=y, w=0.0, h=0.0, label=label)
    return Result(f"clicked {x:g},{y:g} · verify effect", replay="")


def toolset() -> Toolset:
    return Toolset(
        name="screen",
        summary="pixels: OCR text, downscaled screenshots, coordinate clicks (last resort)",
        check=_check,
        tools=[
            Tool("screen ocr", "screen ocr [--region x,y,w,h]", "on-screen text with point coords (~10x cheaper than an image)", _ocr, observe=True),
            Tool("screen shot", "screen shot [--max PX] [--region x,y,w,h]", "screenshot image (only old one is dropped)", _shot, observe=True),
            Tool("screen fallback", "screen fallback TARGET", "only immediately after ax find TARGET returns no match", _fallback, observe=True),
            Tool("screen click", "screen click X Y", "one reviewed fallback in global points", _click),
        ],
        doc="Use only when ax/web cannot see the target (canvas, games, remote desktops). Prefer ocr over shot; crop with --region.",
    )
