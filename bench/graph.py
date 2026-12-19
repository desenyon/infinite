"""Warm list latency and prompt size for a large local directory."""
import statistics
import tempfile
import time
from pathlib import Path

from infinite import dsl, prompts, tokens
from infinite.tools import Context, Registry, default_toolsets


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
                        chars=len(result.text), estimated_tokens=tokens.count(result.text),
                        system_tokens=tokens.count(prompts.system(reg.prompt_docs())))
        finally:
            reg.close()


if __name__ == "__main__":
    print(measure())
