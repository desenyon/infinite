"""`infinite demo`: a scripted session against a generated workspace, no API key needed.

The model replies are scripted and streamed at a realistic pace; every command really runs, so
the observation sizes, compression and timings shown are real. Token usage of the scripted model
is estimated (provider shows as "demo").
"""
from __future__ import annotations

import os
import random
import tempfile

from .providers.fake import Fake

SCRIPT = [
    "# survey first\nls . 2\n$ du -ah logs | sort -h | tail -3",
    "$ cat logs/api.log\n$ grep -c ERROR logs/*.log",
    "$ cat logs/missing.log\n$ echo this never runs\n$ echo nor this",
    "$ grep -h ERROR logs/*.log | sed -E 's/^[^]]*] //; s/ req=.*//' | sort | uniq -c | sort -rn | head -4",
    "write report.md <<E\n# Error report\n\n| count | error |\n|---|---|\n| 412 | db: connection timeout |\n"
    "| 97 | auth: token expired |\n| 31 | s3: slow down |\n\nRoot cause: connection pool exhausted under burst load.\nE\n"
    "$ wc -l report.md",
    "done wrote report.md — 3 error classes; db timeouts dominate (412)",
]


def workspace() -> str:
    root = tempfile.mkdtemp(prefix="infinite-demo-")
    os.makedirs(os.path.join(root, "logs"))
    rng = random.Random(7)
    kinds = [("INFO", "request ok path=/v1/items status=200")] * 40 + [("WARN", "slow query 812ms")] * 3
    errors = [("ERROR", "db: connection timeout")] * 412 + [("ERROR", "auth: token expired")] * 97 + \
             [("ERROR", "s3: slow down")] * 31
    for name, n in (("api.log", 18_000), ("worker.log", 6_000)):
        lines = []
        pool = kinds * 30 + (errors if name == "api.log" else errors[:0])
        for i in range(n):
            lvl, msg = rng.choice(kinds) if i % 37 else (errors.pop() if errors else rng.choice(kinds))
            lines.append(f"2026-12-18T09:{i // 600 % 60:02d}:{i // 10 % 60:02d}Z [{lvl}] {msg} req={rng.getrandbits(40):010x}")
        with open(os.path.join(root, "logs", name), "w") as f:
            f.write("\n".join(lines) + "\n")
        del pool
    with open(os.path.join(root, "README.md"), "w") as f:
        f.write("# checkout-service\nLogs from last night's incident are in logs/.\n")
    return root


def provider(pace: float = 0.012) -> Fake:
    p = Fake(SCRIPT, chunk=5, delay=pace)
    p.name, p.model = "demo", "scripted-demo"
    return p


TASK = "Last night's incident: find which errors dominate the logs and write report.md with counts."
