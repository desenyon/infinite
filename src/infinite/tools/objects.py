"""Session-scoped object references and verified non-interactive operations."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import secrets
import shlex
import stat
import unicodedata
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from ..dsl import Action
from . import Context, Denied, Result, Tool, Toolset, UncertainEffect, UsageError

APPS = {"notes": "Notes", "reminders": "Reminders", "events": "Calendar"}
VERBS = {"files": ("lines", "copy"), "notes": ("read", "rename"),
         "reminders": ("complete",), "events": ("move",)}
READS = {"read", "lines"}
CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Node:
    kind: str
    query: str
    row: dict

    @property
    def key(self):
        if self.kind == "files" and "version" in self.row:
            # A replacement at the same path gets its own capability. An edit
            # on the original inode can still be refreshed under its old ID.
            version = self.row["version"]
            return self.kind, self.row["id"], version[0], version[1]
        return self.kind, self.row["parent"], self.row["id"]


@dataclass(frozen=True)
class FilePage:
    """The last displayed file page, never a directory-content cache."""
    parent: str
    listing: tuple
    query: str
    refs: tuple[str, ...]
    more: bool


class Graph:
    """Opaque handles stay stable inside a conversation. Never recycle an evicted ID."""

    def __init__(self):
        self.ids = {}
        self.nodes = OrderedDict()
        self.sequence = 0
        self.page: FilePage | None = None

    def observe(self, node):
        key = node.key
        ref = self.ids.get(key)
        if not ref:
            self.sequence += 1
            ref = self.ids[key] = f"@{self.sequence}"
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
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise UsageError("source must be a regular file")
    return _file_row(str(path), path.name, str(path.parent), info)


def _check(ctx):
    if ctx.cancelled():
        raise UsageError("cancelled")


def _chunks(ctx, stream):
    while True:
        _check(ctx)
        block = stream.read(CHUNK)
        if not block:
            return
        yield block


def _line_count(ctx, stream):
    count = 0
    last = b""
    for block in _chunks(ctx, stream):
        count += block.count(b"\n")
        if b"\r" in block:
            count += block.count(b"\r") - block.count(b"\r\n")
        if last == b"\r" and block.startswith(b"\n"):
            count -= 1
        last = block[-1:]
    return count + int(last not in (b"", b"\n", b"\r"))


@contextmanager
def _staging(dest, approved):
    """Bind staging, publication and cleanup to the same directory descriptor."""
    from .fs import destination
    if destination(dest) != approved:
        raise UsageError("destination changed during review")
    parent_existed = dest.parent.is_dir()
    if not parent_existed:
        dest.parent.mkdir(parents=True, exist_ok=True)
    folder = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        expected = destination(dest)
        parent = os.fstat(folder)
        if (expected[1] != approved[1] or expected[-1] is not None or
                (parent_existed and approved != expected) or
                (parent.st_dev, parent.st_ino) != expected[2:4]):
            raise UsageError("destination changed before staging")
        name = ".infinite-" + secrets.token_hex(16)
        fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
        with os.fdopen(fd, "w+b") as stage:
            try:
                yield stage, folder, name, expected
            finally:
                # A swapped entry belongs to someone else.
                if os.path.samestat(os.fstat(stage.fileno()), os.lstat(name, dir_fd=folder)):
                    os.unlink(name, dir_fd=folder)
    finally:
        os.close(folder)


def file_op(ctx, node, verb, value, approved=None):
    path = Path(node.row["id"])
    version = node.row["version"]

    def unchanged(stream):
        return _version(os.fstat(stream.fileno())) == version == _version(path.lstat())

    # Validate the actual descriptor before reading. A path-only check can
    # miss a replacement between inspection and open, including a FIFO.
    _check(ctx)
    try:
        info = path.lstat()
    except FileNotFoundError as e:
        raise UsageError("source missing, refresh objects") from e
    if not stat.S_ISREG(info.st_mode) or _version(info) != version:
        raise UsageError("source changed, refresh objects")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        if _version(os.fstat(f.fileno())) != version:
            raise UsageError("source changed, refresh objects")
        if verb == "lines":
            count = _line_count(ctx, f)
            if not unchanged(f):
                raise UsageError("source changed while counting")
            return f"{count} lines · {_display(path.name)}"
        from .fs import destination
        dest = Path(value)
        with _staging(dest, approved) as (stage, folder, name, expected):
            source = hashlib.sha256()
            for chunk in _chunks(ctx, f):
                source.update(chunk)
                stage.write(chunk)
            stage.flush()
            stage.seek(0)
            written = _version(os.fstat(stage.fileno()))
            copied = hashlib.sha256()
            for chunk in _chunks(ctx, stage):
                copied.update(chunk)
            if copied.digest() != source.digest():
                raise UsageError("copy mismatch")
            _check(ctx)
            if not unchanged(f):
                raise UsageError("source changed while copying")
            staged = os.fstat(stage.fileno())
            if (_version(staged) != written or destination(dest) != expected or
                    not os.path.samestat(staged, os.lstat(name, dir_fd=folder))):
                raise UsageError("destination changed while copying")
            os.link(name, dest.name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
            if not os.path.samestat(staged, dest.lstat()):
                raise UncertainEffect("destination changed")
    return f"Copied {_display(path.name)} → {_display(str(dest))} · contents match"


@cache
def _adapter():
    return Path(__file__).with_name("objects.js").read_text()


def app_rows(kind, query, target=None, verb=None, value=None):
    from . import script
    # A fixed JXA program. Values stay data, never interpolated into script statements.
    args = [APPS[kind], kind, query, target, verb, value]
    ok, text = script.run_osa(_adapter() + "\nJSON.stringify(objects.apply(null, " + json.dumps(args) + "))",
                              "JavaScript")
    if not ok:
        raise UsageError(text)
    return json.loads(text)


def _fold(value):
    return unicodedata.normalize("NFC", value.casefold())


def _files(ctx, args):
    after = None
    if len(args) >= 2 and args[-2] == "--after":
        after = graph(ctx).nodes.get(args[-1])
        if not after or after.kind != "files":
            raise UsageError("unknown file handle")
        args = args[:-2]
    needle = ""
    if len(args) >= 2 and args[-2] == "--name":
        needle = _fold(args[-1])
        if not needle or "/" in needle:
            raise UsageError("expected a filename fragment")
        args = args[:-2]
    exact = None
    if len(args) >= 2 and args[-2] == "--named":
        exact = args[-1]
        if (after or needle or not exact or exact.startswith(".") or "/" in exact
                or not exact.isprintable()):
            raise UsageError("expected a single visible filename")
        args = args[:-2]
    if any(flag in args for flag in ("--name", "--named", "--after", "--next", "--shown", "--size")):
        raise UsageError("use [DIR] [--name TEXT] [--after @ID]")
    folder = Path(ctx.cwd) / Path(" ".join(args) or ".").expanduser()
    parent = str(folder.resolve())
    if after and (after.row["parent"] != parent or after.query != needle):
        raise UsageError("use the same folder and name filter to continue")
    listing = _version(os.stat(parent))
    if after and after.row["listing"] != listing:
        raise UsageError("folder changed, refresh objects")
    if exact:
        # An explicit filename needs a single name lookup, even in a huge
        # directory. Match the filesystem's own case and normalization rules.
        row = _file(Path(parent) / exact)
        row["listing"] = listing
        if listing != _version(os.stat(parent)):
            raise UsageError("folder changed during lookup, refresh objects")
        return [row], needle, parent, listing
    rows = []
    # Search names before stat. Stop after one extra eligible item and never
    # retain a live iterator or a directory snapshot between requests.
    with os.scandir(parent) as files:
        for i, entry in enumerate(files):
            if not (i & 63):
                _check(ctx)
            if after:
                if entry.name == after.row["name"]:
                    if _version(entry.stat(follow_symlinks=False)) != after.row["version"]:
                        raise UsageError("continuation changed, refresh objects")
                    after = None
                continue
            if entry.name.startswith(".") or (needle and needle not in _fold(entry.name)):
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(info.st_mode):
                row = _file_row(entry.path, entry.name, parent, info)
                row["listing"] = listing
                rows.append(row)
                if len(rows) == 51:
                    break
    if after:
        raise UsageError("continuation missing, refresh objects")
    if listing != _version(os.stat(parent)):
        raise UsageError("folder changed during scan, refresh objects")
    return rows, needle, parent, listing


def _check_target(ctx, args):
    """Reapply rules that target a concrete path hidden behind a page or handle."""
    if not ctx.policy:
        return
    command = shlex.join(["objects", "files", *args])
    rule = ctx.policy.verdict(command)
    if rule and rule[0] == "deny":
        raise Denied("file query denied by policy")
    if rule and rule[0] == "confirm":
        ctx.require_review(_display(command), "policy")


def _metadata(ctx, ref):
    _check(ctx)
    node = graph(ctx).nodes.get(ref)
    if not node or node.kind != "files":
        raise UsageError("unknown file handle, refresh objects")
    row = node.row
    info = os.lstat(row["id"])
    if not stat.S_ISREG(info.st_mode) or _version(info) != row["version"]:
        raise UsageError("source changed, refresh objects")
    return row


def _sizes(ctx, refs):
    if not 1 <= len(refs) <= 2 or len(set(refs)) != len(refs):
        raise UsageError("expected one or two distinct file handles")
    for ref in refs:
        node = graph(ctx).nodes.get(ref)
        if not node or node.kind != "files":
            raise UsageError("unknown file handle, refresh objects")
        _check_target(ctx, [node.row["parent"], "--named", node.row["name"]])
    rows = [_metadata(ctx, ref) for ref in refs]
    sizes = [row["version"][2] for row in rows]
    if len(refs) == 1:
        text = f"{sizes[0]} bytes · {refs[0]} {_display(rows[0]['name'])}"
        data = {"ref": refs[0], "bytes": sizes[0]}
    else:
        relation = "=" if sizes[0] == sizes[1] else ">" if sizes[0] > sizes[1] else "<"
        text = f"{refs[0]} ({sizes[0]} bytes) {relation} {refs[1]} ({sizes[1]} bytes)"
        data = {"sizes": dict(zip(refs, sizes))}
    _check(ctx)
    return Result(text, data=data, observe=True, verified=True)


def _summary(ctx, key):
    """Read current metadata only. Never silently extrapolate from a partial page."""
    page = graph(ctx).page
    if page is None:
        raise UsageError("list files first")
    _check_target(ctx, [page.parent, "--shown", key])
    rows = [(ref, _metadata(ctx, ref)) for ref in page.refs]
    _check(ctx)
    if _version(os.stat(page.parent)) != page.listing:
        raise UsageError("folder changed, refresh objects")
    data = dict(count=len(rows), more=page.more)
    scope = f"{len(rows)} {'file' if len(rows) == 1 else 'files'} shown" + (" · more available" if page.more else "")
    if key == "count":
        text = scope
    elif key == "total":
        data["bytes"] = sum(row["version"][2] for _, row in rows)
        text = f"{data['bytes']} bytes · {scope}"
    elif key in ("largest", "smallest", "newest", "oldest"):
        if not rows:
            raise UsageError("no files shown")
        by_size = key in ("largest", "smallest")
        field = 2 if by_size else 3
        best = max if key in ("largest", "newest") else min
        value = best(row["version"][field] for _, row in rows)
        tied = [(ref, row) for ref, row in rows if row["version"][field] == value]
        ref, row = tied[0]
        data["refs"] = [r for r, _ in tied]
        data["bytes" if by_size else "mtime_ns"] = value
        detail = (f"{value} bytes" if by_size else
                  datetime.datetime.fromtimestamp(value / 1e9, datetime.timezone.utc).isoformat())
        tie = f" · {len(tied)} tied" if len(tied) > 1 else ""
        text = f"{ref} {_display(row['name'])} · {detail}{tie} · {scope}"
    else:
        raise UsageError()
    return Result(text, data=data, observe=True, verified=True)


def _next_page(ctx, page):
    if not page or not page.more:
        raise UsageError("no next file page")
    args = [page.parent]
    if page.query:
        args += ["--name", page.query]
    args += ["--after", page.refs[-1]]
    _check_target(ctx, args)
    return args


def _list(a, ctx):
    if not a.args or a.args[0] not in VERBS:
        raise UsageError()
    kind, *rest = a.args
    index = graph(ctx)
    if kind == "files" and rest and rest[0] == "--size":
        return _sizes(ctx, rest[1:])
    if kind == "files" and len(rest) == 2 and rest[0] == "--shown":
        return _summary(ctx, rest[1])
    # A failed discovery must never leave an older page as the implicit target.
    page, index.page = index.page, None
    if kind == "files":
        if rest == ["--next"]:
            rest = _next_page(ctx, page)
        rows, query, parent, listing = _files(ctx, rest)
    else:
        query = " ".join(rest)
        ctx.app_guard(APPS[kind])
        if kind == "events":
            datetime.date.fromisoformat(query)
        rows = app_rows(kind, query)
    _check(ctx)
    lines, items = [], []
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
    data = dict(items=items, more=len(rows) > 50)
    if kind == "files":
        index.page = FilePage(parent, listing, query, tuple(item["ref"] for item in items), data["more"])
    if data["more"] and kind == "files":
        data["after"] = items[-1]["ref"]
        lines.append(f"… --after {data['after']}")
    elif data["more"]:
        lines.append("… first 50 only")
    return Result("\n".join(lines) or "(no objects)", observe=True, verified=True,
                  data=data)


def app_op(ctx, node, verb, value):
    kind, row = node.kind, node.row
    ctx.app_guard(APPS[kind])

    def current():
        found = app_rows(kind, node.query, row)
        if len(found) != 1 or Node(kind, "", found[0]).key != node.key:
            raise UsageError("missing or ambiguous object")
        return found[0]

    _check(ctx)
    if verb == "read":
        found = app_rows(kind, node.query, row, verb)
        _check(ctx)
        if len(found) != 1 or "text" not in found[0]:
            raise UsageError("missing or ambiguous note")
        return ctx.fit(found[0]["text"])[0]
    before = current()
    if before != row:
        raise UsageError("object changed, refresh objects")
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
    nodes = graph(ctx).nodes
    node = nodes.get(ref)
    if not node or verb not in VERBS[node.kind] or len(args) != int(verb in ("copy", "rename", "move")):
        raise UsageError("refresh objects and use one of the advertised operations")
    result = execute(ctx, node, verb, args[0] if args else None, ref)
    if ref in nodes:
        nodes.move_to_end(ref)
    return result


def _display(value):
    # Names and paths are data, including any embedded approval-like lines.
    return json.dumps(value, ensure_ascii=not value.isprintable())[1:-1]


def execute(ctx, node, verb, value, ref=""):
    source = APPS.get(node.kind, node.kind)
    if node.kind in APPS:
        ctx.app_guard(source)
    ctx.signal("route", route=source, operation=verb, foreground=False)
    expected = None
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
        else:
            detail = _display(detail)
            if expected and expected[1] != expected[0]:
                detail += "\nResolved destination · " + _display(expected[1])
        name = _display(node.row["name"])
        parent = _display(node.row["parent"])
        ctx.require_review(f"{source} {ref} · {verb} {name}\n{parent}\n{detail}", "object")
    text = (file_op(ctx, node, verb, value, expected) if node.kind == "files"
            else app_op(ctx, node, verb, value))
    ctx.signal("evidence", route=source, operation=verb, detail=text if verb != "read" else "Read current note")
    return Result(text, observe=verb in READS, verified=True, replay="")


def _file_command(a, ctx):
    if len(a.args) != (2 if a.name == "copy" else 1):
        raise UsageError()
    path = Path(ctx.cwd) / Path(a.args[0]).expanduser()
    return execute(ctx, Node("files", "", _file(path)), a.name, a.args[-1])


_NUMBERS = "one two three four five six seven eight nine ten".split()
_HANDLE = r"object (?:number |@|#)?([1-9][0-9]{0,8}|" + "|".join(_NUMBERS) + ")"


def _ref(number):
    return "@" + (number if number.isdigit() else str(_NUMBERS.index(number) + 1))


def _file_query(*args):
    fields = ["files", *args]
    return Action("objects", fields, shlex.join(fields), raw=shlex.join(["objects", *fields]))


def _page_request(task, spoken):
    if hit := re.fullmatch(r'(?:find|show)(?: me)? (?:the )?file (?:named|called) '
                           r'("[^"/\n]+"|[\w+-](?:[\w.+-]*[\w+-])?)[.?]?', task.strip(), re.I):
        name = hit[1].strip('"')
        if not name.startswith(".") and name.isprintable():
            return _file_query("--named", name)
    if re.fullmatch(r"(?:show|list)(?: me)? (?:the )?next (?:page of )?files[.?]?", spoken):
        return _file_query("--next")
    if re.fullmatch(r"(?:how many files (?:are |were )?(?:shown|listed)|count (?:the )?(?:listed|shown) files)[.?]?", spoken):
        return _file_query("--shown", "count")
    if re.fullmatch(r"(?:what is the )?(?:total|combined) size of (?:the )?(?:listed|shown) files[.?]?", spoken):
        return _file_query("--shown", "total")
    rank = r"(largest|smallest|newest|oldest)"
    if hit := re.fullmatch(r"which (?:of the (?:listed|shown) files|(?:listed|shown) file) is (?:the )?"
                           + rank + r"[.?]?", spoken):
        return _file_query("--shown", hit[1])
    if hit := re.fullmatch(r"(?:what is|show(?: me)?) the " + rank + r" (?:listed|shown) file[.?]?", spoken):
        return _file_query("--shown", hit[1])
    return None


def resolve_request(task: str) -> Action | None:
    """Only complete, unambiguous requests with a fixed target qualify."""
    path = r'(?:"[^"\n]+"|[\w./~@+-]+)'
    if "\n" in task or "\r" in task:
        return None
    # Preserve exact path bytes and the original case of search terms.
    spoken = task.strip().casefold()
    if any(word in spoken for word in ("chrome", "news", "headlines", "search")):
        from .navigation import resolve_navigation
        if command := resolve_navigation(task):
            return command
    from .launch import launch_request
    if command := launch_request(spoken):
        return command
    if re.fullmatch(r"(?:list|show)(?: me)?(?: the)? files(?: in (?:this|the current) folder)?[.?]?", spoken):
        return _file_query()
    match = re.fullmatch(r'(?:find|list|show) files (?:matching|with) ("[^"/\n]+"|[\w.+-]*[\w+-])(?: in the name)?[.?]?',
                         task.strip(), re.I)
    if match:
        return _file_query("--name", match[1].strip('"'))
    if "file" in spoken and (action := _page_request(task, spoken)):
        return action
    # A spoken object number is a session handle, never a list position.
    if hit := re.fullmatch(r"(?:how big is|what is the size of|size of) " + _HANDLE + r"[.?]?", spoken):
        return _file_query("--size", _ref(hit[1]))
    if hit := re.fullmatch(r"(?:which is (?:larger|bigger),? |compare (?:the )?sizes of )"
                           + _HANDLE + r" (?:or|and) " + _HANDLE + r"[.?]?", spoken):
        return _file_query("--size", _ref(hit[1]), _ref(hit[2]))
    hit = re.fullmatch(r"(?:count (?:the )?lines in|how many lines (?:are )?in) " + _HANDLE + r"[.?]?", spoken)
    if hit:
        ref = _ref(hit[1])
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
        Tool("objects", "objects files [DIR] [--name TEXT] [--after @ID]",
             "| notes [TEXT] | reminders [TEXT] | events YYYY-MM-DD", _list, observe=True),
        Tool("object", "object @ID VERB [VALUE]", "lines/copy PATH, read/rename TITLE, complete, move YYYY-MM-DD", _act),
        Tool("lines", "lines PATH", "count current file lines", _file_command, observe=True),
        Tool("copy", "copy SOURCE DEST", "verified exclusive copy, destination file or existing directory", _file_command),
    ], core=True)
