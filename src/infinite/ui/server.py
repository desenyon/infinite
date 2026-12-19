"""`infinite ui`: local dashboard. Tails run traces and streams them to the browser over SSE.

Security: binds to 127.0.0.1, rejects foreign Host headers (DNS rebinding), and requires a random
per-launch token on every API call, so other websites cannot read traces or start runs.
"""
from __future__ import annotations

import glob
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from ..ledger import load, summarize
from ..macros import MacroStore

HERE = os.path.dirname(__file__)


class State:
    def __init__(self, state_dir: str, workdir: str):
        self.state_dir = state_dir
        self.runs_dir = os.path.join(state_dir, "runs")
        self.workdir = workdir
        self.scan_lock = threading.Lock()
        self.version = None
        self.paths = set()
        self.finished = set()
        self.token = secrets.token_urlsafe(18)
        self.procs: dict[int, subprocess.Popen] = {}
        self.cache: dict[str, tuple[float, int, dict]] = {}  # path -> (mtime, size, summary)
        os.makedirs(self.runs_dir, exist_ok=True)

    def active(self):
        # Directory mtime changes on creation. Completed ledgers are immutable.
        with self.scan_lock:
            version = os.stat(self.runs_dir).st_mtime_ns
            if self.version != version:
                self.paths = set(glob.glob(os.path.join(self.runs_dir, "*.jsonl")))
                self.version = version
            return self.paths - self.finished

    def runs(self, limit: int = 300) -> list[dict]:
        out = []
        for path in sorted(glob.glob(os.path.join(self.runs_dir, "*.jsonl")), reverse=True)[:limit]:
            st = os.stat(path)
            hit = self.cache.get(path)
            if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
                summary = hit[2]
            else:
                summary = summarize(load(path))
                self.cache[path] = (st.st_mtime, st.st_size, summary)
            if summary["status"] != "running":
                with self.scan_lock:
                    self.finished.add(path)
            out.append({"id": os.path.basename(path)[:-6], **summary})
        return out

    def spawn(self, args: list[str]) -> int:
        self.procs = {pid: p for pid, p in self.procs.items() if p.poll() is None}
        interpreter = [sys.executable, "-IB"] if sys.flags.isolated else [sys.executable]
        p = subprocess.Popen([*interpreter, "-m", "infinite.cli", "--state", self.state_dir, *args],
                             cwd=self.workdir, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
        self.procs[p.pid] = p
        return p.pid


def make_handler(state: State, port_ref: list[int]):
    index_path = os.path.join(HERE, "index.html")

    class H(BaseHTTPRequestHandler):
        server_version = "infinite"
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        # ------------------------------------------------------------- helpers
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in (f"127.0.0.1:{port_ref[0]}", f"localhost:{port_ref[0]}")

        def _token_ok(self, q: dict) -> bool:
            tok = self.headers.get("X-Infinite-Token") or (q.get("token") or [""])[0]
            return secrets.compare_digest(tok, state.token)

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200):
            self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode(), "application/json")

        def _guard(self, q) -> bool:
            if not self._host_ok():
                self._send(HTTPStatus.FORBIDDEN, b"bad host", "text/plain")
                return False
            if not self._token_ok(q):
                self._send(HTTPStatus.UNAUTHORIZED, b"bad token", "text/plain")
                return False
            return True

        # ------------------------------------------------------------- routes
        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ("/", "/index.html"):
                if not self._host_ok():
                    return self._send(HTTPStatus.FORBIDDEN, b"bad host", "text/plain")
                with open(index_path, encoding="utf-8") as f:  # re-read: edits show on reload
                    index_html = f.read()
                html = index_html.replace("__INFINITE_TOKEN__", state.token).encode()
                return self._send(200, html, "text/html; charset=utf-8", {
                    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                               "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                               "connect-src 'self'; frame-ancestors 'none'"})
            if not u.path.startswith("/api/") or not self._guard(q):
                if not u.path.startswith("/api/"):
                    self._send(404, b"not found", "text/plain")
                return
            if u.path == "/api/jobs":
                return self._json([pid for pid, p in list(state.procs.items()) if p.poll() is None])
            if u.path == "/api/runs":
                return self._json(state.runs())
            if u.path.startswith("/api/runs/"):
                rid = os.path.basename(u.path)
                path = os.path.join(state.runs_dir, rid + ".jsonl")
                if not os.path.exists(path):
                    return self._json({"error": "not found"}, 404)
                return self._json(load(path))
            if u.path == "/api/macros":
                store = MacroStore(os.path.join(state.state_dir, "macros"))
                return self._json([m.__dict__ for m in store.all()])
            if u.path == "/api/events":
                return self._sse()
            self._json({"error": "not found"}, 404)

        def do_POST(self):
            u = urlparse(self.path)
            if not self._guard(parse_qs(u.query)):
                return
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(min(n, 1 << 20)) or b"{}")
            except json.JSONDecodeError:
                return self._json({"error": "bad json"}, 400)
            if u.path == "/api/run":
                task = str(body.get("task", "")).strip()
                if not task:
                    return self._json({"error": "task required"}, 400)
                provider = str(body.get("provider") or "native")
                if provider == "demo":
                    return self._json({"pid": state.spawn(["demo", "--plain"])})
                args = ["run", "--plain", "-p", provider]
                if body.get("model"):
                    args += ["-m", str(body["model"])]
                return self._json({"pid": state.spawn(args + ["--", task])})
            if u.path == "/api/stop":
                p = state.procs.get(int(body.get("pid", 0)))
                if p and p.poll() is None:
                    os.killpg(p.pid, signal.SIGINT)
                    return self._json({"ok": True})
                return self._json({"ok": False}, 404)
            self._json({"error": "not found"}, 404)

        def _sse(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            offsets: dict[str, int] = {}
            initial = state.active()
            for path in initial:
                try:
                    offsets[path] = os.path.getsize(path)
                except FileNotFoundError:
                    continue
            self.wfile.write(b"event: sync\ndata: {}\n\n")
            self.wfile.flush()
            last_ping = time.monotonic()
            try:
                while True:
                    batch = []
                    for path in state.active() | set(offsets):
                        try:
                            size = os.path.getsize(path)
                        except FileNotFoundError:
                            continue
                        off = offsets.get(path, 0)
                        if size <= off:
                            continue
                        with open(path, "rb") as f:
                            f.seek(off)
                            chunk = f.read(size - off)
                        complete = chunk[: chunk.rfind(b"\n") + 1]  # never emit a half-written line
                        offsets[path] = off + len(complete)
                        rid = os.path.basename(path)[:-6]
                        for line in complete.splitlines():
                            try:
                                event = json.loads(line)
                                batch.append({"run": rid, "event": event})
                                if event.get("type") == "end":
                                    with state.scan_lock:
                                        state.finished.add(path)
                                    offsets.pop(path, None)
                            except json.JSONDecodeError:
                                pass
                    if batch:
                        self.wfile.write(f"data: {json.dumps(batch, ensure_ascii=False, default=str)}\n\n".encode())
                        self.wfile.flush()
                    elif time.monotonic() - last_ping > 15:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        last_ping = time.monotonic()
                    time.sleep(0.2)
            except (BrokenPipeError, ConnectionResetError, FileNotFoundError):
                return

    return H


def serve(state_dir: str, port: int = 7878, open_browser: bool = True, workdir: str | None = None):
    state = State(state_dir, workdir or os.getcwd())
    port_ref = [port]
    httpd = None
    for p in range(port, port + 20):
        try:
            port_ref[0] = p
            httpd = ThreadingHTTPServer(("127.0.0.1", p), make_handler(state, port_ref))
            break
        except OSError:
            continue
    if httpd is None:
        raise SystemExit("no free port")
    httpd.daemon_threads = True
    url = f"http://127.0.0.1:{port_ref[0]}/"
    print(f"infinite ui → {url}   (state {state_dir}; ctrl-c to stop)", flush=True)
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
