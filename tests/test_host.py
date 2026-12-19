"""The JSON-lines host: the protocol native front ends drive."""
import io
import json
import threading
import time

from infinite.host import Host
from infinite.providers.fake import Fake


class Pipe(io.TextIOBase):
    """Collects host output and lets a test wait for a message."""

    def __init__(self):
        self.msgs: list[dict] = []
        self.cv = threading.Condition()

    def write(self, s):
        with self.cv:
            for line in s.splitlines():
                if line.strip():
                    self.msgs.append(json.loads(line))
            self.cv.notify_all()
        return len(s)

    def flush(self):
        pass

    def wait(self, kind, timeout=10, **match):
        end = time.monotonic() + timeout
        with self.cv:
            while True:
                for m in self.msgs:
                    if m["type"] == kind and all(m.get(k) == v for k, v in match.items()):
                        return m
                left = end - time.monotonic()
                assert left > 0, f"no {kind} {match}; got {[(m['type'], m.get('message')) for m in self.msgs]}"
                self.cv.wait(left)

    def types(self):
        return [m["type"] for m in self.msgs]


def host(tmp_path, script, **kw):
    out = Pipe()
    h = Host(out=out, state_dir=str(tmp_path / "state"), make_provider=lambda msg: Fake(script, **kw))
    return h, out


def start(h, tmp_path, task="t", **extra):
    h.handle({"type": "start", "task": task, "provider": "fake", "cwd": str(tmp_path), "toolsets": "",
              "no_macros": True, **extra})


def test_ready_and_demo_run(tmp_path):
    out = Pipe()
    h = Host(out=out, state_dir=str(tmp_path / "state"))
    import queue

    lines: queue.Queue = queue.Queue()
    lines.put('{"type":"start","provider":"demo","pace":0}\n')
    t = threading.Thread(target=h.serve, args=(iter(lines.get, None),), daemon=True)
    t.start()
    ready = out.wait("ready")
    ids = {p["id"]: p for p in ready["providers"]}
    assert ids["demo"]["ready"] and "anthropic" in ids and "ollama" in ids
    fin = out.wait("finish")
    assert fin["status"] == "done" and fin["usage"]["output"] > 0
    out.wait("idle")
    lines.put(None)  # EOF: the app went away
    t.join(5)
    assert not t.is_alive()
    runs = h.runs()
    assert runs and runs[0]["status"] == "done" and runs[0]["raw_obs"] > runs[0]["sent_obs"]


def test_risky_command_waits_for_approval(tmp_path):
    h, out = host(tmp_path, ["$ sudo true\n$ echo after", "done ok"])
    start(h, tmp_path, allow_code=True)
    req = out.wait("approval")
    assert req["command"].startswith("sudo") and req["reason"] == "risky"
    h.handle({"type": "approve", "id": req["id"], "allow": False})
    out.wait("approval_done", allow=False)
    res = out.wait("result", index=1)
    assert not res["ok"] and "denied" in res["text"]
    out.wait("idle")


def test_confirm_mode_gates_every_change(tmp_path):
    h, out = host(tmp_path, ["ls .\nwrite a.txt <<E\nhi\nE", "done ok"])
    start(h, tmp_path, mode="confirm")
    req = out.wait("approval")
    assert req["reason"] == "confirm" and req["command"].startswith("write a.txt")  # `ls` (observe) ran freely
    h.handle({"type": "approve", "id": req["id"], "allow": True})
    out.wait("finish", status="done")
    assert (tmp_path / "a.txt").read_text() == "hi\n"


def test_ask_round_trip(tmp_path):
    seen = []

    def script(msgs):
        seen.append(msgs[-1].text)
        return "ask which file?" if len(seen) == 1 else "done got it"

    out = Pipe()
    h = Host(out=out, state_dir=str(tmp_path / "state"), make_provider=lambda m: Fake(script))
    start(h, tmp_path)
    assert out.wait("ask")["question"] == "which file?"
    h.handle({"type": "answer", "text": "notes.md"})
    out.wait("finish", status="done")
    assert "[user] notes.md" in seen[-1]


