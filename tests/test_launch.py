"""Bounded app launch requests. All OS interactions use local doubles."""
import dataclasses
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from infinite.agent import Agent
from infinite.policy import Policy
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets, launch, script


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "_check", lambda: None)
    monkeypatch.setattr(launch, "_installed", lambda _: Path("/mock/Google Chrome.app"))
    monkeypatch.setattr(launch, "_activate", lambda *_: pytest.fail("unexpected app dispatch"))
    registry = Registry(default_toolsets(), Context(cwd=str(tmp_path), confirm=True))
    yield registry
    registry.close()


def test_complete_app_requests():
    for request, bundle in [
        ("Open Chrome", "com.google.Chrome"),
        ("Please launch the Google Chrome app.", "com.google.Chrome"),
        ("Could you open up safari, please?", "com.apple.Safari"),
        ("Switch to Finder!", "com.apple.finder"),
        ("I want you to open the Calendar application", "com.apple.iCal"),
        ("I’d like you to open Apple Notes", "com.apple.Notes"),
        ("Can you please start Text Edit?", "com.apple.TextEdit"),
        ("Bring up the calculator", "com.apple.calculator"),
    ]:
        assert launch.launch_request(request).raw == f"launch {bundle}"
    for request in [
        "Open", "Chrome", "Don't open Chrome", "Open Chrome and go to mail",
        "Open Calendar tomorrow", "open my notes", "open Notes.txt", "start the timer",
        "Open Terminal", "open Shortcuts", "Start System Settings", "open Passwords",
        "launch com.apple.finder", "launch /Applications/Safari.app", "Open Safari\nopen Notes",
        "open https://example.org", "Open chrome; echo ok", "open chrome --args", "open Chrome.app",
    ]:
        assert launch.launch_request(request) is None


def test_only_explicit_user_request_uses_preference(reg, tmp_path, monkeypatch):
    calls = []
    reg.ctx.wait_for_desktop = lambda cmd: calls.append(cmd) or True
    reg.ctx.hands_off_navigation = True
    reg.ctx.review = lambda *_: False
    monkeypatch.setattr(launch, "_activate", lambda path, bundle, ctx: calls.append(bundle) or True)
    assert reg.execute(launch.launch_request("Open Chrome"), with_docs=False).denied
    model = Fake([])
    result = Agent(model, reg, state_dir=str(tmp_path)).run("Open Chrome.")
    assert calls == ["launch", "launch", "com.google.Chrome"]
    assert result.status == "done" and result.answer == "Opened Google Chrome."
    assert result.steps == result.cost == 0 and not model.calls
    assert not reg.ctx.direct_navigation
    assert "app" not in reg.loaded


def test_default_review_policy_and_desktop(reg, monkeypatch):
    action = launch.launch_request("Open Chrome")
    reg.ctx.confirm = False
    assert reg.execute(action, direct_request=True).denied
    reg.ctx.hands_off_navigation = True
    for alias in ("Chrome", "Google Chrome", "com.google.Chrome"):
        reg.ctx.policy = Policy.from_dict({"apps": {"deny": [alias]}})
        assert not reg.execute(action, direct_request=True).ok
    for rule in ("launch", "Open Google Chrome"):
        reg.ctx.policy = Policy.from_dict({"commands": {"confirm": [rule]}})
        assert reg.execute(action, direct_request=True).denied
    reg.ctx.policy = None
    reg.ctx.wait_for_desktop = lambda cmd: False
    assert reg.execute(action, direct_request=True).denied
    reg.ctx.wait_for_desktop = lambda cmd: True
    reg.ctx.desktop_available = lambda: False
    assert reg.execute(action, direct_request=True).denied


def test_never_dispatch_modified_actions_or_stale_app(reg, monkeypatch):
    action = launch.launch_request("Launch Chrome")
    reg.ctx.hands_off_navigation = True
    for changes in ({"raw": "launch com.apple.Terminal"}, {"body": "unexpected"},
                    {"args": ["com.apple.Terminal"]}, {"args": ["com.google.Chrome", "--extra"]}):
        assert reg.execute(dataclasses.replace(action, **changes), direct_request=True).denied
    monkeypatch.setattr(launch, "_installed", lambda _: None)
    assert not reg.execute(action, direct_request=True).ok
    locations = iter(["/mock/Google Chrome.app", "/mock/replacement.app"])
    monkeypatch.setattr(launch, "_installed", lambda _: next(locations))
    assert reg.execute(action, direct_request=True).denied


def test_only_verified_launch_receives_credit(reg, monkeypatch):
    events = []
    reg.ctx.review = lambda text, reason: events.append((text, reason)) or True
    reg.ctx.on_event = lambda kind, _: events.append(kind)
    monkeypatch.setattr(launch, "_activate", lambda *_: False)
    result = reg.execute(launch.launch_request("open Chrome"))
    assert not result.verified and not result.ok and result.uncertain
    assert events == [("Open Google Chrome", "foreground"), "route"]


def test_workspace_completion_requires_live_matching_bundle(monkeypatch):
    app = SimpleNamespace(bundleIdentifier=lambda: "com.apple.finder", processIdentifier=lambda: 42,
                          isTerminated=lambda: False)
    config = SimpleNamespace(setActivates_=lambda value: None,
                             setAllowsRunningApplicationSubstitution_=lambda value: None)
    workspace = SimpleNamespace(openApplicationAtURL_configuration_completionHandler_=
                                lambda url, config, complete: complete(app, None))
    monkeypatch.setitem(sys.modules, "AppKit", SimpleNamespace(
        NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace),
        NSWorkspaceOpenConfiguration=SimpleNamespace(configuration=lambda: config)))
    monkeypatch.setitem(sys.modules, "Foundation", SimpleNamespace(NSURL=SimpleNamespace(fileURLWithPath_=str)))
    path = Path("/mock/Finder.app")
    assert launch._activate(path, "com.apple.finder", Context())
    assert not launch._activate(path, "com.apple.Safari", Context())
    app.isTerminated = lambda: True
    assert not launch._activate(path, "com.apple.finder", Context())
