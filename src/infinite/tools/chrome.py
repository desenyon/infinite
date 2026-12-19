"""One reviewed Chrome navigation, bound to a new tab in a normal window."""
from __future__ import annotations

import re
import subprocess
import time
from urllib.parse import parse_qs, unquote, urlsplit

from ..dsl import Action
from . import Context, Result, child_env

PROFILE = "https://www.linkedin.com/in/me/"
COMMAND = "chrome open " + PROFILE
BUNDLE = "com.google.Chrome"
_BROWSER = r"(?:google )?chrome"
_PROFILE = (r"(?:find|look up|search for|open|go to|take me to|show(?: me)?|pull up|navigate to)"
            r" my linked[ -]?in(?: profile| page)?")
_REQUEST = re.compile(
    rf"(?:(?:open(?: up)?|launch|start|go to) {_BROWSER}(?:[,.]? (?:and(?: then)?|then)|[,.]) {_PROFILE}"
    rf"|{_PROFILE} (?:in|on|using) {_BROWSER}|(?:in|on|using) {_BROWSER},? {_PROFILE})"
)


def profile_request(spoken: str) -> Action | None:
    if _REQUEST.fullmatch(spoken):
        return Action("chrome", ["open", PROFILE], "open " + PROFILE, raw=COMMAND)
    return None


# Only constants enter the program. Read the destination of the returned
# tab, never a tab at an index or whichever one later has focus. No browser
# JavaScript, titles, profile data, cookies or history.
_PROGRAM = f'''
tell application id "{BUNDLE}"
    if (count of windows) is 0 then
        set targetWindow to make new window
    else
        set targetWindow to front window
    end if
    if mode of targetWindow is not "normal" then return "private"
    set targetTab to make new tab at end of tabs of targetWindow with properties {{URL:"{PROFILE}"}}
    set targetID to id of targetTab
    activate
    set previousURL to ""
    repeat 100 times
        if id of targetTab is not targetID then return "changed"
        set destination to URL of targetTab
        if destination starts with "https://www.linkedin.com/" and destination does not start with "{PROFILE}" then
            -- A stable self-profile redirect is sufficient for navigation.
            -- Secondary resources can keep Chrome loading for many seconds.
            if destination is previousURL and destination ends with "?isSelfProfile=true" then return destination
            if not (loading of targetTab) and (URL of targetTab is destination) then return destination
        end if
        set previousURL to destination
        delay 0.08
    end repeat
    return "timeout"
end tell
'''


def _navigate(ctx: Context) -> str:
    # A first-run Automation prompt can block osascript. Stop must retire
    # the pending request as well as prevent further observations.
    with subprocess.Popen(["/usr/bin/osascript", "-e", _PROGRAM], env=child_env(), text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        deadline = time.monotonic() + 35
        while not ctx.cancelled() and ctx.desktop_available() and time.monotonic() < deadline:
            try:
                out, error = proc.communicate(timeout=0.1)
            except subprocess.TimeoutExpired:
                continue
            if proc.returncode:
                return "permission" if "-1743" in error else "failed"
            return out.rstrip("\n")
        proc.kill()
        proc.communicate()
        return "timeout"


def _outcome(target: str) -> Result:
    if target == "private":
        return Result("Choose a regular Chrome window to access your LinkedIn profile.", ok=False)
    if target == "permission":
        return Result("Allow Google Chrome under Privacy & Security → Automation for Infinite.",
                      ok=False, denied=True)
    # The new tab must leave /in/me/ and reach a single canonical profile.
    # Keep all account identifiers and redirect parameters out of receipts.
    try:
        page = urlsplit(target)
        if page.scheme == "https" and page.netloc == "www.linkedin.com":
            if re.match(r"/(?:login|uas|checkpoint|authwall|signup)(?:/|$)", page.path):
                return Result("Sign in to LinkedIn in Chrome, then try again.", ok=False)
            path = unquote(page.path, errors="strict")
            flags = parse_qs(page.query, keep_blank_values=True).get("isSelfProfile", ["true"])
            if flags == ["true"] and re.fullmatch(r"/in/(?!me/?$)[\w-]+/?", path, re.I):
                return Result("Opened your LinkedIn profile in Google Chrome.", verified=True)
    except ValueError:
        pass
    return Result("Couldn’t verify your profile. Check the LinkedIn tab in Chrome.", ok=False, uncertain=True)


def open_profile(a: Action, ctx: Context) -> Result:
    from .script import app_path

    if a.raw != COMMAND or a.args != [PROFILE] or a.body is not None:
        return Result("Only the LinkedIn self-profile shortcut is supported.", ok=False, denied=True)
    for name in ("Google Chrome", "Chrome", BUNDLE):
        ctx.app_guard(name)
    if not app_path(BUNDLE):
        return Result("Google Chrome is not installed on this Mac.", ok=False)
    ctx.review_navigation(COMMAND)
    ctx.signal("route", route="Google Chrome", operation="open profile", foreground=True)
    if ctx.cancelled() or not ctx.desktop_available():
        return Result("Desktop no longer available.", ok=False, denied=True)
    result = _outcome(_navigate(ctx))
    result.replay = ""
    if result.verified:
        ctx.signal("evidence", route="Google Chrome", operation="open profile", detail=result.text)
    return result
