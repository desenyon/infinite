"""Browser via Playwright: aria snapshots (text) instead of screenshots; role+name locators."""
from __future__ import annotations

import json
import os
import re

from .. import diff, tokens
from ..dsl import Action
from . import Context, Result, Tool, Toolset, UsageError

NOISE = re.compile(r"^\s*- (listitem|list|generic|group|paragraph|none|presentation|rowgroup|LayoutTable\w*)\s*:?\s*$")
URL_LINE = re.compile(r"^(\s*)- /url: (.*)$")
DASH = re.compile(r"^(\s*)- ")


def _check() -> str | None:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return "install extras: uv pip install 'infinite[web]' && playwright install chromium"
    return None


class Browser:
    def __init__(self):
        from playwright.sync_api import sync_playwright

        self.pw = sync_playwright().start()
        cdp = os.environ.get("INFINITE_CDP")
        if cdp:  # attach to the user's running Chrome (--remote-debugging-port)
            self.browser = self.pw.chromium.connect_over_cdp(cdp)
            ctx = self.browser.contexts[0] if self.browser.contexts else self.browser.new_context()
        else:
            headless = os.environ.get("INFINITE_HEADLESS", "1") != "0"
            self.browser = self.pw.chromium.launch(headless=headless)
            ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
        self.page = ctx.pages[0] if ctx.pages else ctx.new_page()
        self.last: dict[str, str] = {}

    def close(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()


def _b(ctx: Context) -> Browser:
    b = ctx.state.get("web")
    if b is None:
        b = ctx.state["web"] = Browser()
    return b


def clean_aria(yaml: str) -> str:
    out = []
    for line in yaml.splitlines():
        if NOISE.match(line):
            continue
        m = URL_LINE.match(line)
        if m:
            url = m.group(2).strip().strip('"')
            if len(url) > 70 or url.startswith(("javascript:", "#")):
                continue
            out.append(f"{m.group(1)}→ {url}")
            continue
        out.append(DASH.sub(r"\1", line))  # YAML list dashes carry no information
    return "\n".join(out)


def _snap(ctx: Context, selector: str = "body", force_full: bool = False) -> tuple[str, int]:
    b = _b(ctx)
    page = b.page
    text = clean_aria(page.locator(selector).first.aria_snapshot(timeout=10_000))
    head = f"{page.title()[:80]} — {page.url[:120]}"
    full = head + "\n" + text
    raw = tokens.count(full)
    key = f"{page.url.split('#')[0]}|{selector}"
    prev = b.last.get(key)
    b.last[key] = full
    if prev is not None and not force_full:
        d = diff.outline_diff(prev, full)
        if d is not None:
            return f"[diff vs last snapshot]\n{d}", raw
    out, _ = ctx.fit(full, max(ctx.result_budget, 2000))
    return out, raw


def locate(page, args: list[str]):
    if not args:
        raise UsageError()
    kind = args[0]
    if kind == "text":
        return page.get_by_text(args[1], exact=True)
    if kind == "css":
        return page.locator(args[1])
    if kind == "label":
        return page.get_by_label(args[1], exact=True)
    return page.get_by_role(kind, name=args[1], exact=True) if len(args) > 1 else page.get_by_role(kind)


def _wait(a: Action, ctx: Context) -> Result:
    locate(_b(ctx).page, a.args).wait_for(state="visible", timeout=5000)
    text, raw = _snap(ctx)
    return Result(text, raw_tokens=raw, observe=True, stale_key="web:snap")


def initial_open(task: str) -> Action | None:
    """Only an explicit navigation. Never follow links inferred from page text."""
    match = re.fullmatch(r'(?:use web to )?open (https?://[a-z0-9.:-]+(?:/[\w./%-]*)?) and .+', task, re.I)
    if not match:
        return None
    url = match[1]
    return Action("web", ["open", url], "open " + url, raw="web open " + url)


def _open(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    url = a.args[0] if "://" in a.args[0] else "https://" + a.args[0]
    page = _b(ctx).page
    page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    text, raw = _snap(ctx)
    return Result(text, raw_tokens=raw, stale_key="web:snap")


def _snapcmd(a: Action, ctx: Context) -> Result:
    sel = a.args[0] if a.args and a.args[0] != "--full" else "body"
    text, raw = _snap(ctx, sel, "--full" in a.args)
    return Result(text, raw_tokens=raw, observe=True, stale_key="web:snap")


def _click(a: Action, ctx: Context) -> Result:
    page = _b(ctx).page
    locate(page, a.args).click(timeout=10_000)
    text, raw = _snap(ctx)
    return Result("clicked\n" + text, raw_tokens=raw, stale_key="web:snap")


def _fill(a: Action, ctx: Context) -> Result:
    if len(a.args) < 3 and not (len(a.args) == 2 and a.args[0] in ("css", "label", "text")):
        raise UsageError()
    page = _b(ctx).page
    field = locate(page, a.args[:-1])
    field.fill(a.args[-1], timeout=10_000)
    if field.input_value(timeout=2000) != a.args[-1]:
        return Result("fill uncertain, inspect current field", ok=False, uncertain=True)
    return Result("filled", verified=True)


def _press(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    page = _b(ctx).page
    page.keyboard.press(a.args[0])
    text, raw = _snap(ctx)
    return Result(text, raw_tokens=raw, stale_key="web:snap")


def _text(a: Action, ctx: Context) -> Result:
    page = _b(ctx).page
    sel = a.args[0] if a.args else None
    if not sel:
        for cand in ("main", "article", "[role=main]", "body"):
            if page.locator(cand).count():
                sel = cand
                break
    text, raw = ctx.fit(page.locator(sel).first.inner_text(timeout=10_000))
    return Result(text, raw_tokens=raw, observe=True)


def _eval(a: Action, ctx: Context) -> Result:
    js = a.body or a.argstr
    val = _b(ctx).page.evaluate(js)
    text, raw = ctx.fit(json.dumps(val, ensure_ascii=False, default=str))
    return Result(text, raw_tokens=raw)


def _back(a: Action, ctx: Context) -> Result:
    page = _b(ctx).page
    page.go_back()
    text, raw = _snap(ctx)
    return Result(text, raw_tokens=raw, stale_key="web:snap")


def toolset() -> Toolset:
    T = Tool
    return Toolset(
        name="web",
        summary="browser via aria snapshots (text, diffed) + role/name locators",
        check=_check,
        tools=[
            T("web wait", "web wait ROLE NAME", "wait for visible target, return diff", _wait, observe=True),
            T("web open", "web open URL", "navigate; returns snapshot", _open),
            T("web snap", "web snap [CSS] [--full]", "aria outline; repeats return diffs", _snapcmd, observe=True),
            T("web click", "web click ROLE \"NAME\" | text|css|label X", "click; returns diff", _click),
            T("web fill", "web fill ROLE \"NAME\" VALUE", "fill input", _fill),
            T("web press", "web press KEY", "e.g. Enter, Control+A", _press),
            T("web text", "web text [CSS]", "readable text of main content", _text, observe=True),
            T("web eval", "web eval JS", "evaluate JS, JSON result", _eval),
            T("web back", "web back", "history back", _back),
        ],
        doc="For reading/fetching use `$ curl -s URL | ...` or `web text`; use the browser only to interact.",
        close=lambda ctx: ctx.state.get("web") and ctx.state["web"].close(),
    )
