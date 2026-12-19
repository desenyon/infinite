"""Local host interleavings. No desktop, account or network access."""
import io
import threading
from types import SimpleNamespace

import pytest

from infinite.host import Host
from infinite.providers import Native
from infinite.providers.fake import Fake
from test_host import Pipe, start


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv("INFINITE_HOME", str(tmp_path))
    monkeypatch.delenv("INFINITE_POLICY", raising=False)
    h = Host(out=Pipe(), state_dir=str(tmp_path), make_provider=lambda _: Fake(["done ok"]))
    monkeypatch.setattr(h, "_probe_local", lambda: None)
    monkeypatch.setattr(h, "_warm_up", lambda: None)
    monkeypatch.setattr(h, "providers", lambda: [])
    yield h
    h.handle({"type": "stop"})
    if h.worker:
        h.worker.join(2)
    h.end_session()


@pytest.mark.parametrize("allow", ["false", 1, True, False])
def test_first_decision_needs_explicit_bool_and_integer_id(host, allow):
    # Use synchronous responses before _approve starts waiting, so a duplicate
    # will deterministically override the first decision if not protected.
    def respond(kind, **data):
        if kind == "approval":
            for invalid in (True, str(data["id"]), data["id"] + 1):
                host.handle(dict(type="approve", id=invalid, allow=True))
            host.handle(dict(type="approve", id=data["id"], allow=allow))
            host.handle(dict(type="approve", id=data["id"], allow=not (allow is True)))
    host.send = respond
    assert host._approve("test") == (allow is True)
    assert not host.waits


def test_answer_only_during_outstanding_question(host):
    host.handle(dict(type="answer", text="unsolicited"))
    host._agent_event("ask", {"question": "source?"})
    for reply in (42, "first", "overwritten"):
        host.handle(dict(type="answer", text=reply))
    assert host._ask("source?") == "first"
    host.handle(dict(type="answer", text="late"))
    assert host.answer is None


@pytest.mark.parametrize("reason", ["foreground", "capture", "pointer", "object"])
def test_park_and_return_revokes_interactive_approval_only(host, reason):
    def switch(kind, **data):
        if kind == "approval":
            host.handle(dict(type="desktop", available=False))
            host.handle(dict(type="desktop", available=True))
            host.handle(dict(type="approve", id=data["id"], allow=True))
    host.send = switch
    assert host._approve("test", reason) == (reason == "object")


def test_cancellation_wins_over_interleaved_approval(host):
    host.agent = SimpleNamespace(cancel=threading.Event(), session=None)

    def stop(kind, **data):
        if kind == "approval":
            host.handle(dict(type="approve", id=data["id"], allow=True))
            host.handle(dict(type="stop"))
    host.send = stop
    assert not host._approve("test")


def test_reset_while_busy_reports_actual_session(host, tmp_path):
    host.make_provider = lambda _: Fake(["ask Which file?"])
    start(host, tmp_path)
    host.out.wait("ask")
    host.handle(dict(type="reset"))
    assert host.out.wait("session")["active"]
    host.handle(dict(type="stop"))
    host.out.wait("idle")
    host.handle(dict(type="reset"))
    assert host.agent is None and host.session_reg is None
    start(host, tmp_path, follow_up=True)
    assert "new session" in host.out.wait("error")["message"]
    assert host.out.types().count("start") == 1


def test_zero_steps_makes_no_provider_calls(host, tmp_path):
    start(host, tmp_path, max_steps=0)
    host.out.wait("idle")
    assert not host.agent.provider.calls
    assert host.out.wait("finish")["status"] == "max_steps"


def test_native_follow_up_preserves_escalation_and_is_atomic(host, tmp_path):
    failed = True

    def make(msg):
        if msg.get("provider") == "native":
            return Native()
        if failed and msg.get("model") == "strong":
            raise ValueError("model unavailable")
        return Fake(["done ok"])

    host.make_provider = make
    start(host, tmp_path, task="List files.", cascade="strong", escalate_after=5)
    host.out.wait("idle")
    start(host, tmp_path, follow_up=True)
    host.out.wait("error")
    assert host.agent.base_provider.name == "native"
    failed = False
    start(host, tmp_path, follow_up=True)
    host.out.wait("idle", turn=2)
    assert host.agent.cascade.after == 5


