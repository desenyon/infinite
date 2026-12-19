"""Voice to Chrome routing. Never launch a browser, use an account or submit URLs."""
import dataclasses
import shutil
import subprocess

import pytest

from infinite import dsl
from infinite.agent import Agent
from infinite.policy import Policy
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, chrome, default_toolsets, script
from infinite.tools.objects import resolve_request


TASK = "Open Chrome and find my LinkedIn."
PROFILE = "https://www.linkedin.com/in/sample-user/?isSelfProfile=true"


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "_check", lambda: None)
    monkeypatch.setattr(script, "app_path", lambda name: "/mock/Chrome.app" if name == chrome.BUNDLE else None)
    monkeypatch.setattr(chrome, "_navigate", lambda *_: pytest.fail("unexpected browser dispatch"))
    registry = Registry(default_toolsets(), Context(cwd=str(tmp_path), confirm=True))
    yield registry
    registry.close()


def test_self_profile_only():
    for phrase in (TASK, "Open Google Chrome, and then find my Linked In profile!",
                   "Open Chrome and open my LinkedIn", ", I want you to open Chrome and find my LinkedIn.",
                   "Could you please open up Chrome and go to my LinkedIn page?",
                   "Look up my LinkedIn in Chrome", "In Chrome, show me my LinkedIn.",
                   "Open Chrome. And find my Linked-In.",
                   "Launch Chrome and pull up my LinkedIn profile, please."):
        route = resolve_request(phrase)
        assert route and route.raw == "chrome open https://www.linkedin.com/in/me/"
    assert chrome.profile_request("open chrome") is None
    for phrase in ("Find my LinkedIn", "Search LinkedIn in Chrome",
                   "Open Chrome and find my LinkedIn connections", "Open Chrome and find her LinkedIn",
                   "Open Chrome and find my LinkedIn and message someone", "Open my LinkedIn in Safari",
                   "Open my LinkedIn in Chrome.\nThen copy my URL", "Don't open my LinkedIn in Chrome",
                   "Open Chrome and find my LinkedIn profile URL", "Open Chrome and find my LinkedIn.com"):
        assert resolve_request(phrase) is None


def test_profile_no_model_no_private_receipt(reg, tmp_path, monkeypatch):
    calls, events = [], []
    reg.ctx.wait_for_desktop = lambda operation: calls.append(operation) or True
    reg.ctx.review = lambda command, reason: calls.append((command, reason)) or True
    reg.ctx.on_event = lambda kind, data: events.append((kind, data))
    monkeypatch.setattr(chrome, "_navigate", lambda _: calls.append("open") or PROFILE)
    model = Fake([])
    agent = Agent(model, reg, state_dir=str(tmp_path), on_event=reg.ctx.on_event)
    result = agent.run(TASK)
    assert result.status == "done" and result.steps == result.cost == 0 and not model.calls
    assert result.answer == "Opened your LinkedIn profile in Google Chrome."
    assert calls == ["chrome open", (chrome.COMMAND, "foreground"), "open"]
    assert "app" not in reg.loaded
    assert [e[0] for e in events] == ["start", "action", "route", "evidence", "result", "finish"]
    assert events[0][1]["provider"] == "native" and events[2][1]["foreground"]
    ledger = next((tmp_path / "runs").glob("*.jsonl")).read_text()
    for private in ("sample-user", "isSelfProfile"):
        assert private not in str(events) and private not in ledger