def test_stop_cancels_mid_stream(tmp_path):
    h, out = host(tmp_path, ["$ sleep 0.2\n" * 40 + "done never"], chunk=4, delay=0.01)
    start(h, tmp_path, allow_code=True)
    out.wait("action")
    h.handle({"type": "stop"})
    fin = out.wait("finish", timeout=8)
    assert fin["status"] == "interrupted"
    out.wait("idle")
    assert len([m for m in out.msgs if m["type"] == "result"]) < 5


def test_busy_and_bad_input(tmp_path):
    h, out = host(tmp_path, ["$ sleep 0.5", "done"])
    start(h, tmp_path, allow_code=True)
    start(h, tmp_path)
    assert "already running" in out.wait("error")["message"]
    h.handle({"type": "nope"})
    assert any("unknown message" in m.get("message", "") for m in out.msgs if m["type"] == "error")
    out.wait("idle")


def test_tool_signals_reach_the_app(tmp_path):
    """Tools report what they touch (e.g. an AX element's frame) as `target` events for the overlay."""
    from infinite.tools import Context

    got = []
    ctx = Context(on_event=lambda k, d: got.append((k, d)))
    ctx.signal("target", kind="ax", verb="press", x=1.0, y=2.0, w=3.0, h=4.0, label="7")
    assert got == [("target", {"kind": "ax", "verb": "press", "x": 1.0, "y": 2.0, "w": 3.0, "h": 4.0, "label": "7"})]
    Context().signal("target", kind="point")  # no listener: no-op

    h, out = host(tmp_path, ["done"])
    h.start({"type": "start", "task": "t", "provider": "fake", "cwd": str(tmp_path), "toolsets": ""})
    h.agent.registry.ctx.signal("target", kind="point", verb="click", x=5, y=6, w=0, h=0, label="5,6")
    assert out.wait("target")["verb"] == "click"
    out.wait("idle")


def test_prepare_reuses_registry_and_injects_glance(tmp_path, monkeypatch):
    """Typing → prepare builds the run (registry + frontmost-app glance) ahead of Enter."""
    from infinite.tools import ax_macos

    calls = []

    def fake_glance(ctx, pid, deep=True, budget=900):
        calls.append(pid)
        ax_macos._state(ctx).last["Notes"] = "app Notes\n#3 textarea"  # seeded snapshot
        return {"app": "Notes", "header": "Frontmost app when invoked: Notes", "detail": "ax tree (ids valid):\n#3 textarea"}

    monkeypatch.setattr(ax_macos, "glance", fake_glance)
    seen = []

    def script(msgs):
        seen.append(msgs[0].text)
        return "done ok"

    out = Pipe()
    h = Host(out=out, state_dir=str(tmp_path / "s"), make_provider=lambda m: Fake(script))
    h._glance = lambda reg, pid: fake_glance(reg.ctx, pid) if pid else None  # AX may be unavailable in CI
    base = {"provider": "fake", "cwd": str(tmp_path), "toolsets": "", "context_pid": 42, "no_macros": True}
    h.prepare(dict(base, type="prepare"))
    assert out.wait("prewarmed")["ok"] and h.prepared
    prepared_reg = h.prepared["reg"]
    h.start(dict(base, type="start", task="summarize this note"))
    ctx_ev = out.wait("context")
    assert ctx_ev["prepared"] and ctx_ev["detail"] and calls == [42, 42]
    out.wait("finish")
    assert h.agent.registry is prepared_reg
    assert "Frontmost app when invoked: Notes" in seen[0] and "#3 textarea" in seen[0]

    # A task that doesn't point at the screen gets the one-line header only, and the seeded
    # snapshot is dropped so the model's first `ax tree` is complete rather than a diff.
    out.wait("idle")
    h.prepare(dict(base, type="prepare"))
    out.cv.acquire(); out.msgs.clear(); out.cv.release()
    h.start(dict(base, type="start", task="find big files in Downloads"))
    ev = out.wait("context")
    assert not ev["detail"]
    out.wait("finish")
    assert "#3 textarea" not in seen[-1] and "Notes" in seen[-1]
    assert "Notes" not in ax_macos._state(h.agent.registry.ctx).last
    out.wait("idle")


