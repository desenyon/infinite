"""Verify the ad-hoc app from an isolated temporary home, outside the source tree."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

app = Path(sys.argv[1]).resolve()
runtime = app / "Contents/Resources/runtime"
subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    env = {"HOME": temp, "INFINITE_HOME": str(folder / ".state"), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
    (folder / "sample.txt").write_text("first\nsecond")
    cli = runtime / "infinite"
    result = subprocess.run([cli, "run", "count lines in sample.txt"], env=env, cwd=temp, text=True,
                            capture_output=True, check=True, timeout=10)
    assert "2 lines" in result.stdout
    payload = json.dumps({"id": 1, "method": "tools/list"})
    mcp = subprocess.run([cli, "mcp"], input=payload + "\n", capture_output=True, env=env, cwd=temp,
                         text=True, check=True, timeout=10)
    assert {t["name"] for t in json.loads(mcp.stdout)["result"]["tools"]} == {"objects", "object", "run"}
    host = subprocess.run([cli, "host"], input='{"type":"ping"}\n{"type":"quit"}\n', capture_output=True,
                          env=env, cwd=temp, text=True, check=True, timeout=10)
    events = [json.loads(line)["type"] for line in host.stdout.splitlines()]
    assert events[0] == "ready" and "pong" in events
    # Use invalid coordinates so even a broken gate cannot target a live control.
    command = "screen click invalid invalid"
    direct = subprocess.run([cli, "exec", "--yolo", "--allow-pointer", command],
                            input="", env=env, cwd=temp, text=True, capture_output=True, timeout=10)
    assert direct.returncode == 1 and "disabled" in direct.stdout
    blocked = [command, "screen fallback Missing", "$ echo test", "web eval 1"]
    messages = [json.dumps({"id": i, "method": "tools/call", "params": {
        "name": "run", "arguments": {"commands": cmd}}}) for i, cmd in enumerate(blocked, 1)]
    mcp = subprocess.run([cli, "mcp"], input="\n".join(messages) + "\n", cwd=temp, text=True,
                         capture_output=True, env={**env, "INFINITE_YOLO": "1"}, check=True, timeout=10)
    replies = [json.loads(line)["result"] for line in mcp.stdout.splitlines()]
    assert len(replies) == len(blocked) and all(r["isError"] and "disabled" in r["content"][0]["text"] for r in replies)
    print("Verified signature, native CLI, MCP, host and unattended control restrictions")
