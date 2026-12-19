"""Browser via Playwright: aria snapshots (text) instead of screenshots; role+name locators."""
from __future__ import annotations

import json
import os
import re
import time

from .. import compress, diff, tokens
from ..dsl import Action
from . import Context, Result, Tool, Toolset, UsageError

NOISE = re.compile(r"^\s*- (listitem|list|generic|group|paragraph|none|presentation|rowgroup|LayoutTable\w*)\s*:?\s*$")
URL_LINE = re.compile(r"^(\s*)- /url: (.*)$")
DASH = re.compile(r"^(\s*)- ")


# A password input and a plain text field can have identical accessible
# roles, even explicit custom roles. Keep accessible names on password
# pages, but strip inline values before diffing or caching the observation.
ARIA_KEY = re.compile(r"""^(\s*- (?:'(?:[^']|'')*'|[\w/-]+(?: "(?:[^"\\]|\\.)*")?(?: \[[^\]]*\])*)): .*$""")
PRIMARY = "main:visible, [role=main]:visible"
READABLE = (f"{PRIMARY}, body:not(:has({PRIMARY})) article:visible, "
            f"body:not(:has({PRIMARY}, article:visible))")
MAX_BASELINE = 256 * 1024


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
        self.browser = None
        self.attached = bool(os.environ.get("INFINITE_CDP"))
        self.last: tuple[str, str, str] | None = None
        try:
            if self.attached:
                self.browser = self.pw.chromium.connect_over_cdp(os.environ["INFINITE_CDP"])
                ctx = self.browser.contexts[0] if self.browser.contexts else self.browser.new_context()
            else:
                self.browser = self.pw.chromium.launch(headless=os.environ.get("INFINITE_HEADLESS") != "0")
                ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
            self.page = ctx.pages[0] if ctx.pages else ctx.new_page()
        except BaseException:
            self.close()
            raise

    def close(self):
        pw, self.pw = self.pw, None
        self.last = None
        if pw is None:
            return
        try:
            if self.browser is not None and not self.attached:
                self.browser.close()
        finally:
            # Dropping the CDP connection must leave a user-owned browser open.
            pw.stop()


def _b(ctx: Context) -> Browser:
    b = ctx.state.get("web")
    if b is None:
        b = ctx.state["web"] = Browser()
    return b


def clean_aria(yaml: str, hide_values: bool = False) -> str:
    out = []
    for line in yaml.splitlines():
        if hide_values:
            key = ARIA_KEY.match(line)
            line = key[1] if key else line.partition(": ")[0]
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


def _delta(previous: str, current: str) -> str | None:
    if previous == current:
        return "(no change)"
    if max(previous.count("\n"), current.count("\n")) < 500:
        return diff.outline_diff(previous, current)
    # SequenceMatcher can be quadratic on lists of repeated controls. A
    # single changed region is enough on a large page, otherwise send a
    # bounded full snapshot. Keep removals as well as insertions.
    a, b = previous.splitlines(), current.splitlines()
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    i, j = len(a), len(b)
    while min(i, j) > start and a[i - 1] == b[j - 1]:
        i -= 1
        j -= 1
    if max(i, j) - start > len(b) // 2:
        return None
    return "\n".join(["- " + line.strip() for line in a[start:i]] +
                     ["+ " + line.strip() for line in b[start:j]])


def _snap(ctx: Context, selector: str = "body", force_full: bool = False) -> Result:
    browser = _b(ctx)
    page = browser.page
    url = page.url
    yaml = page.locator(selector).first.aria_snapshot(timeout=10_000)
    hide_values = page.locator('input[type="password" i]').count() > 0
    text = clean_aria(yaml, hide_values)
    full = f"{page.title()[:80]} — {url[:120]}\n{text}"
    if hide_values:
        full += "\n[inline values hidden on password page]"
    if url != page.url:
        # Never label the old tree with the destination's URL.
        browser.last = None
        raise RuntimeError("page changed during observation, inspect again")
    raw = tokens.count(full)
    previous = browser.last
    # Only an immediately preceding observation of this exact route and
    # selector is a valid baseline, including hash-routed applications.
    size = len(url) + len(selector) + len(full)
    browser.last = (url, selector, full) if size <= MAX_BASELINE else None
    if not force_full and previous and browser.last and previous[:2] == (url, selector):
        change = _delta(previous[2], full)
        if change is not None:
            delta = "[diff vs last snapshot]\n" + change
            if tokens.count(delta) <= min(ctx.result_budget, raw):
                # A delta depends on its baseline. Don't supersede it during
                # history compaction as a fresh full snapshot would.
                return Result(delta, raw_tokens=raw)
    out = compress.compress(full, ctx.result_budget)
    return Result(out, raw_tokens=raw, stale_key="web:snap" if selector == "body" else None)


