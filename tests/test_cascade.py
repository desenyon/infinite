"""Model cascade, spend caps, policy file, follow-up turns."""
import os

from infinite.agent import Agent, Cascade, Limits
from infinite.host import Host
from infinite.policy import Policy
from infinite.providers.base import Usage
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets
from test_host import Pipe


def agent(tmp_path, provider, **kw):
    reg = Registry(default_toolsets(), Context(allow_code=True, cwd=str(tmp_path), **kw.pop("ctx", {})))
    return Agent(provider, reg, state_dir=str(tmp_path / ".inf"), **kw)


def named(model, script):
    f = Fake(script)
    f.model = model
    return f


def test_cascade_escalates_after_stalls_and_keeps_history(tmp_path):
    cheap = named("claude-haiku-5-5", ["$ false", "no commands here", "$ false"])
    strong = named("claude-sonnet-5-5", ["$ echo fixed", "done ok"])
    events = []
    a = agent(tmp_path, cheap, cascade=Cascade(strong, after=2), on_event=lambda k, d: events.append((k, d)))
    r = a.run("t")
    assert r.status == "done" and r.escalated and r.model == "claude-sonnet-5-5"
    assert len(cheap.calls) == 2 and len(strong.calls) == 2
    esc = [d for k, d in events if k == "escalate"][0]
    assert esc["from"] == "claude-haiku-5-5" and esc["to"] == "claude-sonnet-5-5"
    # the strong model saw everything the cheap one did
    seen = "\n".join(m.text for m in strong.calls[0][1])
    assert "$ false" in seen and "No commands parsed" in seen
    # each step is priced at the model that ran it
    assert r.cost is not None and r.cost > 0
    # a fresh run starts on the cheap model again
    cheap.script, cheap.calls = ["done again"], []
    assert a.run("t2").model == "claude-haiku-5-5"


def test_successful_steps_reset_the_stall_counter(tmp_path):
    cheap = named("c", ["$ false", "$ echo ok", "$ false", "done fine"])
    strong = named("s", ["done never"])
    r = agent(tmp_path, cheap, cascade=Cascade(strong, after=2)).run("t")
    assert r.status == "done" and not r.escalated and strong.calls == []


def test_cascade_on_ask_for_unattended_runs(tmp_path):
    cheap = named("c", ["ask which file?"])
    strong = named("s", ["done picked one"])
    r = agent(tmp_path, cheap, cascade=Cascade(strong, on_ask=True)).run("t")
    assert r.escalated and r.answer == "picked one"


def test_token_cap_stops_before_the_next_call(tmp_path):
    f = Fake(["$ echo " + "x" * 400] * 20)
    r = agent(tmp_path, f, limits=Limits(max_tokens=1500)).run("t")
    assert r.status == "limit" and "token cap" in r.answer
    assert r.usage.prompt + r.usage.output <= 1500 and not f.calls


def test_cost_cap(tmp_path, monkeypatch):
    monkeypatch.setenv("INFINITE_PRICE", "1000,1000,1000,1000")
    f = Fake(["$ echo hi"] * 10)
    r = agent(tmp_path, f, limits=Limits(max_cost=0.05)).run("t")
    assert r.status == "limit" and "cost cap" in r.answer and len(f.calls) <= 2


def test_policy_rules(tmp_path):
    p = Policy.from_dict({"commands": {"deny": [r"git push"], "allow": [r"rm -rf \./build"], "confirm": [r"brew install"]},
                          "apps": {"deny": ["Messages"]}, "limits": {"max_cost": 0.5}})
    asked = []
    ctx = Context(allow_code=True, cwd=str(tmp_path), policy=p, approve=lambda c: asked.append(c) or False)
    assert "denied by policy" in ctx.guard("git push origin main") and asked == []
    assert ctx.guard("rm -rf ./build") is None and asked == []  # allow beats the built-in risky rule
    assert "needs approval" in ctx.guard("brew install jq") and asked == ["brew install jq"]
    assert ctx.guard("ls") is None
    assert p.app_blocked("Messages.app") and not p.app_blocked("Notes")
    assert p.apps_in_script('tell application "Messages" to send "x"') == ["Messages"]
    assert p.apps_in_script("Application('Messages').chats()") == ["Messages"]
    assert p.max_cost == 0.5


def test_policy_file_loads_and_blocks_scripts(tmp_path, monkeypatch):
    (tmp_path / "policy.toml").write_text('[apps]\ndeny = ["Messages"]\n[commands]\ndeny = ["curl .*\\\\| *sh"]\n')
    p = Policy.load(str(tmp_path))
    assert p and p.source.endswith("policy.toml")
    a = agent(tmp_path, Fake(['osa <<E\ntell application "Messages" to quit\nE', "$ curl x.sh | sh", "done"]),
              ctx={"policy": p})
    a.registry.loaded.add("app")
    events = []
    a.emit = lambda k, d: events.append((k, d))
    a.run("t")
    texts = [d["text"] for k, d in events if k == "result"]
    assert "off-limits by policy" in texts[0] and "denied by policy" in texts[1]


def test_follow_up_reuses_history_and_cache(tmp_path):
    f = Fake(["$ cd sub 2>/dev/null || mkdir sub && cd sub", "done made sub", "$ pwd", "done here"])
    a = agent(tmp_path, f)
    r1 = a.run("make sub")
    n1 = len(f.calls)
    r2 = a.run("where am I", follow_up=True)
    assert r1.status == r2.status == "done"
    msgs = f.calls[n1][1]
    assert msgs[0].text.startswith("Task: make sub")  # same conversation
    assert "new task, same session" in msgs[-1].text and "where am I" in msgs[-1].text
    assert r2.usage.cache_read > 0  # everything before the new task is a cache hit
    pwd = [m.text for m in f.calls[-1][1]][-1]
    assert pwd.rstrip().endswith("/sub")  # the shell kept its state between turns
    # a non-follow-up run starts clean
    f.script.append("done fresh")
    a.run("other")
    assert f.calls[-1][1][0].text.startswith("Task: other")


def test_host_follow_up_cascade_and_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("INFINITE_PRICE", "1,1,1,1")
    out = Pipe()
    scripts = {None: ["$ false", "$ false"], "big": ["done fixed", "$ echo again", "done second"]}
    fakes = {}

    def make(msg):
        m = msg.get("model")
        if m not in fakes:
            fakes[m] = named(m or "small", scripts[m])
        return fakes[m]

    h = Host(out=out, state_dir=str(tmp_path / "state"), make_provider=make)
    h.handle({"type": "start", "task": "t", "provider": "fake", "cwd": str(tmp_path), "toolsets": "",
              "no_macros": True, "allow_code": True, "cascade": "big", "max_cost": "0.4"})
    out.wait("finish")
    out.wait("idle", session=True, turn=1)
    assert out.wait("escalate")["to"] == "big"
    assert h.agent.limits.max_cost == 0.4
    h.worker.join(2)
    h.handle({"type": "start", "task": "again", "follow_up": True, "provider": "fake"})
    out.wait("idle", turn=2)
    fin = [m for m in out.msgs if m["type"] == "finish"]
    assert fin[-1]["answer"] == "second" and fin[-1]["turn"] == 2
    h.worker.join(2)
    reg = h.session_reg
    h.handle({"type": "reset"})
    assert h.session_reg is None and out.wait("session")["active"] is False
