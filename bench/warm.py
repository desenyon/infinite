"""Repeat local operations on a single bundled host, without any credentials."""
import json
from pathlib import Path
import subprocess
import tempfile
import time

from bench.live import Form, ThreadingHTTPServer, cases, run, stats


def measure(cli: Path, count=12):
    with tempfile.TemporaryDirectory() as root, ThreadingHTTPServer(("127.0.0.1", 0), Form) as server:
        folder = Path(root)
        tasks = cases(folder, server, 0)[:2]
        env = {"HOME": root, "INFINITE_HOME": root, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        with subprocess.Popen([cli, "--state", root, "host"], env=env, cwd=root,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
            try:
                if json.loads(p.stdout.readline())["type"] != "ready":
                    raise RuntimeError("Host did not start")
                time.sleep(1)
                rows = []
                for _ in range(count):
                    for task in tasks:
                        rows.append(run(p, folder, task, "auto"))
                    (folder / "archive.txt").unlink()
            finally:
                p.stdin.write('{"type":"quit"}\n')
                p.stdin.flush()
    if any(not r["passed"] or r["provider"] != "native" or r["calls"] for r in rows):
        raise RuntimeError("Native benchmark failed")
    summary = {k: stats([r for r in rows if r["case"] == k]) for k in ("lines", "copy")}
    return dict(summary=summary, ms={k: [r["ms"] for r in rows if r["case"] == k] for k in summary})


if __name__ == "__main__":
    result = measure(Path("app/build/preview/Infinite.app/Contents/Resources/runtime/infinite").resolve())
    print(json.dumps(result, indent=2))
