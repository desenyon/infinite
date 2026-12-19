"""File tools: ranged reads, grouped search, compact trees, diff-lite edits."""
from __future__ import annotations

import os
import shutil
import subprocess

from .. import tokens
from ..dsl import Action
from . import Context, Result, Tool, Toolset, UsageError

IGNORE = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache",
          ".tox", "dist", "build", ".next", ".cache", "target", ".idea", ".DS_Store", ".infinite"}


def _path(ctx: Context, p: str) -> str:
    return os.path.normpath(os.path.join(ctx.cwd, os.path.expanduser(p)))


def _read(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    path = _path(ctx, a.args[0])
    with open(path, "rb") as f:
        data = f.read()
    if b"\x00" in data[:8192]:
        return Result(f"binary file, {len(data)} bytes", observe=True)
    lines = data.decode(errors="replace").splitlines()
    n = len(lines)
    start, end = 1, None
    if len(a.args) > 1:
        spec = a.args[1]
        lo, _, hi = spec.partition(":")
        start = max(1, int(lo or 1))
        end = int(hi) if hi else (None if ":" in spec else start)
        if ":" not in spec:  # single number: a window starting there
            end = None
    out, used, i = [], 0, start
    limit = end or n
    while i <= min(limit, n):
        row = f"{i}|{lines[i - 1]}"
        c = tokens.count(row) + 1
        if used + c > ctx.result_budget and out:
            break
        out.append(row)
        used += c
        i += 1
    last = i - 1
    raw = tokens.count("\n".join(lines[start - 1 : limit]))
    tail = ""
    if last < min(limit, n):
        tail = f"\n[lines {start}-{last} of {n}; next: read {a.args[0]} {last + 1}:]"
    elif start > 1 or last < n:
        tail = f"\n[{n} lines]"
    return Result("\n".join(out) + tail if out else f"(empty; {n} lines)", raw_tokens=raw,
                  stale_key=f"read:{path}:{start}", observe=True)


def _grep(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    if shutil.which("rg"):
        cmd = ["rg", "-n", "--heading", "--color", "never", "-S", "-M", "240",
               "--max-columns-preview", "--max-count", "40",
               *[x for d in sorted(IGNORE) for x in ("-g", f"!{d}")], *a.args]
    else:
        cmd = ["grep", "-rnI", "--exclude-dir=.git", "--exclude-dir=node_modules", *a.args]
        if len(a.args) == 1:
            cmd.append(".")
    p = subprocess.run(cmd, cwd=ctx.cwd, capture_output=True, text=True, timeout=60)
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


def _write(a: Action, ctx: Context) -> Result:
    if not a.args or a.body is None:
        raise UsageError("needs a heredoc body")
    path = _path(ctx, a.args[0])
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    body = a.body if a.body.endswith("\n") else a.body + "\n"
    with open(path, "w") as f:
        f.write(body)
    return Result(f"wrote {a.args[0]} ({body.count(chr(10))} lines)")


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
    with open(path) as f:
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
    with open(path, "w") as f:
        f.write(src)
    return Result(f"edited {a.args[0]}: {len(hunks)} hunk(s)")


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
        doc="Search before reading; read ranges, not whole files. Edits must match exactly once.",
    )
