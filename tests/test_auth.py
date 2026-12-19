"""Connected accounts: PKCE, loopback callback, token records, ChatGPT Responses streaming."""
import base64
import json
import threading
import time
import urllib.parse
import urllib.request

import httpx
import pytest

from infinite import auth
from infinite.providers.base import Completion, Msg


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("INFINITE_HOME", str(tmp_path))
    return tmp_path


def jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


ID = jwt({"email": "me@example.com",
          "https://api.openai.com/auth": {"chatgpt_account_id": "acct_1", "chatgpt_plan_type": "pro"}})


def test_store_is_private_and_status_hides_tokens(home):
    auth.save("openrouter", {"key": "sk-or-secret", "who": "u1"})
    p = home / "connections.json"
    assert (p.stat().st_mode & 0o777) == 0o600
    st = {a["id"]: a for a in auth.status()}
    assert st["openrouter"]["connected"] and "sk-or" not in json.dumps(st)
    auth.logout("openrouter")
    assert not auth.get("openrouter")


def test_pkce_pair():
    v, c = auth.pkce()
    import hashlib

    assert base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode() == c
    assert 43 <= len(v) <= 128


def test_chatgpt_issues_own_registration():
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(auth.chatgpt_url("ch", "st" * 20)).query))
    assert q["redirect_uri"].startswith("http://127.0.0.1:")
    assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Infinite"
    assert q["nonce"] and "chatgpt.tokens.use.direct" in q["scope"]
    assert q["code_challenge_method"] == "S256" and "offline_access" in q["scope"]


def test_loopback_callback_and_state_check():
    port = 18765
    out = {}
    t = threading.Thread(target=lambda: out.update(auth._safe(lambda: auth.wait_for_code(port, "/cb", "good", 5))))
    t.start()
    time.sleep(0.2)
    body = urllib.request.urlopen(f"http://127.0.0.1:{port}/cb?code=abc&state=good").read().decode()
    t.join()
    assert out["code"] == "abc" and "Authorization received" in body
    t = threading.Thread(target=lambda: out.update(auth._safe(lambda: auth.wait_for_code(port, "/cb", "good", 5))))
    t.start()
    time.sleep(0.2)
    urllib.request.urlopen(f"http://127.0.0.1:{port}/cb?code=abc&state=evil").read()
    t.join()
    assert "state mismatch" in str(out["__error"])


def test_login_chatgpt_end_to_end(monkeypatch):
    posted = {}
    monkeypatch.setattr(auth, "_identity", lambda *a: {"email": "me@example.com", "sub": "abc"})

    def fake_post(url, data=None, json=None, timeout=None):
        posted.update(url=url, data=data, json=json)
        return httpx.Response(200, json={"access_token": "at", "refresh_token": "rt", "id_token": ID, "scope": auth.CHATGPT["scope"], "expires_in": 3600})

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setitem(auth.CHATGPT, "port", 18766)

    def browser(url):  # the "user" approves: the issuer redirects back with the state it was given
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        threading.Timer(0.1, lambda: urllib.request.urlopen(
            f"http://127.0.0.1:18766/auth/callback?code=c0de&client_id=issued&state={q['state']}").read()).start()

    info = auth.login("chatgpt", opener=browser, timeout=5)
    assert info["who"] == "me@example.com" and posted["data"]["client_id"] == "issued"
    assert posted["data"]["code"] == "c0de" and posted["data"]["code_verifier"]
    rec = auth.get("chatgpt")
    assert rec["subject"] == "abc" and rec["refresh"] == "rt"


def test_chatgpt_token_refreshes_when_expired(monkeypatch):
    auth.save("chatgpt", {"access": "old", "refresh": "rt", "id_token": ID, "subject": "abc", "client_id": "issued", "scope": auth.CHATGPT["scope"], "who": "me", "expires": 0})
    monkeypatch.setattr(httpx, "post", lambda url, json=None, data=None, timeout=None: httpx.Response(
        200, json={"access_token": "new", "expires_in": 3600}))
    rec = auth.chatgpt_token()
    assert rec["access"] == "new" and rec["refresh"] == "rt" and rec["subject"] == "abc"


