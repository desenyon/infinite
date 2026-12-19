"""Visible search checks. All Launch Services calls are replaced before dispatch."""
import dataclasses

import pytest

from infinite.agent import Agent
from infinite.policy import Policy
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets, navigation, script
from infinite.tools.objects import resolve_request

TASK = ", I want you to open up some news about the latest tech upgrade in AI"
NEWS = "https://news.google.com/search?q=the%20latest%20tech%20upgrade%20in%20AI"
BROWSER = ("/Applications/Example.app", "com.example.Example")


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "_check", lambda: None)
    monkeypatch.setattr(navigation, "_browser", lambda url: BROWSER)
    monkeypatch.setattr(navigation.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected dispatch"))
    registry = Registry(default_toolsets(), Context(cwd=str(tmp_path), confirm=True))
    yield registry
    registry.close()


def test_natural_navigation_only():
    assert resolve_request(TASK).args == ["news", "the latest tech upgrade in AI"]
    for phrase in ("Please open the latest news about AI.", "Pull up recent headlines on AI",
                   "Could you please open some news stories about AI?", "Open up news about AI, please.",
                   "I'd like you to open news articles for AI", "I want you to please open news about AI"):
        assert resolve_request(phrase).args == ["news", "AI"]
    for phrase in ("Open a web search for AI.", "Please open a Google search about AI"):
        assert resolve_request(phrase).args == ["web", "AI"]
    for text in ("Find recent news about AI", "Read the news about AI", "Research AI news",
                 "Summarize the latest news about AI", "Open the latest news", "Search for AI",
                 "Open news about ", "Open up news about AI in Chrome",
                 "Open news about AI and summarize the article", "Open news about AI and send it to me",
                 "Open news about AI and get me a summary", "Open news about AI to read the latest report",
                 "Open news about AI and delete my downloads", "Open news about AI. Open Chrome",
                 "Open news about AI then send it", "Open news about AI and read it out loud",
                 "Open news about AI\nOpen Chrome", "Open news about AI\u202eopen", "Open news about https://test.com",
                 "Open news about AI&next=/evil", "Open news about " + "a" * 121):
        assert resolve_request(text) is None, text


def test_fixed_review_and_verified_handoff(reg, tmp_path, monkeypatch):
    approvals, commands = [], []
    reg.ctx.review = lambda text, reason: approvals.append((text, reason)) or True

    def dispatch(args, **kwargs):
        assert not kwargs.get("shell")
        commands.append(args)
        return navigation.subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(navigation.subprocess, "run", dispatch)
    model = Fake([])
    agent = Agent(model, reg, state_dir=str(tmp_path))
    run = agent.run(TASK)
    assert run.status == "done" and run.steps == run.cost == 0 and not model.calls
    assert run.answer == "Sent the Google News search to your default browser."
    assert approvals == [("Open Google News in your default browser\n"
                          f"Search for “the latest tech upgrade in AI”\n{NEWS}", "foreground")]
    assert commands == [["/usr/bin/open", "-a", BROWSER[0], NEWS]]
    run = agent.run("Open a web search for C++ & Café #2")
    url = "https://www.google.com/search?q=C%2B%2B%20%26%20Caf%C3%A9%20%232"
    assert run.status == "done" and commands[-1][-1] == url
    assert approvals[-1] == ("Open Google Search in your default browser\nSearch for “C++ & Café #2”\n"
                              + url, "foreground")


def test_approval_is_bound_to_query_app_policy_and_desktop(reg, monkeypatch):
    request = resolve_request(TASK)
    assert reg.execute(request).denied
    reg.ctx.review = lambda *_: pytest.fail("unexpected review")
    assert reg.execute(dataclasses.replace(request, args=["news", "other"])).denied
    assert reg.execute(dataclasses.replace(request, body="code")).denied
    reg.ctx.wait_for_desktop = lambda _: False
    assert reg.execute(request).denied
    reg.ctx.wait_for_desktop = lambda _: True
    for blocked in ("Example", BROWSER[1]):
        reg.ctx.policy = Policy.from_dict({"apps": {"deny": [blocked]}})
        assert "off-limits" in reg.execute(request).text
    for blocked in ("web open", "news.google.com", "browse news"):
        reg.ctx.policy = Policy.from_dict({"commands": {"deny": [blocked]}})
        assert reg.execute(request).denied
    reg.ctx.policy = Policy.from_dict({"commands": {"confirm": ["web open"]}})
    reg.ctx.review = lambda *_: False
    assert reg.execute(request).denied
    reg.ctx.policy = None
    reg.ctx.review = lambda *_: True
    answers = iter([BROWSER, ("/Applications/Other.app", "com.example.Other")])
    monkeypatch.setattr(navigation, "_browser", lambda _: next(answers))
    assert reg.execute(request).denied


def test_no_false_success(reg, monkeypatch):
    reg.ctx.review = lambda *_: True
    request = resolve_request(TASK)
    monkeypatch.setattr(navigation.subprocess, "run",
                        lambda *a, **kw: navigation.subprocess.CompletedProcess([], 1))
    result = reg.execute(request)
    assert not result.ok and not result.verified
    monkeypatch.setattr(navigation, "_browser", lambda _: None)
    result = reg.execute(request)
    assert not result.ok and "default browser" in result.text


def test_opt_in_does_not_authorize_model_navigation_or_override_policy(reg, monkeypatch):
    reg.ctx.hands_off_navigation = True
    reg.ctx.review = lambda *_: False
    request = resolve_request(TASK)
    assert reg.execute(request).denied
    for rule in ("web open", "news.google.com", "browse news", "Open Google News"):
        reg.ctx.policy = Policy.from_dict({"commands": {"confirm": [rule]}})
        assert reg.execute(request, direct_request=True).denied
    reg.ctx.policy = None
    reg.ctx.desktop_available = lambda: False
    assert reg.execute(request, direct_request=True).denied
    reg.ctx.desktop_available = lambda: True
    monkeypatch.setattr(navigation.subprocess, "run",
                        lambda *a, **kw: navigation.subprocess.CompletedProcess([], 0))
    assert reg.execute(request, direct_request=True).verified
    assert reg.execute(request).denied
