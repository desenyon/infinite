import os
import json
import subprocess
import sys


def test_mcp_roundtrip(tmp_path):
    (tmp_path / "file.txt").write_text("one")
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "run", "arguments": {"commands": "$ echo hi\n$ seq 1 3000 | wc -l"}}},
        {"jsonrpc":"2.0","id":4,"method":"tools/call",
         "params":{"name":"objects","arguments":{"kind":"files"}}},
        {"jsonrpc":"2.0","id":5,"method":"tools/call",
         "params":{"name":"object","arguments":{"ref":"@1", "verb":"lines"}}},
    ]
    p = subprocess.run([sys.executable, "-m", "infinite.cli", "mcp"], input="\n".join(map(json.dumps, reqs)) + "\n",
                       capture_output=True, text=True, timeout=60, cwd=tmp_path,
                       env={**os.environ, "INFINITE_ALLOW_CODE": "1"})
    out = [json.loads(l) for l in p.stdout.splitlines()]
    assert [o["id"] for o in out] == [1, 2, 3, 4, 5]
    assert out[0]["result"]["serverInfo"]["name"] == "infinite"
    tools = out[1]["result"]["tools"]
    assert [t["name"] for t in tools] == ["objects", "object", "run"]
    node = out[3]["result"]["structuredContent"]["items"][0]
    assert node["ref"] == "@1" and "lines" in node["verbs"]
    assert out[4]["result"]["structuredContent"]["verified"]
    text = out[2]["result"]["content"][0]["text"]
    assert text.startswith("[1] hi") and "3000" in text
