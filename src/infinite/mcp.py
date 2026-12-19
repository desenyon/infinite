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
        text.append(("verified " if r.verified else "") + f"[{i}{'' if r.ok else ' ✗'}] {r.text}")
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


def object_specs():
    from .tools.objects import VERBS
    return [
        {"name": "objects", "description": "Observe live objects and discover supported operations.",
         "inputSchema": {"type": "object", "required": ["kind"], "additionalProperties": False,
                         "properties": {"kind": {"enum": list(VERBS)},
                                        "query": {"type": "string", "description": "Directory, name or event date"}}}},
        {"name": "object", "description": "Use a session handle. Interactive approvals are unavailable via MCP.",
         "inputSchema": {"type": "object", "required": ["ref", "verb"], "additionalProperties": False,
                         "properties": {"ref": {"type": "string", "pattern": "^@[0-9]+$"},
                                        "verb": {"enum": ["lines", "copy", "read"]},
                                        "value": {"type": "string", "description": "Copy destination"}}}},
    ]


def object_call(reg, name, params):
    import shlex
    keys = ["kind", "query"] if name == "objects" else ["ref", "verb", "value"]
    if set(params) - set(keys) or any(not isinstance(v, str) or "\\n" in v for v in params.values()):
        raise ValueError("Expected single-line object arguments")
    if name == "object" and params.get("verb") not in ("read", "lines", "copy"):
        raise ValueError("Operation requires an interactive client")
    args = [params[k] for k in keys if k in params]
    result = reg.execute(dsl.Action(name, args, shlex.join(args), raw=shlex.join([name, *args])))
    return {"content": [{"type": "text", "text": result.text}], "isError": not result.ok,
            "structuredContent": {**result.data, "verified": result.verified, "result": result.text}}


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
                    "instructions": "Use objects first. Use run only for unsupported operations.",
                })
            elif method == "ping":
                _reply(id_, {})
            elif method == "tools/list":
                _reply(id_, {"tools": [*object_specs(), tool_spec(reg)]})
            elif method == "tools/call":
                if params.get("name") in ("objects", "object"):
                    try:
                        _reply(id_, object_call(reg, params["name"], params.get("arguments") or {}))
                    except (TypeError, ValueError, KeyError) as e:
                        _reply(id_, error={"code": -32602, "message": str(e)})
                    continue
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
