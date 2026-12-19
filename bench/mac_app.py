"""Opt-in live SwiftUI test. Quit Infinite first. Uses disposable tasks and state."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time


def main(app):
    binary = app / "Contents/MacOS/Infinite"
    runtime = app / "Contents/Resources/runtime/infinite"
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
    if os.getenv("INFINITE_POLICY"):
        raise RuntimeError("An environment policy would override the fixture restrictions")
    with tempfile.TemporaryDirectory(prefix="infinite-ui-") as root:
        folder = Path(root)
        (folder / "handoff.txt").write_text("Previous shift: Kai\nCurrent shift: Maya\nNext shift: Bo\n")
        # Give the host its own traces and additional restrictions without moving the account.
        rule = r"\A(?!(?:lines handoff\.txt|read handoff\.txt(?: \d*:\d*)?)\Z)"
        (folder / "policy.toml").write_text("[commands]\ndeny = " + json.dumps([rule]) + "\n")
        launcher = folder / "host"
        launcher.write_text("#!/bin/sh\nexec " + shlex.join([str(runtime), "--state", root]) + ' "$@"\n')
        launcher.chmod(0o700)
        env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "INFINITE_HOME", "TMPDIR")}
        env.update(INFINITE_BIN=str(launcher), SHELL="/usr/bin/false")
        args = [binary, "-provider", "chatgpt", "-model.chatgpt", "auto", "-workdir", root,
                "-shareWindow", "NO", "-allowPointer", "NO", "-allowCode", "NO", "-launchedBefore", "YES",
                "--run", "count lines in handoff.txt", "--follow",
                "Read handoff.txt and return only the name of the current shift owner."]
        start = time.monotonic()
        with subprocess.Popen(args, env=env, cwd=root, stderr=subprocess.DEVNULL) as app_process:
            try:
                while time.monotonic() - start < 50 and app_process.poll() is None:
                    time.sleep(.1)
                    runs = {}
                    for file in (folder / "runs").glob("*.jsonl"):
                        data = file.read_text()
                        if not data.endswith("\n"):
                            continue
                        events = list(map(json.loads, data.splitlines()))
                        if events[-1]["type"] == "end":
                            runs[events[0]["provider"]] = events
                    if len(runs) == 2:
                        native, plan = runs["native"], runs["chatgpt"]
                        if not (native[-1]["answer"].startswith("3 lines") and native[-1]["steps"] == 0
                                and any(e["type"] == "follow_up" for e in plan)
                                and all(events[-1]["status"] == "done" for events in runs.values())
                                and plan[-1]["steps"] == 1 and plan[-1]["answer"].strip() == "Maya" and plan[-1]["cost"] is None):
                            for events in runs.values():
                                print([e["type"] for e in events], events[-1]["status"])
                            raise AssertionError("Incorrect native or subscription outcome")
                        print(json.dumps({"launch_to_followup_s": round(time.monotonic()-start, 2),
                                          "calls": plan[-1]["steps"], "usage": plan[-1]["usage"]}))
                        return
                if app_process.poll() == os.EX_TEMPFAIL:
                    raise RuntimeError("Quit the running Infinite before this isolated launch test.")
                raise RuntimeError("App exited early or timed out")
            finally:
                if app_process.poll() is None:
                    app_process.terminate()
                    try:
                        app_process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        app_process.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--app", type=Path, default=Path("app/build/Infinite.app"))
    main(parser.parse_args().app.resolve())
