"""Local-only plan protocol regressions. No auth files or external services."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate

import httpx
import pytest

from infinite import tokens
from infinite.providers.base import Msg, ProviderError, ProviderHTTPError, Usage, retry_after
from infinite.providers.chatgpt import ChatGPT
from infinite.tools import Image


def plan(handler, model="p", token=lambda force: {"access": "fake"}):
    return ChatGPT(model, token=token, client=httpx.Client(transport=httpx.MockTransport(handler),
                                                          follow_redirects=True))


def events(*payloads):
    return httpx.Response(200, content="".join(f"data: {json.dumps(row)}\n\n" for row in payloads))


def delta(text="done ok", **kwargs):
    return {"type": "response.output_text.delta", "delta": text, **kwargs}


def terminal(**kwargs):
    return {"type": "response.completed", "response": kwargs}


def answer(text="done ok", **kwargs):
    return {"type": "message", "content": [{"type": "output_text", "text": text}], **kwargs}


def test_catalog_shares_pending_work_and_keeps_private_copies():
    calls = []
    entered, finish = threading.Event(), threading.Event()

    def handler(req):
        calls.append(req.method)
        if req.method == "GET":
            assert req.extensions["timeout"]["read"] <= 15
            entered.set()
            assert finish.wait(2)
            return httpx.Response(200, json={"models": [
                None, {"visibility": "hide", "slug": "old"}, {"visibility": "list", "slug": 9},
                {"visibility": "list", "slug": "p", "display_name": "Plan"},
                {"visibility": "list", "slug": "p", "display_name": "Dup"},
                {"visibility": "list", "slug": "second", "display_name": True}]})
        assert json.loads(req.content)["model"] == "p"
        return events(delta(), terminal())

    p = plan(handler, "auto")
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(p.choices)
        assert entered.wait(1)
        second = pool.submit(p.complete, "", [])
        finish.set()
        assert first.result() == [{"id": "p", "label": "Plan"}, {"id": "second", "label": "second"}]
        assert second.result().text == "done ok"
    first.result()[0]["id"] = "changed"
    assert p.models() == ["p", "second"]
    assert calls == ["GET", "POST"]
    p._expires = 0
    assert p.models() == ["p", "second"] and calls[-1] == "GET"


@pytest.mark.parametrize("data", [b"x", b"{}", b'{"models":null}', b"[]"])
def test_bad_catalog_never_posts(data):
    calls = []

    def handler(req):
        calls.append(req.method)
        return httpx.Response(200, content=data)

    with pytest.raises(ProviderError, match="catalog"):
        plan(handler, "auto").complete("", [])
    assert calls == ["GET"]


@pytest.mark.parametrize("when", ["initial", "metadata", "token", "rejected"])
def test_cancel_skips_pending_network_and_refresh(when):
    stop = threading.Event()
    requests, tokens_used = [], []

    def token(force):
        tokens_used.append(force)
        if when == "token":
            stop.set()
        return {"access": "fake"}

    def handler(req):
        requests.append(req.method)
        stop.set()
        return httpx.Response(401)

    if when == "initial":
        stop.set()
    p = plan(handler, "auto" if when in ("metadata", "initial") else "p", token)
    out = list(p.stream("", [], abort=stop))
    assert out[-1].stop == "aborted"
    assert tokens_used == ([] if when == "initial" else [False])
    assert requests == {"rejected": ["POST"], "metadata": ["GET"]}.get(when, [])


def test_text_cannot_trigger_reauthentication():
    calls = []

    def handler(req):
        calls.append(req)
        return events({"type": "error", "message": "HTTP 401 fake secret"})

    with pytest.raises(ProviderError) as error:
        plan(handler).complete("", [])
    assert len(calls) == 1 and "fake secret" not in str(error.value)


def test_refresh_only_once():
    forced = []
    p = plan(lambda req: httpx.Response(401, text="fake secret"),
             token=lambda force: forced.append(force) or {"access": "fake"})
    with pytest.raises(ProviderHTTPError) as error:
        p.complete("", [])
    assert forced == [False, True]
    assert error.value.status == 401 and "fake secret" not in str(error.value)


@pytest.mark.parametrize("model", ["p", "auto"])
def test_plan_refuses_redirect_even_with_injected_redirecting_client(model):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(307, headers={"location": "https://other.invalid/"})

    with pytest.raises(ProviderHTTPError) as error:
        plan(handler, model).complete("", [])
    assert error.value.status == 307 and len(calls) == 1


@pytest.mark.parametrize("access", [None, "", "fake\nvalue", "fake value", 3])
def test_invalid_grant_not_transmitted_or_echoed(access):
    with pytest.raises(ProviderError, match="Reconnect") as error:
        plan(lambda req: pytest.fail("sent request"), token=lambda force: {"access": access}).complete("", [])
    assert "fake" not in str(error.value)


def test_retry_after_hint_without_replaying_plan(monkeypatch):
    monkeypatch.setattr("time.time", lambda: 100000)
    assert retry_after(formatdate(100012, usegmt=True), 2) == 12
    assert retry_after("0.1", 2) == 0.1
    for invalid in ("n/a", "-1", "inf", "NaN", "", None):
        assert retry_after(invalid, 2) == 2
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(429, headers={"Retry-After": "12"}, text="fake secret")

    with pytest.raises(ProviderHTTPError, match="retry in 12s") as err:
        plan(handler).complete("", [])
    assert len(calls) == 1 and "fake secret" not in str(err.value)


@pytest.mark.parametrize("parts", [
    [delta(sequence_number=2), delta(sequence_number=2)],
    [delta(sequence_number=3), delta(sequence_number=2)],
    [delta(4)],
    [{"type": "response.output_item.added", "output_index": 1, "item": answer(id="one")},
     delta(output_index=1, item_id="two")],
    [delta(output_index=1),
     {"type": "response.output_item.done", "output_index": 1, "item": answer(phase="commentary")}],
])
def test_reject_mixed_and_replayed_fragments(parts):
    with pytest.raises(ProviderError):
        plan(lambda req: events(*parts, terminal())).complete("", [])


@pytest.mark.parametrize("response", [
    terminal(status="incomplete"), terminal(error={"message": "failed"}),
    terminal(incomplete_details={"reason": "length"}), terminal(output=[]),
    terminal(output=[answer("done different")]), terminal(output=[answer(), answer()]),
    terminal(output=[answer(phase="commentary")]), terminal(output=[answer(status="incomplete")]),
    terminal(output=[{"type": "message", "content": [{"type": "refusal"}]}]),
])
def test_bad_final_snapshot_cannot_commit(response):
    with pytest.raises(ProviderError):
        plan(lambda req: events(delta(), response)).complete("", [])


def test_final_snapshot_ignores_non_answer_messages():
    response = terminal(output=[{"type": "reasoning"}, answer("working", phase="commentary"),
                                answer(phase="final_answer")])
    out = plan(lambda req: events(delta("done "), delta("ok"), response)).complete("", [])
    assert out.text == "done ok"


@pytest.mark.parametrize("cached", [-1, 101, True, "10"])
def test_malformed_cache_never_inflates_prompt(cached):
    response = terminal(usage={"input_tokens": 100, "output_tokens": 12,
                               "input_tokens_details": {"cached_tokens": cached}})
    out = plan(lambda req: events(delta(), response)).complete("", [])
    assert out.usage == Usage(100, 12, estimated=True)


def test_partial_usage_reports_images_without_losing_known_tokens():
    msgs = [Msg("user", "question", [Image("fake", "image/png", 512, 512)])]
    response = terminal(usage={"output_tokens": 12})
    out = plan(lambda req: events(delta(), response)).complete("system", msgs)
    expected = tokens.count("system") + tokens.count("question") + tokens.image_tokens(512, 512, "openai")
    assert out.usage == Usage(expected, 12, estimated=True)


def test_close_stream_before_yielding_completion(monkeypatch):
    from infinite.providers import chatgpt
    closed = threading.Event()

    def stream(*args, **kwargs):
        try:
            yield None, delta()
            yield None, terminal(usage={"input_tokens": 12, "output_tokens": 3})
            pytest.fail("waiting on EOF")
        finally:
            closed.set()

    monkeypatch.setattr(chatgpt, "stream_sse", stream)
    output = plan(lambda _: pytest.fail("network")).stream("", [])
    assert next(output) == "done ok"
    assert next(output).usage == Usage(12, 3)
    assert closed.is_set()


def test_failed_snapshot_stops_pending_file_write(tmp_path):
    from infinite.agent import Agent
    from infinite.tools import Context, Registry, default_toolsets

    pending = "write target.txt <<END\nwrong\nEND\n"
    provider = plan(lambda _: events(delta(pending), terminal(output=[answer("done ok")])))
    registry = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    try:
        result = Agent(provider, registry, state_dir=str(tmp_path)).run("Test the terminal snapshot")
        assert result.status == "error"
        assert not (tmp_path / "target.txt").exists()
    finally:
        registry.close()


def test_stream_disconnect_does_not_replay_request():
    calls = []

    def handler(req):
        calls.append(req)
        raise httpx.ReadTimeout("no response")

    with pytest.raises(ProviderError):
        plan(handler).complete("", [])
    assert len(calls) == 1


def test_cancel_while_waiting_for_catalog_does_not_refresh():
    started, finish, abort = threading.Event(), threading.Event(), threading.Event()
    calls = []

    def handler(req):
        calls.append(req)
        started.set()
        assert finish.wait(2)
        return httpx.Response(200, json={"models": [{"visibility": "list", "slug": "p"}]})

    p = plan(handler, "auto")
    with ThreadPoolExecutor(max_workers=2) as pool:
        active = pool.submit(p.models)
        assert started.wait(1)
        waiting = pool.submit(list, p.stream("", [], abort=abort))
        abort.set()
        assert waiting.result(timeout=1)[0].stop == "aborted"
        finish.set()
        assert active.result() == ["p"]
    assert len(calls) == 1
