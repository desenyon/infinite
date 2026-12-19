"""Exercise a warm, isolated Infinite host with 30 five-turn graph conversations."""
import json
import math
import re
import statistics
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from bench.live import collect

TASKS = (
    ("list", "List files", "invoice-"),
    ("count", "How many files were shown?", "50 files"),
    ("next", "Show me the next page of files.", "invoice-"),
    ("size", "Total size of the listed files", "50 bytes"),
    ("named", "Find the file named invoice-2525.csv", "invoice-2525.csv"),
)


def measure(cli: Path, count=30):
    samples = {case: [] for case, _, _ in TASKS}
    with tempfile.TemporaryDirectory(prefix="infinite-graph-") as root:
        folder = Path(root) / "work"
        folder.mkdir()
        for i in range(3000):
            (folder / f"invoice-{i:04d}.csv").write_bytes(b"1")
        env = {"HOME": root, "INFINITE_HOME": root, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        started = time.perf_counter_ns()
        with subprocess.Popen([cli.resolve(), "--state", root, "host"], env=env, cwd=root,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
            def send(**msg):
                p.stdin.write(json.dumps(msg) + "\n")
                p.stdin.flush()

            deadline = threading.Timer(45, p.kill)
            deadline.start()
            try:
                if json.loads(p.stdout.readline())["type"] != "ready":
                    raise RuntimeError("Host did not start")
                ready = time.perf_counter_ns()
                # A separate thread imports the macOS bridge and probes local providers after ready.
                # Time it separately so a single startup does not dominate the upper percentiles.
                for line in p.stdout:
                    if json.loads(line)["type"] == "providers":
                        break
                else:
                    raise RuntimeError("Host closed during warm-up")
                warm = time.perf_counter_ns()
                for _ in range(count):
                    seen = set()
                    for case, question, expected in TASKS:
                        start = time.perf_counter_ns()
                        send(type="start", task=question, provider="native", cwd=str(folder),
                             mode="confirm", follow_up=case != "list", allow_pointer=False, allow_code=False)
                        events = list(collect(p, send))
                        elapsed = (time.perf_counter_ns() - start) / 1e6
                        end = next(e for e in events if e["type"] == "finish")
                        if any(e["type"] in ("step", "ask", "approval") or
                               e["type"] == "action" and e["command"].startswith("screen ") or
                               e["type"] == "result" and not e["ok"] for e in events):
                            raise RuntimeError(f"{case} took an unexpected route")
                        if (end["status"] != "done" or end["cost"] != 0 or end["usage"]["input"]
                                or end["usage"]["output"] or expected not in end["answer"]):
                            raise RuntimeError(f"Incorrect answer or model use for {case}")
                        if case in ("list", "next"):
                            names = set(re.findall(r"invoice-\d{4}\.csv", end["answer"]))
                            if len(names) != 50 or not names.isdisjoint(seen):
                                raise RuntimeError("Unexpected page overlap or size")
                            seen.update(names)
                        samples[case].append(elapsed)
            finally:
                if p.poll() is None:
                    send(type="quit")
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    raise
                finally:
                    deadline.cancel()
    return dict(ready_ms=round((ready - started) / 1e6, 2), warm_ms=round((warm - started) / 1e6, 2),
                turns={case: dict(n=count, median_ms=round(statistics.median(values), 3),
                                  p95_ms=round(sorted(values)[math.ceil(0.95 * count) - 1], 3))
                       for case, values in samples.items()})


if __name__ == "__main__":
    print(json.dumps(measure(Path("app/build/Infinite.app/Contents/Resources/runtime/infinite")), indent=2))
