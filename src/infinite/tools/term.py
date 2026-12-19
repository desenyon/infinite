"""Live terminals: interactive programs as text screens.

The shell toolset runs commands to completion. REPLs, ssh, database shells, debuggers, `top` and
full-screen TUIs need a terminal that stays open. `term` runs them in a real PTY behind a VT100
emulator (pyte). The model reads the *rendered screen*, not the byte stream: a TUI that redraws
50 times a second still reads as one screen. Each later read is a diff against the last screen
the model saw.
"""
from __future__ import annotations

import fcntl
import os
import re
import shlex
import signal
import struct
import subprocess
import termios
import threading
import time
from dataclasses import dataclass, field

from .. import compress, diff
from ..dsl import Action
from . import child_env, Context, Result, Tool, Toolset, UsageError

KEYS = {
    "enter": "\r", "return": "\r", "tab": "\t", "esc": "\x1b", "escape": "\x1b", "space": " ",
    "backspace": "\x7f", "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D",
    "home": "\x1b[H", "end": "\x1b[F", "pgup": "\x1b[5~", "pgdn": "\x1b[6~", "delete": "\x1b[3~",
    "f1": "\x1bOP", "f2": "\x1bOQ", "f3": "\x1bOR", "f4": "\x1bOS", "f10": "\x1b[21~",
}
KEY_RE = re.compile(r"\{([a-zA-Z0-9-]+)\}")


def _check() -> str | None:
    try:
        import pyte  # noqa: F401
    except ImportError:
        return "pip install pyte"
    return None


def encode(text: str) -> str:
    """{enter} {up} {ctrl-c} {esc}… → bytes a terminal would send; everything else is literal."""
    def key(m: re.Match) -> str:
        k = m.group(1).lower()
        if k.startswith(("ctrl-", "c-")):
            ch = k.split("-", 1)[1]
            if len(ch) == 1 and ch.isalpha():
                return chr(ord(ch.upper()) - 64)
        return KEYS.get(k, m.group(0))
    return KEY_RE.sub(key, text)


@dataclass
class Session:
    name: str
    command: str
    cols: int
    rows: int
    proc: subprocess.Popen
    master: int
    screen: object
    stream: object
    lock: threading.Lock = field(default_factory=threading.Lock)
    last_byte: float = field(default_factory=time.monotonic)
    bytes_in: int = 0
    seen: str | None = None  # last screen sent to the model

    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    def render(self) -> str:
        with self.lock:
            lines = [l.rstrip() for l in self.screen.display]
            cy, cx = self.screen.cursor.y, self.screen.cursor.x
        while lines and not lines[-1]:
            lines.pop()
        body = "\n".join(lines)
        state = "" if self.alive else f"  [exited {self.proc.returncode}]"
        return f"{body}\n— cursor {cy + 1},{cx + 1}{state}"

    def write(self, data: str):
        os.write(self.master, data.encode())

    def settle(self, quiet: float = 0.25, limit: float = 4.0, until: str | None = None, at_least: float = 0.0,
               after: int = -1):
        """Wait at least `at_least` seconds, then until output pauses (or `until` shows on screen)."""
        time.sleep(max(at_least, 0.05))
        t0 = time.monotonic()
        while time.monotonic() - t0 < limit:
            if until is not None:
                if self.bytes_in > after and until in self.render():
                    return True
            elif time.monotonic() - self.last_byte >= quiet or not self.alive:
                return True
            time.sleep(0.03)
        return until is None

    def close(self):
        try:
            os.killpg(self.proc.pid, signal.SIGHUP)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=1)
        except Exception:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except Exception:
                pass
        try:
            os.close(self.master)
        except OSError:
            pass


def _sessions(ctx: Context) -> dict[str, Session]:
    return ctx.state.setdefault("term", {})


def spawn(name: str, command: str, cwd: str, cols: int = 100, rows: int = 30) -> Session:
    import pyte

    master, slave = os.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    env = {**child_env(), "TERM": "xterm-256color", "COLUMNS": str(cols), "LINES": str(rows),
           "PAGER": "cat", "GIT_PAGER": "cat"}
    for k in ("NO_COLOR", "CI"):  # interactive programs should behave interactively
        env.pop(k, None)

    def child():
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)  # the PTY becomes the controlling terminal: ^C works

    proc = subprocess.Popen(["/bin/bash", "--noprofile", "--norc", "-c", "exec " + command],
                            stdin=slave, stdout=slave, stderr=slave, cwd=cwd, env=env,
                            preexec_fn=child, close_fds=True)
    os.close(slave)
    screen = pyte.Screen(cols, rows)
    stream = pyte.ByteStream(screen)
    s = Session(name, command, cols, rows, proc, master, screen, stream)

    def pump():
        while True:
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            with s.lock:
                s.stream.feed(data)
            s.bytes_in += len(data)
            s.last_byte = time.monotonic()

    threading.Thread(target=pump, daemon=True, name=f"term-{name}").start()
    return s


def _view(s: Session, ctx: Context, full: bool = False) -> Result:
    cur = s.render()
    prev, s.seen = s.seen, cur
    raw = len(cur) // 4
    if prev is not None and not full:
        d = diff.outline_diff(prev, cur, max_ratio=0.6)
        if d is not None:
            text, _ = ctx.fit(f"[{s.name} screen diff]\n{d}")
            return Result(text, raw_tokens=raw, stale_key=f"term:{s.name}")
    text, _ = ctx.fit(f"[{s.name}: {s.command[:60]}]\n{cur}")
    return Result(text, raw_tokens=raw, stale_key=f"term:{s.name}")