def _ready(ctx: Context):
    page = _b(ctx).page
    # Browser startup can outlive a Stop request. Never dispatch a late
    # mutation. Post-dispatch observation failures still propagate as uncertain.
    if ctx.cancelled():
        raise UsageError("cancelled")
    return page


def locate(ctx: Context, args: list[str]):
    if not 1 <= len(args) <= 2 or not all(args):
        raise UsageError()
    if args[0] in ("text", "css", "label") and len(args) != 2:
        raise UsageError()
    page = _ready(ctx)
    kind = args[0]
    if kind == "text":
        return page.get_by_text(args[1], exact=True)
    if kind == "css":
        return page.locator(args[1])
    if kind == "label":
        return page.get_by_label(args[1], exact=True)
    return page.get_by_role(kind, name=args[1], exact=True) if len(args) > 1 else page.get_by_role(kind)


def _wait(a: Action, ctx: Context) -> Result:
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    target = locate(ctx, a.args)
    end = time.monotonic() + 5
    while not ctx.cancelled():
        remaining = end - time.monotonic()
        if remaining <= 0:
            return Result("target not visible after 5s", ok=False, observe=True)
        try:
            target.wait_for(state="visible", timeout=min(250, remaining * 1000))
        except PlaywrightTimeout:
            continue
        if ctx.cancelled():
            break
        return _snap(ctx)
    return Result("cancelled", ok=False, observe=True)


def initial_open(task: str) -> Action | None:
    """Only an explicit navigation. Never follow links inferred from page text."""
    match = re.fullmatch(r'(?:use web to )?open (https?://[a-z0-9.:-]+(?:/[\w./%-]*)?) and .+', task, re.I)
    if not match:
        return None
    url = match[1]
    return Action("web", ["open", url], "open " + url, raw="web open " + url)


def _open(a: Action, ctx: Context) -> Result:
    if len(a.args) != 1 or not a.args[0]:
        raise UsageError()
    url = a.args[0] if "://" in a.args[0] else "https://" + a.args[0]
    page = _ready(ctx)
    page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    return _snap(ctx, force_full=True)


def _snapcmd(a: Action, ctx: Context) -> Result:
    selectors = [arg for arg in a.args if arg != "--full"]
    if len(selectors) > 1 or a.args.count("--full") > 1:
        raise UsageError()
    return _snap(ctx, selectors[0] if selectors else "body", "--full" in a.args)


def _click(a: Action, ctx: Context) -> Result:
    locate(ctx, a.args).click(timeout=10_000)
    result = _snap(ctx)
    result.text = "clicked\n" + result.text
    return result


def _fill(a: Action, ctx: Context) -> Result:
    if len(a.args) != 3:
        raise UsageError()
    field = locate(ctx, a.args[:-1])
    value = a.args[-1]
    field.fill(value, timeout=10_000)
    # Read the same uniquely resolved locator, including contenteditable
    # editors, which support fill() but don't implement input_value().
    actual = field.evaluate("el => el.isContentEditable ? el.innerText : el.value", timeout=2000)
    if actual != value:
        return Result("fill uncertain, inspect current field", ok=False, uncertain=True)
    return Result("filled", verified=True)


def _press(a: Action, ctx: Context) -> Result:
    if len(a.args) != 1 or not a.args[0]:
        raise UsageError()
    page = _ready(ctx)
    page.keyboard.press(a.args[0])
    return _snap(ctx)


def _text(a: Action, ctx: Context) -> Result:
    if len(a.args) > 1:
        raise UsageError()
    page = _ready(ctx)
    # One selector and one browser round-trip. A hidden placeholder main
    # must not win over the visible article or body.
    sel = a.args[0] if a.args else READABLE
    text, raw = ctx.fit(page.locator(sel).first.inner_text(timeout=10_000))
    return Result(text, raw_tokens=raw, observe=True)


def _eval(a: Action, ctx: Context) -> Result:
    js = a.body or a.argstr
    val = _ready(ctx).evaluate(js)
    text, raw = ctx.fit(json.dumps(val, ensure_ascii=False, default=str))
    return Result(text, raw_tokens=raw)


def _back(a: Action, ctx: Context) -> Result:
    if a.args:
        raise UsageError()
    page = _ready(ctx)
    page.go_back(wait_until="domcontentloaded", timeout=30_000)
    return _snap(ctx, force_full=True)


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