def test_prepare_burst_keeps_only_latest_and_discards_ax(host, tmp_path):
    seen = []
    entered, resume = threading.Event(), threading.Event()

    def glance(reg, pid):
        seen.append(pid)
        if pid == 1:
            entered.set()
            assert resume.wait(3)
        reg.ctx.state["ax"] = "private"
        return {"app": str(pid), "detail": "private"}

    host._glance = glance
    for pid in range(1, 51):
        host.handle(dict(type="prepare", toolsets="", cwd=str(tmp_path), provider="fake", context_pid=pid))
        if pid == 1:
            assert entered.wait(2)
    resume.set()
    host.out.wait("prewarmed", app="50")
    assert seen == [1, 50]
    assert "glance" not in host.prepared and "ax" not in host.prepared["reg"].ctx.state


@pytest.mark.parametrize("cause", ["stop", "reset", "desktop", "start"])
def test_late_preparation_cannot_replace_registry(host, tmp_path, cause):
    entered, resume, closed = threading.Event(), threading.Event(), threading.Event()

    def glance(reg, pid):
        reg.close = closed.set
        entered.set()
        assert resume.wait(3)

    host._glance = glance
    host.handle(dict(type="prepare", provider="fake", cwd=str(tmp_path), toolsets="", context_pid=42))
    assert entered.wait(2)
    try:
        if cause == "start":
            start(host, tmp_path, task="List files.")
            host.out.wait("idle", timeout=2)
        else:
            host.handle(dict(type=cause, available=False))
    finally:
        resume.set()
    assert closed.wait(2)
    assert host.prepared is None and "prewarmed" not in host.out.types()


def test_unmodified_env_preserves_pool_and_prewarm(host, tmp_path):
    msg = dict(provider="fake", cwd=str(tmp_path), toolsets="")
    host.prepare(msg)
    reg = host.prepared["reg"]
    host.provider_cache["dummy"] = True
    host.handle(dict(type="env", vars={"INFINITE_HOME": str(tmp_path)}))
    assert host.provider_cache and host.prepared["reg"] is reg
    host.handle(dict(type="env", vars={"INFINITE_HOME": str(tmp_path / "other")}))
    assert not host.provider_cache and host.prepared is None


def test_non_objects_do_not_crash_host(host):
    host.serve(io.StringIO('null\n[]\n2\n{"type":"ping"}\n'))
    assert host.out.types().count("error") == 3
    assert "pong" in host.out.types()


def test_broken_input_releases_wait_and_registry(host, tmp_path):
    host.make_provider = lambda _: Fake(["ask Which file?"])

    def broken_input():
        start(host, tmp_path)
        host.out.wait("ask")
        yield ""
        raise OSError("disconnected")

    with pytest.raises(OSError):
        host.serve(broken_input())
    assert host.closed and not host.busy and not host.asking and host.session_reg is None


def test_history_reads_edges_only_and_tolerates_a_partial_tail(host, tmp_path, monkeypatch):
    import json

    runs = tmp_path / "runs"
    runs.mkdir()
    head = '{"type":"start","task":"fixture"}\n'
    large = "🐈" * 3000
    tail = json.dumps({"type": "end", "answer": large, "status": "done", "usage": {"input": 42}},
                      ensure_ascii=False) + "\n"
    (runs / "a.jsonl").write_text(head + '{"type":"result"}\n' * 1000 + tail)
    (runs / "b.jsonl").write_text(head + '{"type":"ste')
    (runs / "c.jsonl").write_text("[]\n")
    loads = json.loads
    sizes = []

    def read(data):
        sizes.append(len(data))
        return loads(data)

    monkeypatch.setattr(json, "loads", read)
    assert host.runs(0) == [] and not sizes
    rows = host.runs(3)
    assert [r["status"] for r in rows] == ["running", "done"]
    assert rows[1]["answer"] == large and rows[1]["prompt"] == 42
    assert len(sizes) == 5


def test_unprepared_native_start_skips_redundant_identity_read(host, tmp_path):
    check = host._identity
    checks = []

    def capture(msg):
        checks.append(msg)
        return check(msg)
    host._identity = capture
    start(host, tmp_path, task="List files.")
    host.out.wait("idle")
    assert len(checks) == 1
