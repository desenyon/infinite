"""Session-scoped object references and verified non-interactive operations."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shlex
import stat
import tempfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from ..dsl import Action
from . import Context, Result, Tool, Toolset, UncertainEffect, UsageError

APPS = {"notes": "Notes", "reminders": "Reminders", "events": "Calendar"}
VERBS = {"files": ("lines", "copy"), "notes": ("read", "rename"),
         "reminders": ("complete",), "events": ("move",)}
READS = {"read", "lines"}


@dataclass(frozen=True)
class Node:
    kind: str
    query: str
    row: dict

    @property
    def key(self):
        return self.kind, self.row["parent"], self.row["id"]


class Graph:
    """Opaque handles stay stable inside a conversation. Never recycle an evicted ID."""

    def __init__(self):
        self.ids = {}
        self.nodes = OrderedDict()
        self.sequence = 0

    def observe(self, node):
        ref = self.ids.get(node.key)
        if not ref:
            self.sequence += 1
            ref = self.ids[node.key] = f"@{self.sequence}"
        else:
            self.nodes.move_to_end(ref)
        self.nodes[ref] = node
        if len(self.nodes) > 512:
            _, oldest = self.nodes.popitem(last=False)
            del self.ids[oldest.key]
        return ref


def graph(ctx):
    if "objects" not in ctx.state:
        ctx.state["objects"] = Graph()
    return ctx.state["objects"]


def _version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _file_row(path, name, parent, info):
    return {"id": path, "name": name, "parent": parent, "version": _version(info)}


def _file(path):
    return _file_row(str(path), path.name, str(path.parent), path.stat())


def file_op(ctx, node, verb, value):
    path = Path(node.row["id"])
    version = node.row["version"]

    def unchanged(stream):
        return _version(os.fstat(stream.fileno())) == version == _version(path.lstat())

    # Validate the actual descriptor before reading. A path-only check can
    # miss a replacement between inspection and open, including a FIFO.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or _version(info) != version:
        raise UsageError("source changed, refresh objects")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        if _version(os.fstat(f.fileno())) != version:
            raise UsageError("source changed, refresh objects")
        if verb == "lines":
            count = 0
            last = b""
            while chunk := f.read(1024 * 1024):
                if ctx.cancelled():
                    raise UsageError("cancelled")
                count += chunk.count(b"\n")
                last = chunk[-1:]
            if not unchanged(f):
                raise UsageError("source changed while counting")
            return f"{count + int(bool(last) and last != bytes([10]))} lines · {path.name}"
        dest = Path(value)
        if dest.exists() or dest.is_symlink():
            raise UsageError("destination already exists")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent) as stage:
            source = hashlib.sha256()
            while chunk := f.read(1024 * 1024):
                if ctx.cancelled():
                    raise UsageError("cancelled")
                source.update(chunk)
                stage.write(chunk)
            stage.flush()
            stage.seek(0)
            if hashlib.file_digest(stage, "sha256").digest() != source.digest():
                raise UsageError("copy mismatch")
            if ctx.cancelled() or not unchanged(f):
                raise UsageError("source changed or cancelled")
            os.link(stage.name, dest)
            if not os.path.samefile(stage.name, dest):
                raise UncertainEffect("destination changed")
    return f"Copied {path.name} → {dest} · contents match"


def app_rows(kind, query, target=None, verb=None, value=None):
    from . import script
    # A fixed JXA program. Values stay data, never interpolated into script statements.
    args = [APPS[kind], kind, query, target, verb, value]
    source = Path(__file__).with_name("objects.js").read_text()
    ok, text = script.run_osa(source + "\nJSON.stringify(objects.apply(null, " + json.dumps(args) + "))",
                              "JavaScript")
    if not ok:
        raise UsageError(text)
    return json.loads(text)


def _list(a, ctx):
    if not a.args or a.args[0] not in VERBS:
        raise UsageError()
    kind, *rest = a.args
    query = " ".join(rest)
    if kind == "files":
        folder = Path(ctx.cwd) / Path(query or ".").expanduser()
        rows = []
        # pathlib materializes the whole directory on older Python releases.
        parent = str(folder.resolve())
        with os.scandir(parent) as files:
            for entry in files:
                if entry.name.startswith(".") or not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    rows.append(_file_row(entry.path, entry.name, parent, info))
                    if len(rows) == 51:
                        break
    else:
        ctx.app_guard(APPS[kind])
        if kind == "events":
            datetime.date.fromisoformat(query)
        rows = app_rows(kind, query)
    lines, items = [], []
    index = graph(ctx)
    if rows:
        lines.append(f"{kind} [{', '.join(VERBS[kind])}]")
    for row in rows[:50]:
        ref = index.observe(Node(kind, query, row))
        item = {"ref": ref, "kind": kind, "name": row["name"], "verbs": list(VERBS[kind])}
        if "start" in row:
            item["start"] = row["start"]
        if "completed" in row:
            item["completed"] = row["completed"]
        items.append(item)
        label = json.encoder.encode_basestring(row["name"])
        detail = row.get("start", "completed" if row.get("completed") else "")
        lines.append(f"{ref} {label} {detail}".rstrip())
    if len(rows) > 50:
        lines.append("… first 50 only")
    return Result("\n".join(lines) or "(no objects)", observe=True, verified=True,
                  data=dict(items=items, more=len(rows) > 50))


def app_op(ctx, node, verb, value):
    kind, row = node.kind, node.row
    ctx.app_guard(APPS[kind])

    def current():
        found = app_rows(kind, node.query, row)
        if len(found) != 1 or Node(kind, "", found[0]).key != node.key:
            raise UsageError("missing or ambiguous object")
        return found[0]

    before = current()
    if before != row:
        raise UsageError("object changed, refresh objects")
    if verb == "read":
        return ctx.fit(app_rows(kind, node.query, row, verb)[0]["text"])[0]
    if verb == "move":
        value = datetime.date.fromisoformat(value).isoformat()
    if ctx.cancelled():
        raise UsageError("cancelled")
    try:
        app_rows(kind, node.query, row, verb, value)
        after = current()
    except Exception as e:
        raise UncertainEffect(str(e)) from e
    if verb == "move":
        verified = (after["start"] == value + before["start"][10:] and
                    after["duration"] == before["duration"])
    elif verb == "rename":
        verified = after["name"] == value
    else:
        verified = after["completed"] is True
    if not verified:
        raise UncertainEffect("The requested change could not be verified.")
    graph(ctx).observe(Node(kind, node.query, after))
    return f"{APPS[kind]} · {verb} · {after['name']} {after.get('start', '')}".strip()


def _act(a, ctx):
    if len(a.args) < 2:
        raise UsageError()
    ref, verb, *args = a.args
    node = graph(ctx).nodes.get(ref)
    if not node or verb not in VERBS[node.kind] or len(args) != int(verb in ("copy", "rename", "move")):
        raise UsageError("refresh objects and use one of the advertised operations")
    return execute(ctx, node, verb, args[0] if args else None, ref)


def execute(ctx, node, verb, value, ref=""):
    source = APPS.get(node.kind, node.kind)
    if node.kind in APPS:
        ctx.app_guard(source)
    ctx.signal("route", route=source, operation=verb, foreground=False)
    if verb == "copy":
        from .fs import destination
        dest = Path(ctx.cwd) / Path(value).expanduser()
        if dest.is_dir():
            dest /= node.row["name"]
        expected = destination(dest)
        value = str(dest)
        if expected[-1] is not None:
            raise UsageError("destination already exists")
    if ctx.policy_review or (verb not in READS and (ctx.confirm or node.kind in APPS)):
        detail = value or ""
        if verb == "move":
            old = datetime.datetime.fromisoformat(node.row["start"])
            new = datetime.datetime.combine(datetime.date.fromisoformat(value), old.time())
            duration = datetime.timedelta(milliseconds=node.row["duration"])
            detail = f"{old.isoformat()} – {(old+duration).isoformat()}\n→ {new.isoformat()} – {(new+duration).isoformat()}"
        ctx.require_review(f"{source} {ref} · {verb} {node.row['name']}\n{node.row['parent']}\n{detail}", "object")
    if verb == "copy" and destination(value) != expected:
        raise UsageError("destination changed during review")
    text = (file_op if node.kind == "files" else app_op)(ctx, node, verb, value)
    ctx.signal("evidence", route=source, operation=verb, detail=text if verb != "read" else "Read current note")
    return Result(text, observe=verb in READS, verified=True, replay="")


def _file_command(a, ctx):
    if len(a.args) != (2 if a.name == "copy" else 1):
        raise UsageError()
    path = Path(ctx.cwd) / Path(a.args[0]).expanduser()
    return execute(ctx, Node("files", "", _file(path)), a.name, a.args[-1])


def resolve_request(task: str) -> Action | None:
    """Only complete, unambiguous requests with explicit paths qualify."""
    path = r'(?:"[^"\n]+"|[\w./~@+-]+)'
    if "\n" in task:
        return None
    # Spoken requests often include sentence case and terminal punctuation.
    # Limit normalization to the no-argument read, preserving all path bytes.
    spoken = task.strip().casefold()
    if re.fullmatch(r"(?:list|show)(?: me)?(?: the)? files(?: in (?:this|the current) folder)?[.?]?", spoken):
        return Action("objects", ["files"], "files", raw="objects files")
    # A spoken object number is a session handle, never a list position.
    hit = re.fullmatch(r"(?:count (?:the )?lines in|how many lines (?:are )?in) object "
                       r"(?:number |@|#)?([1-9][0-9]{0,8}|one|two|three|four|five|six|seven|eight|nine|ten)[.?]?", spoken)
    if hit:
        number = hit[1]
        if not number.isdigit():
            number = str("one two three four five six seven eight nine ten".split().index(number) + 1)
        ref = "@" + number
        return Action("object", [ref, "lines"], f"{ref} lines", raw=f"object {ref} lines")
    for cmd, pattern in [
        ("objects", rf"list (files)(?: ({path}))?"),
        ("objects", r'find (notes|reminders) ([\w .-]+)'),
        ("objects", r"(events) (\d{4}-\d{2}-\d{2})"),
        ("object", rf"object (@\d+) (read|lines|copy|rename|move|complete)(?: ({path}))?"),
    ]:
        if match := re.fullmatch(pattern, task):
            args = [arg.strip('"') for arg in match.groups() if arg]
            return Action(cmd, args, shlex.join(args), raw=shlex.join([cmd, *args]))
    for verb, pattern in [("lines", rf"count lines in ({path})"), ("copy", rf"copy ({path}) to ({path})")]:
        hit = re.fullmatch(pattern, task, flags=re.I)
        if hit:
            args = shlex.split(" ".join(hit.groups()))
            if any(not x or x.endswith(".") or ("." not in x and "/" not in x) for x in args):
                return None
            return Action(verb, args, shlex.join(args), raw=shlex.join([verb, *args]))
    return None


def toolset():
    return Toolset("objects", "typed, verified operations", [
        Tool("objects", "objects files [DIR] | notes [TEXT] | reminders [TEXT] | events YYYY-MM-DD",
             "list live handles and verbs", _list, observe=True),
        Tool("object", "object @ID VERB [VALUE]", "lines/copy PATH, read/rename TITLE, complete, move YYYY-MM-DD", _act),
        Tool("lines", "lines PATH", "count current file lines", _file_command, observe=True),
        Tool("copy", "copy SOURCE DEST", "verified exclusive copy, destination file or existing directory", _file_command),
    ], core=True)
