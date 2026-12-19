"""Launch a named application via Launch Services, without reading its UI."""
from __future__ import annotations

import plistlib
import re
import threading
import time
from pathlib import Path

from ..dsl import Action
from . import Context, Result

# First name is the on-disk app name. No arbitrary paths, URLs or arguments.
_APPS = {
    "com.google.Chrome": ("Google Chrome", "Chrome"),
    "com.apple.Safari": ("Safari", "Apple Safari"),
    "com.apple.finder": ("Finder",),
    "com.apple.iCal": ("Calendar", "Apple Calendar", "iCal"),
    "com.apple.Notes": ("Notes", "Apple Notes"),
    "com.apple.reminders": ("Reminders", "Apple Reminders"),
    "com.apple.calculator": ("Calculator",),
    "com.apple.Preview": ("Preview",),
    "com.apple.TextEdit": ("TextEdit", "Text Edit"),
    "com.apple.clock": ("Clock",),
    "com.apple.weather": ("Weather", "Apple Weather"),
    "com.apple.Maps": ("Maps", "Apple Maps"),
    "com.apple.Dictionary": ("Dictionary",),
    "com.apple.freeform": ("Freeform", "Free Form"),
}
_NAMES = {name.casefold(): bundle for bundle, names in _APPS.items() for name in names}
_REQUEST = re.compile(
    r"(?:please,? )?(?:(?:(?:can|could|would) you|i (?:want|need|would like) you to|i['’]d like you to) )?"
    r"(?:please,? )?(?:open(?: up)?|launch|start|switch to|bring up) (?:the )?"
    r"([a-z ]+?)(?: app(?:lication)?)?(?:,? please)?[.?!]?"
)


def launch_request(spoken: str) -> Action | None:
    if len(spoken) > 128 or not spoken.isprintable():
        return None
    match = _REQUEST.fullmatch(" ".join(spoken.casefold().split()))
    bundle = _NAMES.get(match[1]) if match else None
    return Action("launch", [bundle], bundle, raw="launch " + bundle) if bundle else None


def _installed(bundle: str) -> Path | None:
    from AppKit import NSWorkspace

    url = NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(bundle)
    if not url or not url.isFileURL():
        return None
    # Launch Services can also return a second copy on a mounted disk.
    path = Path(url.path())
    if path.name != _APPS[bundle][0] + ".app" or str(path.parent) not in {
        "/Applications", "/System/Applications", "/System/Library/CoreServices",
        "/System/Volumes/Preboot/Cryptexes/App/System/Applications",
    } or path.is_symlink():
        return None
    try:
        with (path / "Contents" / "Info.plist").open("rb") as f:
            if plistlib.load(f).get("CFBundleIdentifier") == bundle:
                return path
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    return None


def _activate(path: Path, bundle: str, ctx: Context) -> bool:
    from AppKit import NSWorkspace, NSWorkspaceOpenConfiguration
    from Foundation import NSURL

    # The host runs off the main thread. Use the Launch Services completion
    # rather than polling NSWorkspace's run-loop-cached application list.
    done = threading.Event()
    matched = False

    def complete(app, error):
        nonlocal matched
        try:
            matched = bool(error is None and app and app.bundleIdentifier() == bundle
                           and app.processIdentifier() > 0 and not app.isTerminated())
        finally:
            done.set()

    config = NSWorkspaceOpenConfiguration.configuration()
    config.setActivates_(True)
    config.setAllowsRunningApplicationSubstitution_(False)
    url = NSURL.fileURLWithPath_(str(path))
    if ctx.cancelled() or not ctx.desktop_available():
        return False
    NSWorkspace.sharedWorkspace().openApplicationAtURL_configuration_completionHandler_(url, config, complete)
    deadline = time.monotonic() + 8
    while not done.wait(0.05):
        if ctx.cancelled() or time.monotonic() >= deadline:
            return False
    return matched


def open_app(a: Action, ctx: Context) -> Result:
    bundle = a.args[0] if len(a.args) == 1 else ""
    if bundle not in _APPS or a != Action("launch", [bundle], bundle, raw="launch " + bundle):
        return Result("Choose one supported application.", ok=False, denied=True, replay="")
    names = _APPS[bundle]
    for name in (*names, bundle):
        ctx.app_guard(name)
    path = _installed(bundle)
    if not path:
        return Result(f"Couldn’t locate a supported installation of {names[0]}.", ok=False, replay="")
    ctx.review_navigation(f"Open {names[0]}")
    if _installed(bundle) != path:
        return Result("The application changed. Try again.", ok=False, denied=True, replay="")
    ctx.signal("route", route=names[0], operation="launch", foreground=True)
    if ctx.cancelled() or not ctx.desktop_available():
        return Result("Cancelled.", ok=False, replay="")
    if not _activate(path, bundle, ctx):
        return Result(f"Couldn’t verify that {names[0]} opened.", ok=False, uncertain=True, replay="")
    message = f"Opened {names[0]}."
    ctx.signal("evidence", route=names[0], operation="launch", detail=message)
    return Result(message, verified=True, replay="")
