"""Last-resort pixel path: OCR-as-text first, downscaled screenshots second, coordinate clicks."""
from __future__ import annotations

import base64
import os
import subprocess
import sys
import tempfile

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


def _capture(region: str | None) -> str:
    path = os.path.join(tempfile.mkdtemp(prefix="infinite-scr-"), "s.png")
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
    path = _capture(region)
    subprocess.run(["sips", "-Z", str(max_px), path], capture_output=True)
    w, h = _dims(path)
    _, _, pw, ph = _region_points(region)
    with open(path, "rb") as f:
        data = base64.b64encode(f.read()).decode()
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
    path = _capture(region)
    rx, ry, pw, ph = _region_points(region)
    items = ocr(path)
    items.sort(key=lambda t: (round(t[1] * 60), t[0]))  # rows, then left-to-right
    rows = [f"{int(rx + cx * pw)},{int(ry + cy * ph)} {text}" for cx, cy, _, _, text in items]
    text = "\n".join(rows) or "(no text)"
    w, h = _dims(path)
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


def _click(a: Action, ctx: Context) -> Result:
    if len(a.args) < 2:
        raise UsageError()
    x, y = float(a.args[0]), float(a.args[1])
    if "--px" in a.args:
        k = ctx.state.get("screen_scale", 1.0)
        x, y = x * k, y * k
    button = "right" if "--right" in a.args else "left"
    count = 2 if "--double" in a.args else 1
    ctx.signal("target", kind="point", verb="click", x=x, y=y, w=0.0, h=0.0, label=f"{int(x)},{int(y)}")
    click(x, y, button, count)
    return Result(f"clicked {int(x)},{int(y)}")


def toolset() -> Toolset:
    return Toolset(
        name="screen",
        summary="pixels: OCR text, downscaled screenshots, coordinate clicks (last resort)",
        check=_check,
        tools=[
            Tool("screen ocr", "screen ocr [--region x,y,w,h]", "on-screen text with point coords (~10x cheaper than an image)", _ocr, observe=True),
            Tool("screen shot", "screen shot [--max PX] [--region x,y,w,h]", "screenshot image (only old one is dropped)", _shot, observe=True),
            Tool("screen click", "screen click X Y [--px] [--double] [--right]", "click in points (--px: last screenshot pixels)", _click),
        ],
        doc="Use only when ax/web cannot see the target (canvas, games, remote desktops). Prefer ocr over shot; crop with --region.",
    )
