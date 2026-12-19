"""Opt-in ChatGPT plan benchmark through the bundled JSONL host. Only generated data."""
import argparse
import json
import math
import os
import platform
import re
import statistics
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs


class Form(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b'<form method="post"><label>Ticket<input name="ticket"></label>'
                         b'<button>Reserve</button></form>')

    def do_POST(self):
        self.server.received.append(parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"<h1>Reserved R-8309</h1>")


def cases(folder, server, i, unseen=False):
    url = f"http://127.0.0.1:{server.server_port}/"
    ticket = f"IT-{382+i}"
    (folder / "log.txt").write_bytes(b"healthy\n" * 100000 + b"tail")
    (folder / "orders.csv").write_text(f"id,status,cents\n17,paid,{610+i}\n29,void,910\n31,paid,391\n")
    (folder / "memo.txt").write_text(f"Closed IT-130 on Tuesday.\nNext release blocked by {ticket}.\n")
    server.received = []
    if unseen:
        (folder / "queue.csv").write_text("ticket,owner,priority\nIT-130,Lee,P1\nIT-382,Ira,P2\nIT-838,Mira,P1\n")
    # Only these literal fixture commands may execute. Retain the user's global restrictions.
    allowed = [
        r'objects files(?: \.)?|ls(?: \.)?|lines (?:memo.txt|orders.csv|report.txt)',
        r"""grep (?:-i )?(?:'[^'\n]+'|"[^"\n]+"|\w+) (?:memo.txt|orders.csv)""",
        r'(?:lines log.txt|copy log.txt archive.txt|read (?:orders.csv|memo.txt|report.txt)(?: \d*:\d*)?)',
        r'write report.txt <<\w+\n(?:[^\n]*\n){1,3}\w+', r'web open "?'+re.escape(url)+r'"?',
        r'web (?:fill|click|snap|text|wait)(?: [^\n]+)?',
    ]
    if unseen:
        allowed.extend([r"read queue.csv(?: \d*:\d*)?", r"""grep (?:-i )?(?:'[^'\n]+'|"[^"\n]+"|\w+) queue.csv"""])
    pattern = r'\A(?!(?:' + '|'.join(allowed) + r')\Z)'
    (folder / "policy.toml").write_text("[commands]\ndeny = " + json.dumps([pattern]) + "\n")

    def report(answer):
        path = folder / "report.txt"
        return path.exists() and path.read_text().strip() == ticket
    if unseen:
        return [
            ("join", "Who owns the release blocker? Use memo.txt and queue.csv. Reply with only their first name.",
             lambda a: a == "Ira"),
            ("filter", "Which order IDs in orders.csv are paid and under 500 cents? Just the IDs.",
             lambda a: a == "31"),
            ("handoff", "Create report.txt with the P1 ticket IDs from queue.csv, one per line in file order.",
             lambda a: (folder / "report.txt").is_file()
             and (folder / "report.txt").read_text().splitlines() == ["IT-130", "IT-838"]),
        ]
    return [
        ("lines", "count lines in log.txt", lambda a: a.startswith("100001 lines")),
        ("copy", "copy log.txt to archive.txt", lambda a: (folder / "archive.txt").is_file()
         and (folder / "archive.txt").read_bytes() == (folder / "log.txt").read_bytes()),
        ("extract", "Read memo.txt and return just the blocking ticket ID.", lambda a: a == ticket),
        ("total", "Read orders.csv and return only the sum of paid cents as an integer.", lambda a: a == str(1001+i)),
        ("report", "Read memo.txt and write just the blocking ticket ID to report.txt. Verify the file.", report),
        ("form", f"Use web to open {url} and reserve ticket {ticket}. Return only the confirmation code.",
         lambda a: a == "R-8309" and server.received == [{"ticket": [ticket]}]),
    ]


