"""MCP stdio server: gives any agent host (Claude Code, Codex, Cursor, Zed…) Infinite's tools.

One tool, `run`, takes a batch of protocol commands. A host pays for one small schema instead of
dozens, gets compressed/diffed observations, and keeps a persistent shell, AX id map and browser.
"""
from __future__ import annotations

import json
import os
import sys

from . import __version__, dsl
from .tools import Context, Registry, default_toolsets

PROTOCOL = """Execute commands, one per line (batch freely; a failure stops the batch). Results return as [1], [2]…
`$ CMD` runs bash in a persistent session. Others:
"""


def _reply(id_, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": id_}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def tool_spec(reg: Registry) -> dict:
    return {
        "name": "run",
        "description": PROTOCOL + reg.prompt_docs(),
        "inputSchema": {
            "type": "object",
            "properties": {"commands": {"type": "string", "description": "newline-separated commands"}},
            "required": ["commands"],
        },
    }


def call(reg: Registry, commands: str) -> dict:
    parsed = dsl.parse(commands, reg.commands())
    content: list[dict] = []
    text: list[str] = []
    is_error = False
    if not parsed.actions:
        return {"content": [{"type": "text", "text": "no commands parsed"}], "isError": True}
    for i, a in enumerate(parsed.actions, 1):
        if a.name in ("done", "ask"):
            continue
        r = reg.execute(a)
        text.append(f"[{i}{'' if r.ok else ' ✗'}] {r.text}")
        for img in r.images:
            content.append({"type": "image", "data": img.data_b64, "mimeType": img.media_type})
        if not r.ok:
            left = len(parsed.actions) - i
            if left:
                text.append(f"[batch stopped; {left} later command(s) not run]")
            is_error = True
            break
    content.insert(0, {"type": "text", "text": "\n".join(text)})
    return {"content": content, "isError": is_error}


def serve():
    yolo = os.environ.get("INFINITE_YOLO") == "1"
    from .policy import Policy

    policy = Policy.effective(".infinite")
    def approve(cmd):
        return yolo and not (policy and policy.verdict(cmd))

    reg = Registry(default_toolsets(), Context(approve=approve, policy=policy))
    for name in filter(None, os.environ.get("INFINITE_TOOLSETS", "").split(",")):
        reg.load([name.strip()])
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                _reply(None, error={"code": -32700, "message": "parse error"})
                continue
            id_, method, params = msg.get("id"), msg.get("method", ""), msg.get("params") or {}
            if id_ is None:  # notification
                continue
            if method == "initialize":
                _reply(id_, {
                    "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "infinite", "version": __version__},
                    "instructions": "Prefer `run` with batched commands; observations are compressed and diffed.",
                })
            elif method == "ping":
                _reply(id_, {})
            elif method == "tools/list":
                _reply(id_, {"tools": [tool_spec(reg)]})
            elif method == "tools/call":
                if params.get("name") != "run":
                    _reply(id_, error={"code": -32602, "message": f"unknown tool {params.get('name')}"})
                    continue
                try:
                    _reply(id_, call(reg, (params.get("arguments") or {}).get("commands", "")))
                except Exception as e:
                    _reply(id_, {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True})
            else:
                _reply(id_, error={"code": -32601, "message": f"method not found: {method}"})
    finally:
        reg.close()
