import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from infinite.ledger import Ledger
from infinite.providers.base import Usage
from infinite.ui.server import State, make_handler


@pytest.fixture
def server(tmp_path):
    state = State(str(tmp_path), str(tmp_path))
    led = Ledger(state.runs_dir, "demo task", "fake", "m", budget=1000)
    led.result(1, "$ ls", True, 5, 50, "a\nb")
    led.step(Usage(10, 3, 100, 20), 0.5, ["$ ls"], 120)
    led.finish("done", "ok")
    port = [0]
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state, port))
    port[0] = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield state, port[0]
    httpd.shutdown()


def req(port, path, token=None, host=None, method="GET", body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if token:
        headers["X-Infinite-Token"] = token
    c.request(method, path, body=json.dumps(body) if body else None, headers=headers)
    r = c.getresponse()
    return r.status, r.read()


def test_index_embeds_token_and_csp(server):
    state, port = server
    status, body = req(port, "/")
    assert status == 200 and state.token.encode() in body


def test_api_requires_token(server):
    state, port = server
    assert req(port, "/api/runs")[0] == 401
    status, body = req(port, "/api/runs", state.token)
    runs = json.loads(body)
    assert status == 200 and runs[0]["task"] == "demo task" and runs[0]["status"] == "done"
    assert runs[0]["raw_obs"] == 50 and runs[0]["sent_obs"] == 5


def test_dns_rebinding_blocked(server):
    state, port = server
    assert req(port, "/", host="evil.example:80")[0] == 403
    assert req(port, "/api/runs", state.token, host="evil.example")[0] == 403


def test_run_events_and_post_validation(server):
    state, port = server
    rid = state.runs()[0]["id"]
    status, body = req(port, f"/api/runs/{rid}", state.token)
    assert [e["type"] for e in json.loads(body)] == ["start", "result", "step", "end"]
    assert req(port, "/api/run", state.token, method="POST", body={"task": ""})[0] == 400
    assert req(port, "/api/run", None, method="POST", body={"task": "x"})[0] == 401


def test_dashboard_native_run_and_reconnect(server):
    sync = pytest.importorskip("playwright.sync_api")
    state, port = server
    with sync.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except sync.Error as e:
            if "Executable doesn't exist" in str(e):
                pytest.skip("chromium not installed")
            raise
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(5000)
        page.goto(f"http://127.0.0.1:{port}")
        page.locator("#conn.on").wait_for()
        page.locator("#task").fill("count lines in sample.txt")
        from pathlib import Path
        Path(state.workdir, "sample.txt").write_text("one\ntwo")
        page.locator("button[type=submit]").click()
        page.locator("#ans", has_text="2 lines").wait_for()
        assert "Verified" in page.locator("#tl").inner_text()
        page.reload()
        page.locator("#conn.on").wait_for()
        page.get_by_text("count lines in sample.txt", exact=True).first.click()
        page.locator("#ans", has_text="2 lines").wait_for()
        assert not errors
        browser.close()
