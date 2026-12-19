"""No live apps or network. Navigation consent never comes from model output."""
from infinite import dsl
from infinite.policy import Policy
from infinite.tools import Context, Registry, Result, Tool, Toolset, chrome, default_toolsets, script
from infinite.tools.objects import resolve_request


def test_model_replay_and_policy_cannot_use_direct_consent(monkeypatch):
    monkeypatch.setattr(script, "_check", lambda: None)
    monkeypatch.setattr(script, "app_path", lambda _: "/mock/Chrome.app")
    calls = []
    monkeypatch.setattr(chrome, "_navigate", lambda _: calls.append("sent") or "https://www.linkedin.com/in/test/")
    ctx = Context(hands_off_navigation=True, confirm=True)
    reg = Registry(default_toolsets(), ctx)
    request = resolve_request("open chrome and open my LinkedIn")
    assert reg.execute(request).denied
    assert not calls
    for rule in ("deny", "confirm"):
        ctx.policy = Policy.from_dict({"commands": {rule: ["chrome open"]}})
        assert reg.execute(request, direct_request=True).denied
    ctx.policy = None
    ctx.desktop_available = lambda: False
    assert reg.execute(request, direct_request=True).denied
    assert not calls
    ctx.desktop_available = lambda: True
    assert reg.execute(request, direct_request=True).verified
    assert reg.execute(request).denied and not ctx.direct_navigation and calls == ["sent"]


def test_only_user_specified_headless_https_gets_skip_review(monkeypatch):
    monkeypatch.delenv("INFINITE_CDP", raising=False)
    monkeypatch.delenv("INFINITE_HEADLESS", raising=False)
    ctx = Context(hands_off_navigation=True, confirm=True)
    tools = [Tool("web " + name, "", "", lambda a, ctx: Result("opened")) for name in ["open", "click", "fill"]]
    reg = Registry([Toolset("web", "test", tools, core=True)], ctx)
    request = dsl.Action("web", ["open", "https://example.org"], "open https://example.org", raw="web open https://example.org")
    assert reg.execute(request, direct_request=True).ok
    assert reg.execute(request).denied
    for cmd in ["open http://example.org", "click link", "fill hello"]:
        assert reg.execute(dsl.Action("web", cmd.split(), cmd, raw="web " + cmd), direct_request=True).denied
    monkeypatch.setenv("INFINITE_CDP", "attached")
    assert reg.execute(request, direct_request=True).denied
    monkeypatch.delenv("INFINITE_CDP")
    ctx.policy = Policy.from_dict({"commands": {"confirm": ["web open"]}})
    assert reg.execute(request, direct_request=True).denied
