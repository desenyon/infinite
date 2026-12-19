import json
import subprocess
import sys


def test_mcp_roundtrip(tmp_path):
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "run", "arguments": {"commands": "$ echo hi\n$ seq 1 3000 | wc -l"}}},
    ]
    p = subprocess.run([sys.executable, "-m", "infinite.cli", "mcp"], input="\n".join(map(json.dumps, reqs)) + "\n",
                       capture_output=True, text=True, timeout=60, cwd=tmp_path)
    out = [json.loads(l) for l in p.stdout.splitlines()]
    assert [o["id"] for o in out] == [1, 2, 3]
    assert out[0]["result"]["serverInfo"]["name"] == "infinite"
    tools = out[1]["result"]["tools"]
    assert len(tools) == 1 and tools[0]["name"] == "run"
    text = out[2]["result"]["content"][0]["text"]
    assert text.startswith("[1] hi") and "3000" in text