def test_ready_is_fast_and_permissions_follow(tmp_path):
    import queue

    out = Pipe()
    h = Host(out=out, state_dir=str(tmp_path / "s"))
    lines: queue.Queue = queue.Queue()
    t = threading.Thread(target=h.serve, args=(iter(lines.get, None),), daemon=True)
    t0 = time.monotonic()
    t.start()
    ready = out.wait("ready")
    assert "permissions" not in ready and time.monotonic() - t0 < 0.15
    out.wait("permissions")
    lines.put(None)
    t.join(5)


def test_prewarm_is_throttled_and_env_updates(tmp_path, monkeypatch):
    warms = []

    class Warm(Fake):
        def prewarm(self, system):
            warms.append(system)
            return None

    prov = Warm(["done"])
    out = Pipe()
    h = Host(out=out, state_dir=str(tmp_path / "s"), make_provider=lambda m: prov)
    msg = {"type": "prepare", "provider": "anthropic", "cwd": str(tmp_path), "toolsets": ""}
    h.prepare(msg)
    h.prepare(msg)
    assert not warms
    h.prepare({**msg, "provider": "ollama"})
    from infinite import prompts
    assert warms == [prompts.system(h.prepared["reg"].prompt_docs())]
    monkeypatch.delenv("INFINITE_TEST_API_KEY", raising=False)
    h.handle({"type": "env", "vars": {"INFINITE_TEST_API_KEY": "x", "HOME": "/nope"}})
    import os
    assert os.environ["INFINITE_TEST_API_KEY"] == "x" and os.environ["HOME"] != "/nope"
    monkeypatch.delenv("INFINITE_TEST_API_KEY")


def test_live_glance_on_this_mac(tmp_path):
    """Real AX read of the frontmost app (skipped without Accessibility)."""
    import sys

    import pytest

    if sys.platform != "darwin":
        pytest.skip("macOS only")
    import ApplicationServices as AS
    from AppKit import NSWorkspace

    if not AS.AXIsProcessTrusted():
        pytest.skip("no Accessibility permission")
    from infinite.tools import Context, ax_macos

    app = next(a for a in NSWorkspace.sharedWorkspace().runningApplications()
               if a.bundleIdentifier() == "com.apple.finder")
    ctx = Context()
    t0 = time.monotonic()
    g = ax_macos.glance(ctx, app.processIdentifier(), deep=True)
    assert g and g["header"].startswith("Frontmost app when invoked:") and time.monotonic() - t0 < 3


def test_limits_and_account_binding(tmp_path):
    h, out = host(tmp_path, ["done first", "done wrong"])
    start(h, tmp_path, api_key="one")
    h.worker.join(2)
    start(h, tmp_path, follow_up=True, max_tokens=1, api_key="one", mode="confirm")
    h.worker.join(2)
    assert h.agent.limits.max_tokens == 1 and h.session_reg.ctx.confirm
    assert [m["status"] for m in out.msgs if m["type"] == "finish"] == ["done", "limit"]
    start(h, tmp_path, follow_up=True, api_key="two")
    assert "new session" in out.wait("error")["message"]
    h.end_session()


def test_policy_change_between_prepare_and_start(tmp_path):
    h, out = host(tmp_path, ["done should not run"])
    h.prepare({"cwd": str(tmp_path), "toolsets":"", "provider":"fake"})
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    (state / "policy.toml").write_text("[limits]\nmax_tokens = 1\n")
    start(h, tmp_path)
    h.worker.join(2)
    assert out.wait("finish")["status"] == "limit"


