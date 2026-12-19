"""Offline audit probes. Run from the repo with .venv/bin/python bench/audit.py.

These describe behavior at a revision, including regressions. They never use a model account.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from infinite import compress, dsl, tokens
from infinite.agent import Agent, Limits
from infinite.host import Host
from infinite.macros import MacroStore
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets
from infinite.tools.shell import Shell


def samples(n, fn):
    ms = []
    for _ in range(n):
        start = time.perf_counter()
        fn()
        ms.append(round((time.perf_counter() - start) * 1000, 3))
    return {"median_ms": statistics.median(ms), "samples_ms": ms}


@contextmanager
def demo_process():
    with subprocess.Popen([sys.executable, "-m", "infinite.cli", "host"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        timeout = threading.Timer(30, proc.kill)
        timeout.start()
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.communicate('{"type":"quit"}\n', timeout=31)
            timeout.cancel()


def host_demo(wait_for_probes=False):
    # One new interpreter per trial. No AX context or model warm-up.
    ready, first, finish, errors = [], [], [], []
    for _ in range(11):
        start = time.perf_counter()
        with demo_process() as proc:
            msg = json.loads(proc.stdout.readline())
            assert msg["type"] == "ready"
            ready.append(round((time.perf_counter() - start) * 1000, 3))
            if wait_for_probes:
                while json.loads(proc.stdout.readline())["type"] != "providers":
                    pass
            start = time.perf_counter()
            print('{"type":"start","provider":"demo","pace":0,"toolsets":""}', file=proc.stdin, flush=True)
            seen = False
            for line in proc.stdout:
                msg = json.loads(line)
                elapsed = round((time.perf_counter() - start) * 1000, 3)
                if msg["type"] == "action" and not seen:
                    first.append(elapsed)
                    seen = True
                if msg["type"] == "finish":
                    assert msg["status"] == "done" and seen
                    finish.append(elapsed)
                    break
                if msg["type"] == "error":
                    errors.append(msg["message"])
                    break
    assert len(finish) + len(errors) == len(ready)
    metrics = {k: {"median_ms": statistics.median(v) if v else None, "samples_ms": v}
               for k, v in (("spawn_to_ready", ready), ("start_to_action", first), ("start_to_finish", finish))}
    return dict(**metrics, errors=errors)


def hot_paths(root):
    result = {}
    shell = Shell(str(root))
    try:
        for mib in (1, 2, 4):
            size = mib * 1024**2

            def read_bytes():
                data, code, timeout = shell.run(f"head -c {size} /dev/zero")
                assert code == 0 and not timeout and len(data) == size

            result[f"shell_{mib}MiB_before_compression"] = samples(5, read_bytes)
    finally:
        shell.close()

    store = MacroStore(str(root / "templates"))
    for i in range(1000):
        store.save(f"task{i}", f"task{i} {{number1}}", ["$ echo {number1}"], {"number1": "number"})
        if i + 1 in (100, 1000):
            start = time.perf_counter()
            assert not store.match("unrelated request")
            result[f"cold_miss_{i+1}_templates"] = dict(median_ms=round((time.perf_counter()-start)*1000, 3))
            result[f"miss_{i+1}_templates"] = samples(7, lambda: store.match("unrelated request"))

    def parse_prefixes():
        buf = ""
        for _ in range(200):
            buf += "read foo\n"
            dsl.parse(buf, {"read"})

    result["parse_200_prefixes"] = samples(7, parse_prefixes)
    def incremental():
        parser = dsl.StreamParser({"read"})
        assert sum(len(parser.feed("read foo\n")) for _ in range(200)) == 200

    result["parse_200_incremental"] = samples(7, incremental)
    result["parse_200_once"] = samples(7, lambda: dsl.parse("read foo\n" * 200, {"read"}))
    return result


def outcomes(root):
    results = {}
    reg = Registry(default_toolsets(), Context(cwd=str(root)))
    try:
        for key, limits in [("token_cap_1", Limits(max_tokens=1)), ("usd_cap_0.01", Limits(max_cost=0.01))]:
            fake = Fake(["done ok"])
            os.environ["INFINITE_PRICE"] = "1000,1000,1000,1000"  # illustrative, not a vendor rate
            run = Agent(fake, reg, limits=limits, state_dir=str(root)).run("example")
            del os.environ["INFINITE_PRICE"]
            results[key] = dict(status=run.status, calls=len(fake.calls),
                                tokens=run.usage.prompt + run.usage.output, synthetic_usd=run.cost)

        store = MacroStore(str(root / "replay"))
        agent = Agent(Fake(["$ cat source.txt", "write summary.txt <<E\nblue\nE", "done saved",
                           "$ cat source.txt", "write summary.txt <<E\ngreen\nE", "done saved"]),
                      reg, macros=store, state_dir=str(root))
        task = "write the current color to the summary"
        for color in ("blue", "green"):
            (root / "source.txt").write_text(color)
            run = agent.run(task)
            results[f"source_{color}"] = dict(status=run.status, replay=run.replayed,
                                             saved=(root / "summary.txt").read_text().strip())
        (root / "long.txt").write_text("a" * 100_000)
        obs = reg.execute(dsl.parse("read long.txt 1:1", reg.commands()).actions[0])
        results["one_long_line"] = dict(budget=reg.ctx.result_budget, estimated_tokens=tokens.count(obs.text))
        results["compressed_statuses"] = compress.compress("status 200\nstatus 503\nstatus 200")
    finally:
        reg.close()

    out = io.StringIO()
    host = Host(out=out, state_dir=str(root), make_provider=lambda msg: Fake(["done first", "done second"]))
    for follow in (False, True):
        host.handle(dict(type="start", cwd=str(root), task="example", provider="fake", no_macros=True,
                         mode="confirm" if follow else "auto", max_tokens=1 if follow else 10000,
                         toolsets="", follow_up=follow))
        host.worker.join(10)
        assert not host.busy
    results["follow_up"] = dict(requested_tokens=1, active_tokens=host.agent.limits.max_tokens)
    host.end_session()
    return results


def web_follow_up(root):
    if not importlib.util.find_spec("playwright"):
        return {"skipped": "playwright unavailable"}
    url = (ROOT / "tests/fixtures/form.html").as_uri()
    out = io.StringIO()
    fake = Fake([f"web open {url}", "done first", "web snap --full", "done next"])
    host = Host(out=out, state_dir=str(root), make_provider=lambda msg: fake)
    try:
        for follow in (False, True):
            host.handle(dict(type="start", cwd=str(root), task="example", provider="fake",
                             toolsets="", no_macros=True, follow_up=follow))
            host.worker.join(45)
            assert not host.busy
        return [dict(command=m["command"].split()[1], ok=m["ok"], signup="Create account" in m["text"],
                     error=None if m["ok"] else m["text"].split("error: ")[-1].splitlines()[0][:100])
                for m in map(json.loads, out.getvalue().splitlines()) if m["type"] == "result"]
    finally:
        host.end_session()


def main():
    # Optional tiktoken can download its vocabulary on first use. Keep the baseline comparable.
    if importlib.util.find_spec("tiktoken"):
        sys.exit("Run in a project environment without the optional tokens extra.")
    browser_cache = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / "Library/Caches/ms-playwright"))
    with tempfile.TemporaryDirectory(prefix="infinite-audit-") as tmp:
        root = Path(tmp)
        os.environ.clear()
        os.environ.update(HOME=tmp, TMPDIR=tmp, PATH="/usr/bin:/bin:/usr/sbin:/sbin",
                          INFINITE_HOME=str(root / "state"), PYTHONPATH=str(ROOT / "src"),
                          PLAYWRIGHT_BROWSERS_PATH=browser_cache)
        tempfile.tempdir = tmp
        print(json.dumps(dict(python=platform.python_version(), system=platform.system(),
                              macos=platform.mac_ver()[0], machine=platform.machine(),
                              encoder="o200k" if tokens._encoder() else "heuristic",
                              immediate=host_demo(), after_probes=host_demo(True), timings=hot_paths(root),
                              outcomes=outcomes(root), web_follow_up=web_follow_up(root)), indent=2))


if __name__ == "__main__":
    main()