def test_anthropic_subscription_is_refused():
    with pytest.raises(ValueError, match="API key"):
        auth.login("anthropic")


def sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def test_chatgpt_provider_streams_responses_api():
    from infinite.providers.chatgpt import ChatGPT

    seen = {}
    calls = []

    def handler(req: httpx.Request):
        calls.append(req.headers["authorization"])
        if len(calls) == 1:
            return httpx.Response(401, json={"detail": "expired"})
        seen["body"] = json.loads(req.content)
        seen["headers"] = req.headers
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse([
            {"type": "response.output_text.delta", "delta": "$ ls\n"},
            {"type": "response.output_text.delta", "delta": "done ok"},
            {"type": "response.completed", "response": {"usage": {
                "input_tokens": 1200, "input_tokens_details": {"cached_tokens": 1000}, "output_tokens": 7}}},
        ]))

    tokens = iter(["t1", "t2"])
    p = ChatGPT("gpt-6.1-sol", token=lambda force=False: {"access": next(tokens), "account": "acct_1"},
                client=httpx.Client(transport=httpx.MockTransport(handler)))
    out = list(p.stream("SYS", [Msg("user", "task"), Msg("assistant", "$ pwd"), Msg("user", "[1] /")]))
    assert out[:2] == ["$ ls\n", "done ok"]
    c = out[-1]
    assert isinstance(c, Completion) and c.text == "$ ls\ndone ok" and c.stop == "end_turn"
    assert (c.usage.input, c.usage.cache_read, c.usage.output) == (200, 1000, 7)
    assert calls == ["Bearer t1", "Bearer t2"]  # 401 → refreshed once
    b = seen["body"]
    assert b["instructions"] == "SYS" and b["store"] is False and b["stream"]
    assert [i["role"] for i in b["input"]] == ["user", "assistant", "user"]
    assert b["input"][1]["content"][0]["type"] == "output_text"
    assert "chatgpt-account-id" not in seen["headers"]


def test_providers_list_marks_accounts(tmp_path):
    from infinite.host import Host

    from test_host import Pipe

    auth.save("chatgpt", {"access": "a", "refresh": "r", "client_id": "issued", "subject": "x", "who": "me", "expires": 9e9})
    provs = {p["id"]: p for p in Host(out=Pipe(), state_dir=str(tmp_path)).providers()}
    assert provs["chatgpt"]["ready"] and provs["chatgpt"]["subscription"] and provs["chatgpt"]["account"] == "chatgpt"
    assert provs["anthropic"]["account"] is None