def test_no_dispatch_without_desktop_or_explicit_foreground_approval(reg):
    action = resolve_request(TASK)
    reg.ctx.confirm = False
    reg.ctx.approve = lambda _: True
    reg.ctx.policy = Policy.from_dict({"commands": {"allow": ["chrome"]}})
    assert reg.execute(action).denied
    reg.ctx.review = lambda *_: False
    assert reg.execute(action).denied
    reg.ctx.review = lambda *_: pytest.fail("unexpected review")
    reg.ctx.wait_for_desktop = lambda _: False
    assert reg.execute(action).denied
    reg.ctx.wait_for_desktop = lambda _: True
    for name in ("Google Chrome", "Chrome", "com.google.Chrome"):
        reg.ctx.policy = Policy.from_dict({"apps": {"deny": [name]}})
        assert "off-limits" in reg.execute(action).text
    reg.ctx.policy = Policy.from_dict({"commands": {"deny": ["linkedin"]}})
    assert reg.execute(action).denied


def test_never_open_unreviewed_target(reg):
    reg.ctx.review = lambda *_: pytest.fail("unexpected review")
    for text in [chrome.COMMAND + "/more", chrome.COMMAND + " inject", "chrome open javascript:alert(1)",
                 "chrome open https://www.linkedin.com.evil/", chrome.COMMAND + " <<E\nfoo\nE"]:
        assert reg.execute(dsl.parse(text, reg.commands()).actions[0]).denied
    approved = resolve_request(TASK)
    assert reg.execute(dataclasses.replace(approved, args=["open", "https://example.org"])).denied
    assert reg.execute(dataclasses.replace(approved, body="code")).denied


def test_revoke_after_approval_and_missing_chrome(reg, monkeypatch):
    action = resolve_request(TASK)
    cancelled = False
    reg.ctx.cancelled = lambda: cancelled

    def stop(*_):
        nonlocal cancelled
        cancelled = True
        return True

    reg.ctx.review = stop
    assert reg.execute(action).denied
    cancelled = False
    reg.ctx.review = lambda *_: pytest.fail("unexpected review")
    monkeypatch.setattr(script, "app_path", lambda _: None)
    assert "not installed" in reg.execute(action).text


def test_only_verify_redirect_to_canonical_profile():
    for value in (chrome.PROFILE, "https://www.linkedin.com/in/me", "https://www.linkedin.com/in/%6De/",
                  "https://www.linkedin.com/in/abc/details/", "https://www.linkedin.com/in/abc%2Fdetails",
                  "https://www.linkedin.com/in/../", "https://www.linkedin.com/in/abc%20de",
                  "https://www.linkedin.com/in/abc/?isSelfProfile=false",
                  "https://www.linkedin.com.evil/in/abc/", "https://www.linkedin.com@evil.site/in/abc/",
                  "http://www.linkedin.com/in/abc/", "https://www.linkedin.com/feed/",
                  "changed", "failed", "timeout", ""):
        result = chrome._outcome(value)
        assert not result.ok and not result.verified and result.uncertain
    for url in (PROFILE, "https://www.linkedin.com/in/jos%C3%A9-42", "https://www.linkedin.com/in/example/"):
        assert chrome._outcome(url).verified
    for path in ("login", "checkpoint/challenge", "authwall", "uas/login"):
        result = chrome._outcome("https://www.linkedin.com/" + path + "?sensitive")
        assert not result.ok and "Sign in" in result.text and "sensitive" not in result.text
    assert chrome._outcome("permission").denied
    assert not chrome._outcome("private").ok


def test_pending_automation_is_cancelled(monkeypatch):
    ctx = Context()

    class Pending:
        killed = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            assert self.killed

        def communicate(self, timeout=None):
            if self.killed:
                return "", ""
            ctx.cancelled = lambda: True
            raise subprocess.TimeoutExpired("osascript", timeout)

        def kill(self):
            self.killed = True

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: Pending())
    assert chrome._navigate(ctx) == "timeout"


def test_navigation_script_compiles_offline(tmp_path):
    if not shutil.which("osacompile") or not script.app_path(chrome.BUNDLE):
        pytest.skip("Requires the macOS Google Chrome scripting dictionary")
    subprocess.run(["osacompile", "-o", str(tmp_path / "check.scpt"), "-"], input=chrome._PROGRAM,
                   text=True, capture_output=True, check=True)
