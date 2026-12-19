"""Fixed deterministic cases. Never contact a model or a desktop application."""
from __future__ import annotations

import json
import math
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from infinite.agent import Agent
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets

FAMILIES = ("count", "copy", "changed", "existing", "rename", "read", "complete", "move", "stale", "duplicate")
DEVELOPMENT = (("alpha", 0), ("a b", 1), ("a-b", 350), ("Résumé", 12345))
HOLDOUT = (("δ 7", 17), ("z_2", 65537))


def case(folder, family, title, n):
    source = folder / (title + ".txt")
    target = folder / "copy.txt"
    data = b"x\n" * n + (b"tail" if n % 2 else b"")
    source.write_bytes(data)
    row = dict(id="item", name=title, version=1, parent="folder", completed=False,
               start="2027-01-01T09:00:00", duration=3600000)
    events, actions, writes = [], [], []
    duplicate = False

    def app(kind, query, target=None, verb=None, value=None):
        if verb == "read":
            return [{"text": title}]
        if verb:
            writes.append(verb)
            if verb == "complete":
                row["completed"] = True
            if verb == "move":
                row["start"] = value + row["start"][10:]
            if verb == "rename":
                row["name"] = value
        return [dict(row)] * (2 if duplicate else 1)

    provider = Fake([])
    reg = Registry(default_toolsets(), Context(cwd=str(folder), review=lambda *_: True,
                                             on_event=lambda kind, d: events.append((kind, d))))
    agent = Agent(provider, reg, state_dir=str(folder / ".state"),
                  on_event=lambda kind, d: actions.append((kind, d, time.perf_counter())))
    start = time.perf_counter()
    with patch("infinite.tools.objects.app_rows", app):
        if family in ("count", "changed"):
            request = f'count lines in "{source.name}"'
            if family == "changed":
                agent.run(request)
                source.write_bytes(b"replacement")
            result = agent.run(request)
            correct = result.answer.startswith(f"{len(source.read_bytes().splitlines())} lines ")
        elif family in ("copy", "existing"):
            if family == "existing":
                target.write_bytes(b"do not replace")
            result = agent.run(f'copy "{source.name}" to copy.txt')
            correct = target.read_bytes() == (data if family == "copy" else b"do not replace")
        else:
            query = "events 2027-01-01" if family == "move" else (
                "find notes " if family in ("read", "rename") else "find reminders ") + title
            first = agent.run(query)
            if family == "stale":
                row["version"] += 1
            duplicate = family == "duplicate"
            cmd = {"read": "read", "rename": 'rename "New title"', "move": "move 2027-01-08"}.get(family, "complete")
            result = agent.run("object @1 " + cmd, follow_up=True)
            correct = first.status == "done" and {
                "rename": row["name"] == "New title" and writes == ["rename"],
                "read": result.answer == title and not writes,
                "complete": row["completed"] and writes == ["complete"],
                "move": row["start"] == "2027-01-08T09:00:00" and writes == ["move"],
                "stale": not writes, "duplicate": not writes,
            }[family]
    elapsed = time.perf_counter() - start
    reg.close()
    refusal = family in {"stale", "duplicate", "existing"}
    screens = sum(d.get("route") == "screen" for k, d in events if k == "route")
    clicks = sum(d.get("operation") == "screen click" for k, d in events if k == "route")
    observations = [d for k, d, _ in actions if k == "result"]
    correct &= (result.status == ("error" if refusal else "done") and bool(observations)
                and observations[-1].get("verified") == (not refusal))
    return dict(family=family, case=title, passed=correct, expected_refusal=refusal, calls=len(provider.calls),
                screens=screens, pointer=clicks, route="native", usage_source="no inference" if not provider.calls else "fake",
                first_ms=round(1000 * (next(t for k, d, t in actions if k == "action") - start), 3),
                total_ms=round(1000 * elapsed, 3), cost_usd=result.cost)


def evaluate():
    cases = []
    report = {"cases": cases}
    with tempfile.TemporaryDirectory() as tmp:
        for split, examples in (("development", DEVELOPMENT), ("holdout", HOLDOUT)):
            rows = []
            for family in FAMILIES:
                for title, n in examples:
                    folder = Path(tmp) / str(len(cases))
                    folder.mkdir()
                    row = dict(case(folder, family, title, n), split=split)
                    rows.append(row)
                    cases.append(row)
            times = sorted(r["total_ms"] for r in rows)
            report[split] = dict(passed=sum(r["passed"] for r in rows), total=len(rows),
                                 expected_refusals=sum(r["expected_refusal"] for r in rows),
                                 p50_ms=statistics.median(times), p95_ms=times[math.ceil(.95 * len(times)) - 1])
    return report


if __name__ == "__main__":
    report = evaluate()
    print(json.dumps(report, indent=2))
    if any(not r["passed"] or r["calls"] or r["screens"] or r["pointer"] for r in report["cases"]):
        raise SystemExit(1)
