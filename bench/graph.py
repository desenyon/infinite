"""Warm list latency and prompt size for a large local directory."""
import statistics
import tempfile
import time
from pathlib import Path

from infinite import dsl, prompts, tokens
from infinite.tools import Context, Registry, default_toolsets, objects


def _time_query(reg, command, iterations, expected):
    samples = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        observed = reg.execute(command)
        samples.append((time.perf_counter_ns() - start) / 1e6)
        assert observed.verified and observed.data == expected
    return statistics.median(samples)


def measure():
    with tempfile.TemporaryDirectory() as root:
        for i in range(3000):
            (Path(root) / f"invoice-{i:04}.csv").touch()
        reg = Registry(default_toolsets(), Context(cwd=root))
        action = dsl.parse("objects files", reg.commands()).actions[0]
        try:
            result = reg.execute(action)
            samples = []
            for _ in range(150):
                start = time.perf_counter_ns()
                listing = reg.execute(action)
                elapsed = (time.perf_counter_ns() - start) / 1e6
                assert listing.data == result.data and len(listing.data["items"]) == 50 and listing.data["more"]
                samples.append(elapsed)
            next_page = dsl.parse("objects files --after " + result.data["after"], reg.commands()).actions[0]
            page = reg.execute(next_page)
            assert page.verified and len(page.data["items"]) == 50
            assert not {r["ref"] for r in result.data["items"]}.intersection(r["ref"] for r in page.data["items"])
            target = page.data["items"][-1]
            # Page summaries must operate on precisely the last 50 observed
            # handles, including when they represent only part of a directory.
            aggregate = objects.resolve_request("Total size of the listed files")
            summary_ms = _time_query(reg, aggregate, 60, dict(count=50, more=True, bytes=0))
            summary_tokens = tokens.count(reg.execute(aggregate).text)
            find = dsl.parse("objects files --name " + target["name"], reg.commands()).actions[0]
            expected = dict(items=[target], more=False)
            search_ms = _time_query(reg, find, 30, expected)
            # For this corpus the full name has exactly one substring match.
            # Unambiguous filename requests can skip the fragment scan.
            named = objects.resolve_request("Find the file named " + target["name"])
            named_ms = _time_query(reg, named, 30, expected)
            found = reg.execute(named)
            # Validate the handle observed in the timed path. A stale version
            # must fail closed until the graph has observed the change.
            row = result.data["items"][0]
            lines = dsl.parse(f"object {row['ref']} lines", reg.commands()).actions[0]
            assert reg.execute(lines).text.startswith("0 lines")
            (Path(root) / row["name"]).write_text("first\nsecond\n")
            assert not reg.execute(lines).ok
            refresh = reg.execute(action)
            assert row in refresh.data["items"]
            observed = reg.execute(lines)
            assert observed.verified and observed.text.startswith("2 lines")
            return dict(median_ms=statistics.median(samples), p95_ms=sorted(samples)[142],
                        find_median_ms=search_ms, find_tokens=tokens.count(found.text),
                        named_median_ms=named_ms, summary_median_ms=summary_ms, summary_tokens=summary_tokens,
                        chars=len(result.text), estimated_tokens=tokens.count(result.text),
                        system_tokens=tokens.count(prompts.system(reg.prompt_docs())))
        finally:
            reg.close()


if __name__ == "__main__":
    print(measure())
