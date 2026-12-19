"""Public client registration, per-account grants and loopback authorization."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import contextlib
import fcntl
import tempfile
import uuid
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
CHATGPT = {"port": 0, "path": "/auth/callback",
           "scope": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"}
OPENROUTER = {"auth": "https://openrouter.ai/auth", "keys": "https://openrouter.ai/api/v1/auth/keys", "port": 3000,
              "path": "/infinite/callback"}

ACCOUNTS = {
    "chatgpt": {"label": "ChatGPT", "kind": "subscription", "detail": "Uses your ChatGPT plan limits"},
    "openrouter": {"label": "OpenRouter", "kind": "account", "detail": "Uses your OpenRouter credits"},
}
REFUSED = {"github": "GitHub Models retired. Select another provider.",
           "anthropic": "Anthropic doesn't allow Claude subscriptions in third-party apps; use an API key."}


def home() -> str:
    return os.path.abspath(os.path.expanduser(os.environ.get("INFINITE_HOME") or "~/.infinite"))


def _path() -> str:
    return os.path.join(home(), "connections.json")


_lock = threading.Lock()


@contextlib.contextmanager
def _exclusive():
    os.makedirs(home(), mode=0o700, exist_ok=True)
    with _lock, open(_path() + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def load() -> dict:
    try:
        with open(_path()) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save(name: str, record: dict | None):
    with _exclusive():
        _save(name, record)


def _save(name, record):
    data = load()
    if record is None:
        data.pop(name, None)
    else:
        data[name] = record
    fd, tmp = tempfile.mkstemp(dir=home())
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, _path())
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def get(name: str) -> dict | None:
    return load().get(name)


def status() -> list[dict]:
    """What the app shows: connected or not, and who as (an email or login, never a token)."""
    data = load()
    out = []
    for name, meta in ACCOUNTS.items():
        rec = data.get(name)
        out.append({"id": name, **meta, "connected": bool(rec), "who": (rec or {}).get("who", "")})
    return out


# ---------------------------------------------------------------- PKCE + loopback callback

def pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


DONE_PAGE = """<!doctype html><meta charset=utf-8><title>Infinite</title>
<style>html{background:#000;color:#fff;font:15px -apple-system,system-ui;height:100%%}
body{display:grid;place-items:center;height:100%%;margin:0}div{text-align:center}
h1{font-weight:600;font-size:20px;margin:0 0 6px}p{color:#8a8a8a;margin:0}</style>
<div><h1>%s</h1><p>%s</p></div>"""


def wait_for_code(port: int, path: str, state: str | None, timeout: float = 300, ready=None) -> dict:
    """Serve one OAuth redirect on localhost and return its query parameters."""
    result: dict = {}
    got = threading.Event()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            u = urllib.parse.urlparse(self.path)
            if u.path != path:
                self.send_response(404)
                self.end_headers()
                return
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            if got.is_set():
                self.send_error(409)
                return
            valid = state is None or q.get("state") == state
            ok = valid and "code" in q and "error" not in q
            body = DONE_PAGE % (("Authorization received", "Return to Infinite to check your connection.") if ok else
                                ("Sign-in failed", "Return to Infinite and try again."))
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())
            result.update(q if ok else {"error": "permission denied" if valid else "state mismatch"})
            got.set()

        def log_message(self, *a):
            pass

    try:
        servers = [HTTPServer(("127.0.0.1", port), H)]
    except OSError as e:
        raise RuntimeError(f"port {port} is busy ({e.strerror}); close whatever uses it and retry") from None
    for srv in servers:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        if ready:
            ready(servers[0].server_port)
        if not got.wait(timeout):
            raise TimeoutError("sign-in timed out")
    finally:
        for srv in servers:
            srv.shutdown()
            srv.server_close()
    if "error" in result:
        raise RuntimeError(f"sign-in failed: {result['error']}")
    return result


def _open(url: str, opener: Callable[[str], None] | None):
    if opener:
        opener(url)
    else:
        import webbrowser

        webbrowser.open(url)


def _endpoint(name):
    import httpx
    r = httpx.get(ISSUER + "/.well-known/openid-configuration", timeout=10)
    config = r.raise_for_status().json()
    url = config[name]
    if config.get("issuer") != ISSUER or not url.startswith(ISSUER + "/"):
        raise RuntimeError("Unexpected identity service")
    return url


def _identity(token, client, nonce):
    import jwt
    try:
        if jwt.get_unverified_header(token).get("alg") != "RS256":
            raise RuntimeError("Unexpected signing algorithm")
        key = jwt.PyJWKClient(_endpoint("jwks_uri"), timeout=10).get_signing_key_from_jwt(token)
        claims = jwt.decode(token, key.key, algorithms=["RS256"], audience=client, issuer=ISSUER,
                            options={"require": ["exp", "sub", "iat"]})
        if nonce is not None and claims.get("nonce") != nonce:
            raise RuntimeError("Unexpected login nonce")
        if claims.get("azp", client) != client:
            raise RuntimeError("Unexpected authorized party")
        return claims
    except Exception as e:
        raise RuntimeError("Could not validate ChatGPT identity") from e


def _host():
    with _exclusive():
        host = get("host_id")
        if not host:
            host = uuid.uuid4().urn
            _save("host_id", host)
        return host


def chatgpt_url(challenge, state, nonce=None, redirect=None, profile=None):
    q = dict(client_id="dynamic_agent_client", response_type="code", scope=CHATGPT["scope"],
             ext_agent_host_id=_host(), resource=RESOURCE, nonce=nonce or secrets.token_urlsafe(32),
             state=state, code_challenge=challenge, code_challenge_method="S256",
             redirect_uri=redirect or "http://127.0.0.1:1455/auth/callback")
    if profile:
        q["client_id"] = profile["client_id"]
        if profile.get("id_token"):
            q["id_token_hint"] = profile["id_token"]
    else:
        q["agent_name_hint"] = "Infinite"
    return ISSUER + "/api/accounts/authorize?" + urllib.parse.urlencode(q)


def _exchange(**params):
    import httpx
    r = httpx.post(ISSUER + "/api/accounts/oauth/token", data=dict(params, resource=RESOURCE), timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"ChatGPT authorization failed ({r.status_code}). Reconnect in Settings.")
    return r.json()


def _grant(tokens, profile):
    scope = tokens.get("scope", profile.get("scope", ""))
    if "chatgpt.tokens.use.direct" not in scope.split():
        raise RuntimeError("ChatGPT plan use was not authorized")
    if not tokens.get("access_token") or tokens.get("token_type", "Bearer").lower() != "bearer":
        raise RuntimeError("Missing ChatGPT grant")
    return dict(profile, access=tokens["access_token"], refresh=tokens.get("refresh_token", profile.get("refresh")),
                scope=scope, expires=time.time() + int(tokens["expires_in"]),
                id_token=tokens.get("id_token", profile.get("id_token")))


def login_chatgpt(opener=None, timeout=300, *, new=False):
    verifier, challenge = pkce()
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    if new and get("chatgpt"):
        raise RuntimeError("Disconnect the current account first")
    profile = None if new else get("chatgpt") or get("last_registration")
    cb = []

    def ready(port):
        cb.append(f"http://127.0.0.1:{port}" + CHATGPT["path"])
        _open(chatgpt_url(challenge, state, nonce, cb[0], profile), opener)

    q = wait_for_code(CHATGPT["port"], CHATGPT["path"], state, timeout, ready)
    client = q.get("client_id", (profile or {}).get("client_id"))
    if not client or client == "dynamic_agent_client" or (profile and client != profile["client_id"]):
        raise RuntimeError("Missing or mismatched ChatGPT registration")
    tok = _exchange(grant_type="authorization_code", client_id=client, code=q["code"],
                    redirect_uri=cb[0], code_verifier=verifier)
    claims = _identity(tok["id_token"], client, nonce)
    if profile and profile["subject"] != claims["sub"]:
        raise RuntimeError("Account mismatch")
    identity = dict(client_id=client, subject=claims["sub"], who=claims.get("email", "ChatGPT"))
    rec = _grant(tok, identity)
    with _exclusive():
        _save("registration:" + client, identity)
        _save("last_registration", identity)
        _save("chatgpt", rec)
    return {"who": rec["who"]}


def chatgpt_token(force=False):
    with _exclusive():
        rec = get("chatgpt")
        if not rec:
            raise RuntimeError("Sign in with ChatGPT first")
        if not force and rec["expires"] > time.time() + 90:
            return rec
        if not rec.get("refresh"):
            raise RuntimeError("Reconnect ChatGPT in Settings")
        tok = _exchange(grant_type="refresh_token", client_id=rec["client_id"], refresh_token=rec["refresh"])
        if tok.get("id_token") and _identity(tok["id_token"], rec["client_id"], None)["sub"] != rec["subject"]:
            raise RuntimeError("Account mismatch")
        updated = _grant(tok, rec)
        _save("chatgpt", updated)
        return updated


def login_openrouter(opener: Callable[[str], None] | None = None, timeout: float = 300) -> dict:
    import httpx

    verifier, challenge = pkce()
    o = OPENROUTER
    cb = f"http://127.0.0.1:{o['port']}{o['path']}"
    url = o["auth"] + "?" + urllib.parse.urlencode(
        {"callback_url": cb, "code_challenge": challenge, "code_challenge_method": "S256"})
    holder = wait_for_code(o["port"], o["path"], None, timeout, lambda _: _open(url, opener))
    r = httpx.post(o["keys"], json={"code": holder["code"], "code_verifier": verifier,
                                    "code_challenge_method": "S256"}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"key exchange failed ({r.status_code}): {r.text[:200]}")
    d = r.json()
    save("openrouter", {"key": d["key"], "who": d.get("user_id", "")})
    return {"who": d.get("user_id", "")}


def openrouter_key() -> str | None:
    rec = get("openrouter")
    return rec.get("key") if rec else None


LOGINS = {"chatgpt": login_chatgpt, "openrouter": login_openrouter}


def login(name: str, opener: Callable[[str], None] | None = None, timeout: float = 300) -> dict:
    if name in REFUSED:
        raise ValueError(REFUSED[name])
    if name not in LOGINS:
        raise ValueError(f"unknown account {name!r}; choose from {', '.join(LOGINS)}")
    return LOGINS[name](opener, timeout)


def logout(name: str):
    import httpx
    if name not in ACCOUNTS:
        raise ValueError("Unknown connection")
    with _exclusive():
        rec = get(name) or {}
        try:
            if name == "chatgpt" and rec.get("refresh"):
                for attempt in range(2):
                    try:
                        r = httpx.post(_endpoint("revocation_endpoint"), timeout=8,
                                       data=dict(client_id=rec["client_id"], token=rec["refresh"],
                                                 token_type_hint="refresh_token"))
                        if r.status_code == 200:
                            return
                        if r.status_code < 500:
                            break
                    except Exception:
                        pass
                    if not attempt:
                        time.sleep(1)
                raise RuntimeError("Signed out locally. Remote revocation unconfirmed, disconnect in ChatGPT Settings.")
        finally:
            _save(name, None)


def _safe(fn) -> dict:
    try:
        return fn()
    except BaseException as e:  # surfaced on the caller's thread
        return {"__error": e}