def test_plan_is_pinned_and_requires_completion():
    from infinite.providers.chatgpt import ChatGPT
    from infinite.providers.base import ProviderError
    with pytest.raises(ValueError):
        ChatGPT(base_url="https://example.com")
    def handler(req):
        assert req.url.host == "api.openai.com"
        if req.url.path.endswith("models"):
            return httpx.Response(200, json={"models": [
                {"slug":"live","visibility":"list"}, {"slug":"hidden","visibility":"hide"}]})
        return httpx.Response(200, content=sse([{"type":"response.output_text.delta","delta":"done maybe"}]))
    p = ChatGPT(token=lambda *_: {"access":"x"}, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert p.models() == ["live"]
    with pytest.raises(ProviderError):
        list(p.stream("system", [Msg("user","task")]))


def test_no_identity_or_plan_downgrade():
    with pytest.raises(RuntimeError):
        auth._grant({"scope": "openid", "access_token":"a"}, {})
    with pytest.raises(RuntimeError):
        auth._identity(ID, "issued", "wrong")
    from infinite.providers import make
    with pytest.raises(ValueError):
        make("openrouter", base_url="https://example.com")


def test_stream_error_cannot_apply_pending_mutation(tmp_path):
    from infinite.agent import Agent
    from infinite.providers.chatgpt import ChatGPT
    from infinite.tools import Context, Registry, default_toolsets
    def handler(req):
        return httpx.Response(200, content=sse([
            {"type":"response.output_text.delta","delta":"write bad <<E\nx\nE\n"},
            {"type":"response.failed","error":{"message":"quota exceeded"}}]))
    p = ChatGPT("live", token=lambda *_: {"access":"x"}, client=httpx.Client(transport=httpx.MockTransport(handler)))
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    run = Agent(p, reg, state_dir=str(tmp_path)).run("task")
    assert run.status == "error" and not (tmp_path / "bad").exists() and run.usage.estimated


def test_validated_identity_binds_login_attempt(monkeypatch):
    import jwt
    from types import SimpleNamespace
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = int(time.time())
    claims = dict(iss=auth.ISSUER, aud="issued", sub="user", nonce="pending", iat=now, exp=now+60)
    signed = jwt.encode(claims, key, algorithm="RS256")
    monkeypatch.setattr(auth, "_endpoint", lambda _: "https://example.org/keys")
    monkeypatch.setattr(jwt.PyJWKClient, "get_signing_key_from_jwt",
                        lambda *_: SimpleNamespace(key=key.public_key()))
    assert auth._identity(signed, "issued", "pending")["sub"] == "user"
    with pytest.raises(RuntimeError):
        auth._identity(signed, "issued", "different")
    with pytest.raises(RuntimeError):
        auth._identity(signed, "different", "pending")


def test_disconnect_revokes_and_retains_registration(monkeypatch):
    identity = {"client_id": "issued", "subject": "user"}
    auth.save("last_registration", identity)
    auth.save("chatgpt", dict(identity, access="access", refresh="refresh", id_token="id"))
    monkeypatch.setattr(auth, "_endpoint", lambda _: "https://example.org/revoke")
    requests = []
    def revoke(url, data, timeout):
        requests.append(data)
        return httpx.Response(200)
    monkeypatch.setattr(httpx, "post", revoke)
    auth.logout("chatgpt")
    assert requests == [dict(client_id="issued", token="refresh", token_type_hint="refresh_token")]
    assert not auth.get("chatgpt") and auth.get("last_registration") == identity


def test_plan_completion_does_not_wait_for_eof(monkeypatch):
    from infinite.providers import chatgpt

    def stream(*args, **kwargs):
        yield None, {"type": "response.output_text.delta", "delta": "done ok"}
        yield None, {"type": "response.completed", "response": {"usage": {"output_tokens": 2}}}
        raise AssertionError("continued reading after terminal event")

    monkeypatch.setattr(chatgpt, "stream_sse", stream)
    p = chatgpt.ChatGPT("test", token=lambda _: {"access": "fake"})
    assert p.complete("SYS", []).usage.output == 2


def test_chatgpt_never_dispatches_progress_commands(tmp_path, monkeypatch):
    from infinite.agent import Agent
    from infinite.providers import chatgpt
    from infinite.tools import Context, Registry, default_toolsets

    def stream(*args, **kwargs):
        for index, phase, text in [(0, "commentary", "write wrong <<E\nno\nE\nread wrong\n"),
                                   (2, "final_answer", "done safe")]:
            item = {"type": "message", "phase": phase}
            yield None, {"type": "response.output_item.added", "output_index": index, "item": item}
            yield None, {"type": "response.output_text.delta", "output_index": index, "delta": text}
            yield None, {"type": "response.output_item.done", "output_index": index, "item": item}
        yield None, {"type": "response.completed", "response": {"usage": {"output_tokens": 30}}}

    monkeypatch.setattr(chatgpt, "stream_sse", stream)
    p = chatgpt.ChatGPT("test", token=lambda _: {"access": "fake"})
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    events = []
    agent = Agent(p, reg, state_dir=str(tmp_path), on_event=lambda k, d: events.append(k))
    result = agent.run("Test final message")
    assert result.answer == "safe" and result.usage.output == 30
    assert "action" not in events and not (tmp_path / "wrong").exists()