def _opts(args: list[str]) -> tuple[list[str], dict]:
    pos, kw = [], {}
    it = iter(args)
    for a in it:
        if a == "--size":
            c, r = next(it).lower().split("x")
            kw["cols"], kw["rows"] = int(c), int(r)
        elif a == "--wait":
            kw["wait"] = float(next(it))
        elif a == "--until":
            kw["until"] = next(it)
        elif a == "--full":
            kw["full"] = True
        else:
            pos.append(a)
    return pos, kw


def _get(ctx: Context, name: str) -> Session:
    s = _sessions(ctx).get(name)
    if not s:
        have = ", ".join(_sessions(ctx)) or "none"
        raise UsageError(f"no terminal {name!r} (open: {have})")
    return s


def _open(a: Action, ctx: Context) -> Result:
    pos, kw = _opts(shlex.split(a.argstr))
    if len(pos) < 2:
        raise UsageError()
    name, command = pos[0], " ".join(shlex.quote(p) if " " in p else p for p in pos[1:])
    denied = ctx.guard(command)
    if denied:
        return Result(denied, ok=False, denied=True)
    old = _sessions(ctx).pop(name, None)
    if old:
        old.close()
    s = spawn(name, command, ctx.cwd, kw.get("cols", 100), kw.get("rows", 30))
    _sessions(ctx)[name] = s
    s.settle(until=kw.get("until"), limit=10.0 if kw.get("until") else 4.0, at_least=kw.get("wait", 0.0))
    return _view(s, ctx, full=True)


OPT_RE = re.compile(r"(?:^|\s)--(wait|until)\s+(\"[^\"]*\"|'[^']*'|\S+)")


def _split_opts(rest: str) -> tuple[str, dict]:
    kw: dict = {}
    for k, v in OPT_RE.findall(rest):
        v = v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v
        kw[k] = float(v) if k == "wait" else v
    return OPT_RE.sub("", rest).strip(), kw


def _send(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    name = a.args[0]
    s = _get(ctx, name)
    rest = a.argstr.strip()[len(name):]
    if a.body is not None:
        _, kw = _split_opts(rest.split("<<")[0])
        text = a.body.replace("\n", "\r") + "\r"  # each line, then Enter
    else:
        rest, kw = _split_opts(rest)
        if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in "'\"":
            rest = rest[1:-1]
        text = encode(rest)
    denied = ctx.guard(text)
    if denied:
        return Result(denied, ok=False, denied=True)
    if not s.alive:
        return Result(f"{name} has exited ({s.proc.returncode}); `term open` it again", ok=False)
    previous = s.bytes_in
    s.write(text)
    ok = s.settle(after=previous, until=kw.get("until"), limit=10.0 if kw.get("until") else 4.0, at_least=kw.get("wait", 0.0))
    r = _view(s, ctx)
    if not ok:
        r.ok = False
        r.text = f"(gave up waiting for {kw.get('until')!r})\n" + r.text
    return r


def _read(a: Action, ctx: Context) -> Result:
    pos, kw = _opts(a.args)
    if not pos:
        raise UsageError()
    s = _get(ctx, pos[0])
    if kw.get("until") or kw.get("wait"):
        s.settle(until=kw.get("until"), limit=10.0 if kw.get("until") else 4.0, at_least=kw.get("wait", 0.0))
    r = _view(s, ctx, full=kw.get("full", False))
    r.observe = True
    return r


def _close(a: Action, ctx: Context) -> Result:
    if not a.args:
        raise UsageError()
    s = _sessions(ctx).pop(a.args[0], None)
    if not s:
        return Result(f"no terminal {a.args[0]!r}", ok=False)
    s.close()
    return Result(f"closed {s.name}")


def _ls(a: Action, ctx: Context) -> Result:
    rows = [f"{s.name}  {'running' if s.alive else f'exited {s.proc.returncode}'}  {s.cols}x{s.rows}  {s.command[:60]}"
            for s in _sessions(ctx).values()]
    return Result("\n".join(rows) or "(no terminals)", observe=True)


def _close_all(ctx: Context):
    for s in list(_sessions(ctx).values()):
        s.close()
    _sessions(ctx).clear()


def toolset() -> Toolset:
    return Toolset(
        name="term",
        summary="interactive programs (REPLs, ssh, TUIs, top) as rendered screens with diffs",
        check=_check,
        close=_close_all,
        tools=[
            Tool("term open", "term open NAME CMD… [--size 100x30] [--until TEXT]", "start CMD in a live terminal", _open),
            Tool("term send", "term send NAME TEXT|<<E … E [--until TEXT] [--wait S]",
                 "type keys: {enter} {up} {tab} {esc} {ctrl-c}…; heredoc = lines + enter", _send),
            Tool("term read", "term read NAME [--until TEXT] [--wait S] [--full]", "screen (diff vs last read)", _read, observe=True),
            Tool("term close", "term close NAME", "hang up", _close),
            Tool("term ls", "term ls", "open terminals", _ls, observe=True),
        ],
        doc="Use for programs that wait for input; one-shot commands belong in `$`. Waits until the screen "
            "is quiet; pass --until PROMPT for slow programs. Prefer non-interactive flags when they exist.",
    )
