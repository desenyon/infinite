"""File tools: ranged reads, grouped search, compact trees, diff-lite edits."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import tempfile

from .. import tokens
from ..dsl import Action
from . import Context, Result, Tool, Toolset, UncertainEffect, UsageError

IGNORE = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache",
          ".tox", "dist", "build", ".next", ".cache", "target", ".idea", ".DS_Store", ".infinite"}


def _path(ctx: Context, p: str) -> str:
    return os.path.normpath(os.path.join(ctx.cwd, os.path.expanduser(p)))


DOCUMENT = r'(?:"[\w .+-]+"|[\w+-][\w.+-]*)'
REQUEST = re.compile(rf'read ({DOCUMENT}) and (return|summarize|extract|write|identify|list|tell|calculate) (.+)', re.I)
QUESTION = re.compile(rf'(?:which|what|who|how many|how much) [\w ,-]+? (?:in|from) ({DOCUMENT})'
                      r"(?: [\w ,%$'-]+)?\?(?: (?:only|just) [\w ,'-]+\.?)?", re.I)


def initial_read(task: str, ctx: Context) -> tuple[Action, bool] | None:
    """Return a named document read and whether the task asks only for an answer."""
    if match := REQUEST.fullmatch(task):
        answer = (match[2].lower() == "return"
                  and bool(re.fullmatch(r"(?:only|just) [\w ,'-]+[.?]?", match[3], re.I)))
    elif ((match := QUESTION.fullmatch(task)) and not re.search(
            r"\b(?:never|don't|without|local|offline|private|confidential|do not)\b", task, re.I)):
        answer = True
    else:
        return None
    name = match[1].strip('"')
    if name.startswith(".") or os.path.splitext(name)[1].lower() not in {
            ".txt", ".md", ".csv", ".tsv", ".json", ".log"}:
        return None
    path = _path(ctx, name)
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > 32768:
            return None
    except OSError:
        return None
    return Action("read", [name], shlex.quote(name), raw=shlex.join(["read", name])), answer


def _read(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    path = _path(ctx, a.args[0])
    spec = a.args[1] if len(a.args) > 1 else ""
    lo, _, hi = spec.partition(":")
    start, end = max(1, int(lo or 1)), int(hi) if hi else None
    out, used, i = [], 0, 1
    complete = not spec
    budget = ctx.result_budget
    room = max(1, budget - min(64, budget // 3))
    with open(path, "rb") as f:
        if b"\x00" in f.peek(8192)[:8192]:
            return Result(f"binary file, {os.fstat(f.fileno()).st_size} bytes", observe=True)
        while end is None or i <= end:
            if ctx.cancelled():
                raise UsageError("cancelled")
            data = f.readline(65536)
            if not data:
                break
            if i < start:
                i += int(data.endswith(b"\n"))
                continue
            row = f"{i}|" + data.decode(errors="replace").rstrip("\r\n")
            size = tokens.count(row) + 1
            if out and used + size > room:
                complete = False
                out.append(f"[next: read {a.args[0][:100]} {i}:]")
                break
            if size > room or (not data.endswith(b"\n") and f.peek(1)):
                complete = False
                while len(row) > 1 and tokens.count(row) > room:
                    row = row[:len(row) * 3 // 4]
                out.append(row + f"… [line {i} truncated, next: read {a.args[0][:100]} {i+1}:]")
                break
            out.append(row)
            used += size
            i += 1
    text = "\n".join(out) or "(empty)"
    while text and tokens.count(text) > budget:
        complete = False
        text = text[:len(text) * 9 // 10]
    return Result(text, raw_tokens=tokens.count(text), stale_key=f"read:{path}:{start}", observe=True,
                  data={"complete": complete})


def _grep(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    # Treat patterns and paths as data. In particular rg --pre can run a program.
    args = []
    rest = iter(a.args)
    for arg in rest:
        if arg in ("-i", "-F", "-w"):
            args.append(arg)
        elif arg in ("-g", "--glob"):
            glob = next(rest, None)
            if not glob:
                raise UsageError("missing glob")
            args.extend(["-g", glob])
        elif arg.startswith("-"):
            raise UsageError("only -i, -F, -w and -g are supported")
        else:
            args.append(arg)
    if shutil.which("rg"):
        cmd = ["rg", "-n", "--heading", "--color", "never", "-S", "-M", "240",
               "--max-columns-preview", "--max-count", "40",
               *[x for d in sorted(IGNORE) for x in ("-g", f"!{d}")], *args]
    else:
        cmd = ["grep", "-rnI", "--exclude-dir=.git", "--exclude-dir=node_modules", *args]
        if len(a.args) == 1:
            cmd.append(".")
    p = subprocess.run(cmd, cwd=ctx.cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    if p.returncode == 1:
        return Result("(no matches)", observe=True)
    if p.returncode > 1:
        return Result(p.stderr.strip() or f"grep failed ({p.returncode})", ok=False)
    text, raw = ctx.fit(p.stdout)
    return Result(text, raw_tokens=raw, observe=True)


def _ls(a: Action, ctx: Context) -> Result:
    root = _path(ctx, a.args[0] if a.args else ".")
    depth = int(a.args[1]) if len(a.args) > 1 else 2
    out: list[str] = []

    def walk(d: str, level: int):
        try:
            entries = sorted(os.scandir(d), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name))
        except OSError as e:
            out.append("  " * level + f"! {e.strerror}")
            return
        entries = [e for e in entries if e.name not in IGNORE]
        dirs = [e for e in entries if e.is_dir(follow_symlinks=False)]
        files = [e for e in entries if not e.is_dir(follow_symlinks=False)]
        for e in dirs:
            out.append("  " * level + e.name + "/")
            if level + 1 < depth:
                walk(e.path, level + 1)
        shown = files if len(files) <= 25 else files[:20]
        for e in shown:
            out.append("  " * level + e.name)
        if len(files) > len(shown):
            exts: dict[str, int] = {}
            for e in files[len(shown):]:
                ext = os.path.splitext(e.name)[1] or "(none)"
                exts[ext] = exts.get(ext, 0) + 1
            summary = ", ".join(f"{v}×{k}" for k, v in sorted(exts.items(), key=lambda kv: -kv[1])[:6])
            out.append("  " * level + f"… +{len(files) - len(shown)} files ({summary})")

    walk(root, 0)
    text, raw = ctx.fit("\n".join(out))
    return Result(text or "(empty)", raw_tokens=raw, observe=True, stale_key=f"ls:{root}")


def _version(path):
    if not os.path.lexists(path):
        return None
    if os.path.islink(path) or not os.path.isfile(path):
        raise UsageError("write requires a regular file")
    st = os.stat(path)
    return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns


def destination(path):
    """Capture both a potentially absent leaf and its nearest existing parent."""
    path = os.path.abspath(path)
    folder = os.path.dirname(path)
    while not os.path.exists(folder):
        folder = os.path.dirname(folder)
    parent = os.stat(folder)
    return path, os.path.realpath(path), parent.st_dev, parent.st_ino, _version(path)


def _review(ctx, action, path):
    target = destination(path)
    if ctx.confirm:
        ctx.require_review(action.raw + "\nDestination · " + target[1], "confirm")
    if ctx.cancelled() or destination(path) != target:
        raise UsageError("destination changed during review")
    return target


def _replace(ctx, path, target, text):
    version = target[-1]
    data = text.encode()
    with tempfile.NamedTemporaryFile(dir=os.path.dirname(path), delete=False) as staged:
        try:
            staged.write(data)
            staged.flush()
            if version:
                shutil.copymode(path, staged.name)
            if ctx.cancelled() or destination(path) != target:
                raise UsageError("cancelled or destination changed")
            if version:
                os.replace(staged.name, path)
            else:
                os.link(staged.name, path)
        finally:
            if os.path.exists(staged.name):
                os.unlink(staged.name)
    with open(path, "rb") as f:
        if f.read(len(data) + 1) != data:
            raise UncertainEffect("write could not be verified")


def _write(a: Action, ctx: Context) -> Result:
    if not a.args or a.body is None:
        raise UsageError("needs a heredoc body")
    path = _path(ctx, a.args[0])
    target = _review(ctx, a, path)
    if not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        created = destination(path)
        if created[1] != target[1] or created[-1] is not None:
            raise UsageError("destination changed")
        target = created
    body = a.body if a.body.endswith("\n") else a.body + "\n"
    _replace(ctx, path, target, body)
    return Result(f"wrote {a.args[0]} ({body.count(chr(10))} lines)", verified=True)


def parse_hunks(body: str) -> list[tuple[str, str]]:
    """Diff-lite: ' ' context, '-' remove, '+' add; '@@' separates hunks."""
    hunks, old, new = [], [], []
    for line in body.split("\n"):
        if line.startswith("@@"):
            if old or new:
                hunks.append(("\n".join(old), "\n".join(new)))
            old, new = [], []
            continue
        tag, text = (line[:1], line[1:]) if line else (" ", "")
        if tag == "-":
            old.append(text)
        elif tag == "+":
            new.append(text)
        elif tag == " ":
            old.append(text)
            new.append(text)
        else:
            raise UsageError(f"bad line prefix {tag!r}: lines start with ' ', '-', '+' or '@@'")
    if old or new:
        hunks.append(("\n".join(old), "\n".join(new)))
    return hunks


def _edit(a: Action, ctx: Context) -> Result:
    if not a.args or a.body is None:
        raise UsageError("needs a heredoc body")
    path = _path(ctx, a.args[0])
    target = _review(ctx, a, path)
    with open(path, newline="") as f:
        src = f.read()
    hunks = parse_hunks(a.body)
    added = removed = 0
    for k, (old, new) in enumerate(hunks, 1):
        if not old:
            src = src + ("" if src.endswith("\n") or not src else "\n") + new + "\n"
        else:
            hits = src.count(old)
            if hits != 1:
                first = old.strip().split("\n")[0][:80]
                return Result(f"hunk {k}: old text found {hits}× (first line: {first!r}); "
                              "add context lines so it matches exactly once", ok=False)
            src = src.replace(old, new, 1)
        removed += old.count("\n") + bool(old)
        added += new.count("\n") + bool(new)
    _replace(ctx, path, target, src)
    return Result(f"edited {a.args[0]}: {len(hunks)} hunk(s)", verified=True)


def toolset() -> Toolset:
    return Toolset(
        name="fs",
        summary="files",
        core=True,
        tools=[
            Tool("read", "read PATH [A:B]", "numbered lines (window fits budget)", _read, observe=True),
            Tool("grep", "grep PATTERN [PATH|-g GLOB]...", "ripgrep, grouped by file", _grep, observe=True),
            Tool("ls", "ls [PATH] [DEPTH=2]", "compact tree, junk dirs hidden", _ls, observe=True),
            Tool("write", "write PATH <<E", "create/overwrite with body", _write),
            Tool("edit", "edit PATH <<E", "diff-lite body: ' 'ctx '-'old '+'new, '@@' between hunks", _edit),
        ],
        doc="Read named files directly. Use ranges for large files. Edits must match exactly once.",
    )
