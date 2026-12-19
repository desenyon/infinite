"""Explicit visible navigation. Never treat a request to research as a request to open a search."""
from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path
from urllib.parse import quote

from ..dsl import Action
from . import Context, Result, child_env

_DESTINATIONS = {
    "news": ("Google News", "https://news.google.com/search?q="),
    "web": ("Google Search", "https://www.google.com/search?q="),
}
_COMMAND = re.compile(
    r"^,? *(?:please,? )?(?:(?:(?:can|could|would) you|i (?:want|need|would like) you to|i['’]d like you to) )?"
    r"(?:please,? )?(.+?)(?:,? please)?[.!?]?$", re.I
)
_SEARCH = re.compile(
    r"(?:open(?: up)?|pull up) (?:(?P<news>(?:(?:some|the) )?(?:(?:latest|recent) )?"
    r"(?:news(?: (?:articles|stories|headlines))?|headlines) (?:about|on|for|related to))"
    r"|(?:a )?(?:web|google) search (?:for|about|on)) (?P<query>.+)", re.I
)
# Disallow sentence boundaries, URLs, control characters and follow-on work.
# Ambiguous requests stay on the normal reasoning path.
_CLAUSE = re.compile(
    r"\b(?:then|also|afterwards|but|(?:and|or|to) (?:please |can you |could you )?"
    r"(?:open|search|go|find|show|tell|give|read|get|send|write|save|copy|share|email|post|download|click|"
    r"compare|explain|summari[sz]e|report|analy[sz]e|list|rank|choose|pick|check|see|take|pull|follow|"
    r"delete|move|buy|extract|forward|print|notify|research|use|do|call|create|start|launch|translate|"
    r"make|evaluate|generate|provide|collect|gather|locate|bring)|"
    r"(?:in|using|on) (?:my )?(?:google chrome|chrome|safari|firefox|edge|brave|aside|a new tab))\b", re.I
)


def _valid(query: str) -> bool:
    return (0 < len(query) <= 120 and query.strip() == query and "  " not in query
            and re.fullmatch(r"[\w #+&%’'-]+", query) is not None and any(c.isalnum() for c in query)
            and not _CLAUSE.search(query))


def _action(kind: str, query: str) -> Action:
    args = [kind, query]
    return Action("browse", args, shlex.join(args), raw=shlex.join(["browse", *args]))


def resolve_navigation(task: str) -> Action | None:
    if len(task) > 320 or not task.isprintable():
        return None
    phrasing = _COMMAND.fullmatch(" ".join(task.split()))
    if not phrasing:
        return None
    command = phrasing[1]
    if "chrome" in command.casefold():
        from .chrome import profile_request
        if profile := profile_request(command.casefold()):
            return profile
    search = _SEARCH.fullmatch(command)
    if search and _valid(search["query"]):
        return _action("news" if search["news"] else "web", search["query"])
    return None


def _browser(url: str) -> tuple[str, str] | None:
    """Resolve the OS handler without opening or inspecting any browser tabs."""
    from AppKit import NSWorkspace
    from Foundation import NSBundle, NSURL

    app = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_(url))
    bundle = NSBundle.bundleWithURL_(app) if app and app.isFileURL() else None
    if bundle and bundle.bundleIdentifier() and app.path().endswith(".app"):
        return str(app.path()), str(bundle.bundleIdentifier())
    return None


def browse(a: Action, ctx: Context) -> Result:
    if (len(a.args) != 2 or a.args[0] not in _DESTINATIONS or not _valid(a.args[1])
            or a != _action(*a.args)):
        return Result("Choose a single news or web search.", ok=False, denied=True)
    kind, query = a.args
    name, base = _DESTINATIONS[kind]
    url = base + quote(query, safe="")
    review = f"Open {name} in your default browser\nSearch for “{query}”\n{url}"
    rules = {verdict[0] for text in (review, url, "web open " + url)
             if ctx.policy and (verdict := ctx.policy.verdict(text))}
    if "deny" in rules:
        return Result("Search denied by policy.", ok=False, denied=True)
    browser = _browser(url)
    if not browser:
        return Result("Set a default browser in System Settings first.", ok=False)
    path, bundle = browser
    ctx.app_guard(Path(path).stem)
    ctx.app_guard(bundle)
    if bundle == "com.google.Chrome":
        ctx.app_guard("Chrome")
    if "confirm" in rules:
        ctx.policy_review = True  # navigation context is scoped to this operation
    ctx.review_navigation(review)
    if browser != _browser(url):
        return Result("Your default browser changed. Review the search again.", ok=False, denied=True)
    ctx.signal("route", route=name, operation="open search", foreground=True)
    if ctx.cancelled() or not ctx.desktop_available():
        return Result("Desktop no longer available.", ok=False, denied=True)
    # Bind the operation to the reviewed application, even if the default
    # changes again. Launch Services acknowledges handoff, not page load.
    result = subprocess.run(["/usr/bin/open", "-a", path, url], env=child_env(), capture_output=True, timeout=8)
    if result.returncode:
        return Result("macOS couldn’t open this search in your browser.", ok=False, replay="")
    message = f"Sent the {name} search to your default browser."
    ctx.signal("evidence", route=name, operation="open search", detail=message)
    return Result(message, verified=True, replay="")
