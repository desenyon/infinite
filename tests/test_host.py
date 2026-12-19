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
                assert left > 0, f"no {kind} {match}; got {[m['type'] for m in self.msgs]}"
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
    start(h, tmp_path)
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
    start(h, tmp_path)
    out.wait("action")
    h.handle({"type": "stop"})
    fin = out.wait("finish", timeout=8)
    assert fin["status"] == "interrupted"
    out.wait("idle")
    assert len([m for m in out.msgs if m["type"] == "result"]) < 5


def test_busy_and_bad_input(tmp_path):
    h, out = host(tmp_path, ["$ sleep 0.5", "done"])
    start(h, tmp_path)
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