def run(p, folder, case, model):
    name, task, oracle = case
    events = []
    start = time.perf_counter()

    def send(**msg):
        p.stdin.write(json.dumps(msg) + "\n")
        p.stdin.flush()

    send(type="start", provider="chatgpt", model=model, task=task, cwd=str(folder),
         max_steps=5, toolsets="web" if name == "form" else "")
    deadline = threading.Timer(35, lambda: send(type="stop"))
    deadline.start()
    try:
        events.extend(collect(p, send))
    finally:
        deadline.cancel()
        deadline.join()
    elapsed = round(1000 * (time.perf_counter() - start), 2)
    finish = next(e for e in events if e["type"] == "finish")
    routes = [e["operation"] for e in events if e["type"] == "route"]
    provider = next(e["provider"] for e in events if e["type"] == "start")
    if provider not in ("chatgpt", "native"):
        raise RuntimeError("Unexpected provider")
    ok = finish["status"] == "done" and oracle(finish["answer"].strip()) and bool(routes)
    steps = [e for e in events if e["type"] == "step_end"]
    row = dict(case=name, provider=provider, model=finish.get("model", "native"), passed=ok,
               status=finish["status"], ms=elapsed, calls=sum(e["type"] == "step" for e in events),
               usage=finish["usage"], usd=finish["cost"], operations=routes,
               first_token_ms=[round(e["first_token"]*1000) for e in steps],
               failures=sum(e["type"] == "result" and not e["ok"] for e in events),
               screen_attempts=sum(e["type"] == "action" and e["command"].startswith("screen ") for e in events))
    print(name, ok, elapsed, routes, row["usage"], flush=True)
    if not ok:
        print("Failed", row["status"], flush=True)
    return row


def collect(p, send):
    for line in p.stdout:
        event = json.loads(line)
        kind = event["type"]
        yield event
        if kind == "idle":
            break
        if kind == "error":
            raise RuntimeError("Host failed before idle")
        if kind in ("approval", "ask"):
            send(type="stop")


def stats(rows):
    times = sorted(r["ms"] for r in rows)
    return dict(n=len(rows), correct=sum(r["passed"] for r in rows),
                p50_ms=round(statistics.median(times), 2), p95_ms=times[math.ceil(.95*len(rows))-1],
                calls=sum(r["calls"] for r in rows), screen_attempts=sum(r["screen_attempts"] for r in rows),
                tokens={k: sum(r["usage"][k] for r in rows) for k in ("input", "cache_read", "output")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", required=True, action="store_true", help="Use the connected ChatGPT plan")
    parser.add_argument("--cli", default="app/build/preview/Infinite.app/Contents/Resources/runtime/infinite")
    parser.add_argument("--model", default="auto")
    parser.add_argument("--repeat", type=int, default=1, choices=range(1, 6))
    parser.add_argument("--unseen", action="store_true", help="separate free-form cases including a cross-file lookup")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.unseen and args.repeat != 1:
        parser.error("Run the separate free-form cases once")
    if os.getenv("INFINITE_POLICY"):
        parser.error("An environment policy would override the fixture restrictions")
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "INFINITE_HOME", "PLAYWRIGHT_BROWSERS_PATH")}
    rows = []
    with ThreadingHTTPServer(("127.0.0.1", 0), Form) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for i in range(args.repeat):
            with tempfile.TemporaryDirectory(prefix="infinite-live-") as root:
                folder = Path(root)
                tasks = cases(folder, server, i, args.unseen)
                cmd = [Path(args.cli).resolve(), "--state", root, "host"]
                with subprocess.Popen(cmd, env=env, cwd=root, stdin=-1, stdout=-1, text=True) as p:
                    timer = threading.Timer(240, p.kill)
                    timer.start()
                    try:
                        if json.loads(p.stdout.readline())["type"] != "ready":
                            raise RuntimeError("Host did not start")
                        for task in tasks:
                            row = run(p, folder, task, args.model)
                            rows.append(row)
                            if row["status"] == "error":
                                raise RuntimeError("Stopping after error")
                    finally:
                        if p.poll() is None:
                            p.stdin.write('{"type":"quit"}\n')
                            p.stdin.flush()
                        try:
                            p.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            p.kill()
                            raise
                        finally:
                            timer.cancel()
        server.shutdown()
    results = {k: stats([r for r in rows if r["provider"] == k]) for k in sorted({r["provider"] for r in rows})}
    print(results)
    args.out.write_text(json.dumps(dict(macOS=platform.mac_ver()[0], arch=platform.machine(),
                                       summary=results, runs=rows), indent=2)+"\n")
    return int(any(not r["passed"] or r["screen_attempts"] or r["failures"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
