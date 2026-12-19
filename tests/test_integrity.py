"""Approval, stream integrity and post-dispatch failure regressions."""
import contextlib
import sys
import threading
from unittest.mock import Mock

import httpx
import pytest

from infinite import cli, dsl, providers
from infinite.agent import Agent
from infinite.providers.base import stream_sse, ProviderError
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets, web, objects, screen, ax_macos


def test_stop_prevents_retry():
    calls = []
    stop = threading.Event()

    def handler(req):
        calls.append(req)
        stop.set()
        return httpx.Response(503, headers={"Retry-After": "0.001"}) if len(calls) == 1 else httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        list(stream_sse(client, "https://example.com", {}, {}, stop))
    assert len(calls) == 1


def test_stream_integrity():
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, content=(
            b'data: {"delta": "write file <<E\\n"}\n\ndata: bad\n\ndata: {"delta": "E"}\n\n')))) as client:
        with pytest.raises(ProviderError):
            list(stream_sse(client, "https://example.com", {}, {}))
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, content=(
            b'event: delta\ndata: {"delta":\ndata: "x"}\n\n')))) as client:
        assert list(stream_sse(client, "https://example.com", {}, {})) == [("delta", {"delta":"x"})]


def test_ambiguous_browser_submit_stops_run(tmp_path, monkeypatch):
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    reg.loaded.add("web")
    page = Mock()
    monkeypatch.setattr(web, "_b", lambda *_: page)
    monkeypatch.setattr(web, "_snap", Mock(side_effect=RuntimeError("page closed")))
    submit = Mock()
    monkeypatch.setattr(web, "locate", lambda *_: submit)
    f = Fake(["web click button Save", "web click button Save", "done ok"])
    result = Agent(f, reg, state_dir=str(tmp_path)).run("save")
    assert result.status == "uncertain" and submit.click.call_count == len(f.calls) == 1


def test_ambiguous_ax_press(monkeypatch):
    framework = Mock()
    framework.AXUIElementPerformAction.return_value = -25204
    monkeypatch.setitem(sys.modules, "ApplicationServices", framework)
    monkeypatch.setattr(ax_macos, "_target", lambda *_: ("el", "key", "app"))
    result = ax_macos._press(dsl.Action("press", ["#1"]), Context())
    assert framework.AXUIElementPerformAction.call_count == 1 and result.uncertain


def test_raw_ocr_duplicates(monkeypatch):
    monkeypatch.setattr(screen, "capture", lambda _: contextlib.nullcontext("mock"))
    monkeypatch.setattr(screen, "_dims", lambda _: (1000, 1000))
    rows = [(0.03, 0.02, 0, 0, "Save")] + [
        (0.22, i / 1000, 0, 0, "file content line " + str(i)) for i in range(900)]
    rows.insert(440, (0.9, 0.444, 0, 0, "Save"))
    monkeypatch.setattr(screen, "ocr", lambda _: rows)
    ctx = Context()
    ctx.fit = lambda *_: ("30,20 Save", 10000)
    with pytest.raises(screen.UsageError):
        screen._observed_point(ctx, ("App", 1, 2, (0, 0, 1000, 1000)), "Save")


def test_calendar_approval_details(tmp_path, monkeypatch):
    reviews = []
    row = dict(id="uid", parent="work", name="Meeting", start="2027-01-01T14:00:00", duration=1800000)
    monkeypatch.setattr(objects, "app_rows", lambda *_: [row.copy()])
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path), review=lambda text, reason: reviews.append(text)))
    for a in dsl.parse("objects events 2027-01-01\nobject @1 move 2027-01-02", reg.commands()).actions:
        reg.execute(a)
    assert all(s in reviews[0] for s in ("@1","2027-01-01T14:00", "2027-01-02T14:00", "14:30"))


def test_first_native_turn_preserves_follow_provider(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "test.txt").write_text("OK")
    fake = Fake(["done follow up"])
    make = providers.make
    monkeypatch.setattr(providers, "make", lambda name, *a, **kw: make("native") if name == "native" else fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    replies = iter(["free form", ""])
    monkeypatch.setattr(cli._Hooks, "prompt", lambda *_: next(replies))
    with pytest.raises(SystemExit) as finished:
        cli.main(["run","--follow","--plain","-p","openai","count lines in test.txt"])
    assert finished.value.code == 0 and len(fake.calls) == 1


def test_denied_action_stops_model_from_falling_back(tmp_path):
    f = Fake(["write a <<E\nhello\nE", "done saved"])
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path), confirm=True, review=lambda *_: False))
    result = Agent(f, reg, state_dir=str(tmp_path)).run("save the file")
    assert result.status == "denied" and len(f.calls) == 1


def test_session_handles_exhausted_on_reset(tmp_path):
    (tmp_path / "a").write_text("one")
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    agent = Agent(Fake([]), reg, state_dir=str(tmp_path))
    assert "@1" in agent.run("list files").answer
    assert agent.run("object @1 lines").status == "error"


def test_calendar_partial_move_requires_inspection(tmp_path, monkeypatch):
    row = dict(id="uid", parent="work", name="Meeting", start="2027-01-01T14:00:00", duration=1800000)
    def backend(kind, query, target=None, verb=None, value=None):
        if verb == "move":
            row["duration"] += 1000
            raise TimeoutError("no reply")
        return [row.copy()]
    monkeypatch.setattr(objects, "app_rows", backend)
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path), review=lambda *_: True))
    agent = Agent(Fake([]), reg, state_dir=str(tmp_path))
    agent.run("events 2027-01-01")
    assert agent.run("object @1 move 2027-01-02", follow_up=True).status == "uncertain"