def test_default_host_cannot_reuse_privileged_preparation(tmp_path):
    h, out = host(tmp_path, ["$ echo unwanted", "done bypass"])
    h.prepare(dict(cwd=str(tmp_path), provider="fake", allow_code=True, allow_pointer=True))
    start(h, tmp_path)
    out.wait("finish", status="denied")
    out.wait("idle")
    assert not h.session_reg.ctx.allow_pointer and not h.session_reg.ctx.allow_code
    start(h, tmp_path, follow_up=True, allow_code=True)
    assert "changed" in out.wait("error")["message"]


def test_parked_session_keeps_native_work_and_waits_for_desktop(tmp_path):
    h, out = host(tmp_path, ["ls .\n$ echo desktop", "done ready"])
    h.handle({"type": "desktop", "available": False})
    start(h, tmp_path, allow_code=True)
    out.wait("result", index=1, ok=True)
    out.wait("desktop_wait", operation="sh")
    assert h.busy and not h.session_reg.ctx.state.get("shell")
    h.handle({"type": "desktop", "available": True})
    out.wait("finish", status="done")
    out.wait("idle")
    h.end_session()


def test_stop_while_parked_cannot_run_waiting_action(tmp_path):
    h, out = host(tmp_path, ["$ echo wrong > side_effect"])
    h.handle({"type": "desktop", "available": False})
    start(h, tmp_path, allow_code=True)
    out.wait("desktop_wait", operation="sh")
    h.handle({"type": "stop"})
    out.wait("finish", status="interrupted")
    out.wait("idle")
    assert not (tmp_path / "side_effect").exists()


def test_chrome_approval_bound_to_active_desktop(tmp_path, monkeypatch):
    from infinite.tools import chrome, script

    monkeypatch.setattr(script, "_check", lambda: None)
    monkeypatch.setattr(script, "app_path", lambda _: "/mock/Chrome.app")
    opens = []
    monkeypatch.setattr(chrome, "_navigate", lambda _: opens.append(1) or "https://www.linkedin.com/in/test/")
    for revoke in (True, False):
        h, out = host(tmp_path, [])
        h.handle({"type": "desktop", "available": False})
        start(h, tmp_path, task="Open Chrome and find my LinkedIn.", mode="confirm",
              allow_code=False, allow_pointer=False)
        out.wait("start", provider="native")
        out.wait("desktop_wait", operation="chrome open")
        assert "approval" not in out.types() and not opens
        h.handle({"type": "desktop", "available": True})
        req = out.wait("approval", reason="foreground", command=chrome.COMMAND)
        assert not opens
        if revoke:
            h.handle({"type": "desktop", "available": False})
        h.handle({"type": "approve", "id": req["id"], "allow": True})
        out.wait("finish", status="denied" if revoke else "done", steps=0)
        out.wait("idle")
        assert len(opens) == int(not revoke) and "step" not in out.types()
        h.end_session()


def test_hands_off_navigation_is_explicit_and_scoped_to_each_turn(tmp_path, monkeypatch):
    from infinite.tools import chrome, script

    opens = []
    monkeypatch.setattr(script, "_check", lambda: None)
    monkeypatch.setattr(script, "app_path", lambda _: "/mock/Chrome.app")
    monkeypatch.setattr(chrome, "_navigate", lambda _: opens.append(1) or "https://www.linkedin.com/in/test/")
    h, out = host(tmp_path, [])
    params = dict(task="Open Chrome and find my LinkedIn.", mode="confirm", allow_code=False, allow_pointer=False)
    h.handle({"type": "desktop", "available": False})
    start(h, tmp_path, **params, hands_off_navigation=True)
    out.wait("desktop_wait", operation="chrome open")
    assert not opens
    h.handle({"type": "desktop", "available": True})
    out.wait("finish", status="done", steps=0)
    out.wait("idle")
    assert opens == [1] and "approval" not in out.types()
    start(h, tmp_path, **params, follow_up=True)
    review = out.wait("approval", reason="foreground")
    assert opens == [1]
    h.handle({"type": "approve", "id": review["id"], "allow": False})
    out.wait("finish", status="denied")
    h.end_session()
