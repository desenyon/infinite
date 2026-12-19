"""Connected accounts: use a subscription or account instead of pasting an API key.

  chatgpt     ChatGPT Plus/Pro/Team via the Codex sign-in (OAuth + PKCE, localhost:1455).
              OpenAI lets local and open-source tools use Codex's sign-in; requests go to the
              Codex backend and count against the plan, not API credits.
  openrouter  OpenRouter's official OAuth PKCE flow: one click mints a key on your account.
  github      GitHub Models with your existing `gh` login (Copilot plans get higher limits).

Claude is API-key only: Anthropic does not permit subscription sign-in in third-party apps.

Tokens live in ~/.infinite/auth.json (mode 0600). Nothing is sent anywhere but the issuer.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable

CHATGPT = {
    "client_id": "app_EMoamEEZ73f0CkXaXp7hrann",  # the Codex CLI's public PKCE client
    "issuer": "https://auth.openai.com",
    "port": 1455,
    "path": "/auth/callback",
    "scope": "openid profile email offline_access api.connectors.read api.connectors.invoke",
}
OPENROUTER = {"auth": "https://openrouter.ai/auth", "keys": "https://openrouter.ai/api/v1/auth/keys", "port": 3000,
              "path": "/infinite/callback"}

ACCOUNTS = {
    "chatgpt": {"label": "ChatGPT", "kind": "subscription", "detail": "Plus, Pro or Team plan · Codex models"},
    "openrouter": {"label": "OpenRouter", "kind": "account", "detail": "one click, a key on your account"},
    "github": {"label": "GitHub", "kind": "account", "detail": "GitHub Models via your gh login"},
}
REFUSED = {"anthropic": "Anthropic doesn't allow Claude subscriptions in third-party apps; use an API key."}


def home() -> str:
    return os.path.abspath(os.path.expanduser(os.environ.get("INFINITE_HOME") or "~/.infinite"))


def _path() -> str:
    return os.path.join(home(), "auth.json")


_lock = threading.Lock()


def load() -> dict:
    try:
        with open(_path()) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save(name: str, record: dict | None):
    with _lock:
        data = load()
        if record is None:
            data.pop(name, None)
        else:
            data[name] = record
        os.makedirs(home(), exist_ok=True)
        tmp = _path() + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, _path())


def get(name: str) -> dict | None:
    return load().get(name)


def status() -> list[dict]:
    """What the app shows: connected or not, and who as (an email or login, never a token)."""
    data = load()
    out = []
    for name, meta in ACCOUNTS.items():
        rec = data.get(name)
        if name == "github" and not rec:
            rec = {"who": _gh_user()} if _gh_token() else None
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


def wait_for_code(port: int, path: str, state: str | None, timeout: float = 300) -> dict:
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
            ok = "code" in q and (state is None or q.get("state") == state)
            body = DONE_PAGE % (("Connected", "You can close this tab and go back to Infinite.") if ok else
                                ("Sign-in failed", q.get("error_description") or q.get("error") or "state mismatch"))
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())
            result.update(q if ok else {"error": q.get("error") or "state mismatch"})
            got.set()

        def log_message(self, *a):
            pass

    try:
        servers = [HTTPServer(("127.0.0.1", port), H)]
    except OSError as e:
        raise RuntimeError(f"port {port} is busy ({e.strerror}); close whatever uses it and retry") from None
    try:  # browsers may resolve "localhost" to ::1 first
        import socket

        class V6(HTTPServer):
            address_family = socket.AF_INET6

        servers.append(V6(("::1", port), H))
    except OSError:
        pass
    for srv in servers:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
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


# ---------------------------------------------------------------- ChatGPT (Codex sign-in)

def jwt_claims(token: str) -> dict:
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:
        return {}


def _chatgpt_record(tok: dict, old: dict | None = None) -> dict:
    old = old or {}
    claims = jwt_claims(tok.get("id_token") or "") or {}
    auth = claims.get("https://api.openai.com/auth") or {}
    return {
        "access": tok["access_token"],
        "refresh": tok.get("refresh_token") or old.get("refresh"),
        "id_token": tok.get("id_token") or old.get("id_token"),
        "account": auth.get("chatgpt_account_id") or old.get("account", ""),
        "plan": auth.get("chatgpt_plan_type") or old.get("plan", ""),
        "who": claims.get("email") or old.get("who", ""),
        "expires": time.time() + float(tok.get("expires_in") or 3600) - 60,
    }


def chatgpt_url(challenge: str, state: str) -> str:
    c = CHATGPT
    q = {
        "response_type": "code", "client_id": c["client_id"],
        "redirect_uri": f"http://127.0.0.1:{c['port']}{c['path']}", "scope": c["scope"],
        "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
        "id_token_add_organizations": "true", "codex_cli_simplified_flow": "true", "originator": "codex_cli_rs",
    }
    return f"{c['issuer']}/oauth/authorize?" + urllib.parse.urlencode(q)


def login_chatgpt(opener: Callable[[str], None] | None = None, timeout: float = 300) -> dict:
    import httpx

    verifier, challenge = pkce()
    state = secrets.token_urlsafe(24)
    c = CHATGPT
    holder: dict = {}
    waiter = threading.Thread(target=lambda: holder.update(
        _safe(lambda: wait_for_code(c["port"], c["path"], state, timeout))), daemon=True)
    waiter.start()
    time.sleep(0.05)  # the listener is up before the browser can redirect
    _open(chatgpt_url(challenge, state), opener)
    waiter.join(timeout + 1)
    if "__error" in holder:
        raise holder["__error"]
    r = httpx.post(f"{c['issuer']}/oauth/token", data={
        "grant_type": "authorization_code", "code": holder["code"], "code_verifier": verifier,
        "redirect_uri": f"http://127.0.0.1:{c['port']}{c['path']}", "client_id": c["client_id"],
    }, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"token exchange failed ({r.status_code}): {r.text[:200]}")
    rec = _chatgpt_record(r.json())
    if not rec["account"]:
        raise RuntimeError("this login has no ChatGPT workspace; sign in with a Plus, Pro or Team account")
    save("chatgpt", rec)
    return {"who": rec["who"], "plan": rec["plan"]}


def chatgpt_token(force: bool = False) -> dict:
    """A valid access token and account id, refreshed when close to expiry."""
    rec = get("chatgpt")
    if not rec:
        raise ValueError("ChatGPT isn't connected: run `infinite login chatgpt` or use Settings › Accounts")
    if force or time.time() >= rec.get("expires", 0):
        import httpx

        r = httpx.post(f"{CHATGPT['issuer']}/oauth/token", json={
            "client_id": CHATGPT["client_id"], "grant_type": "refresh_token", "refresh_token": rec["refresh"],
            "scope": "openid profile email",
        }, timeout=30)
        if r.status_code >= 400:
            raise ValueError("ChatGPT sign-in expired; connect again")
        rec = _chatgpt_record(r.json(), rec)
        save("chatgpt", rec)
    return rec


# ---------------------------------------------------------------- OpenRouter (official OAuth PKCE)

def login_openrouter(opener: Callable[[str], None] | None = None, timeout: float = 300) -> dict:
    import httpx

    verifier, challenge = pkce()
    o = OPENROUTER
    cb = f"http://localhost:{o['port']}{o['path']}"
    holder: dict = {}
    waiter = threading.Thread(target=lambda: holder.update(
        _safe(lambda: wait_for_code(o["port"], o["path"], None, timeout))), daemon=True)
    waiter.start()
    time.sleep(0.05)
    _open(o["auth"] + "?" + urllib.parse.urlencode(
        {"callback_url": cb, "code_challenge": challenge, "code_challenge_method": "S256"}), opener)
    waiter.join(timeout + 1)
    if "__error" in holder:
        raise holder["__error"]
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


# ---------------------------------------------------------------- GitHub Models (gh login)

def _gh_token() -> str | None:
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"]
    gh = shutil.which("gh") or next((p for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh") if os.path.exists(p)), None)
    if not gh:
        return None
    try:
        p = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=5)
    except Exception:
        return None
    return (p.stdout.strip() or None) if p.returncode == 0 else None


def _gh_user() -> str:
    gh = shutil.which("gh") or "/opt/homebrew/bin/gh"
    try:
        p = subprocess.run([gh, "api", "user", "-q", ".login"], capture_output=True, text=True, timeout=5)
        return p.stdout.strip()
    except Exception:
        return ""


def login_github(opener: Callable[[str], None] | None = None, timeout: float = 300) -> dict:
    if not _gh_token():
        raise RuntimeError("sign in with the GitHub CLI first: `gh auth login` (brew install gh)")
    who = _gh_user()
    save("github", {"who": who, "via": "gh"})
    return {"who": who}


def github_token() -> str | None:
    return _gh_token()


# ---------------------------------------------------------------- dispatch

LOGINS = {"chatgpt": login_chatgpt, "openrouter": login_openrouter, "github": login_github}


def login(name: str, opener: Callable[[str], None] | None = None, timeout: float = 300) -> dict:
    if name in REFUSED:
        raise ValueError(REFUSED[name])
    if name not in LOGINS:
        raise ValueError(f"unknown account {name!r}; choose from {', '.join(LOGINS)}")
    return LOGINS[name](opener, timeout)


def logout(name: str):
    save(name, None)


def _safe(fn) -> dict:
    try:
        return fn()
    except BaseException as e:  # surfaced on the caller's thread
        return {"__error": e}
