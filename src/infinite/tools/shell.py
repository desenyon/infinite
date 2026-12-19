"""Persistent shell: state (cwd, env, venvs) survives across commands; output is compressed."""
from __future__ import annotations

import os
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid

from .. import compress
from ..dsl import Action
from . import child_env, Context, Result, Tool, Toolset


class Shell:
    def __init__(self, cwd: str, shell: str = "/bin/bash"):
        self.shell = shell
        self.cwd = cwd
        self.dir = tempfile.mkdtemp(prefix="infinite-sh-")
        self._start()

    def _start(self):
        env = {**child_env(), **compress.QUIET_ENV}
        env.pop("PROMPT_COMMAND", None)
        self.p = subprocess.Popen(
            [self.shell, "--noprofile", "--norc"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=self.cwd,
            env=env,
            start_new_session=True,
            bufsize=0,
        )
        self.q: queue.Queue[bytes | None] = queue.Queue(maxsize=32)
        fd = self.p.stdout.fileno()

        self.stopped = threading.Event()

        def pump(q=self.q, stopped=self.stopped):
            while True:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    chunk = b""
                while not stopped.is_set():
                    try:
                        q.put(chunk or None, timeout=0.1)
                        break
                    except queue.Full:
                        continue
                if not chunk or stopped.is_set():
                    return

        threading.Thread(target=pump, daemon=True).start()

    def run(self, cmd: str, timeout: float = 120.0, cancelled=lambda: False) -> tuple[str, int | None, bool]:
        """Run in the persistent shell. Returns (output, exit_code, timed_out)."""
        if self.p.poll() is not None:
            self._start()
        marker = f"__INF_{uuid.uuid4().hex[:12]}__"
        script = os.path.join(self.dir, "cmd.sh")
        with open(script, "w") as f:
            f.write(cmd + "\n")
        # Sourcing keeps cd/export effects; a syntax error is reported instead of hanging the
        # shell; stdin from /dev/null stops interactive prompts from eating our protocol.
        line = f". '{script}' < /dev/null\nprintf '\\n{marker} %s %s\\n' \"$?\" \"$PWD\"\n"
        self.p.stdin.write(line.encode())
        self.p.stdin.flush()
        buf = bytearray()
        needle = marker.encode()
        pat = re.compile(rb"\n?" + marker.encode() + rb" (\d+) ([^\n]*)\n")
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or cancelled():
                self._kill()
                return buf.decode(errors="replace"), None, True
            try:
                chunk = self.q.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                continue
            if chunk is None:
                code = self.p.wait()
                self._start()
                return buf.decode(errors="replace") + f"\n[shell exited {code}; restarted]", code, False
            if len(buf) > 8 * 1024 * 1024:
                buf[4194304:-65536] = b"\n[output truncated]\n"
            start = max(0, len(buf) - 8192)
            buf.extend(chunk)
            if buf.find(needle, start) < 0:
                continue
            m = pat.search(buf, start)
            if m:
                self.cwd = m.group(2).decode(errors="replace") or self.cwd
                return buf[: m.start()].decode(errors="replace"), int(m.group(1)), False

    def _kill(self):
        self.stopped.set()
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except Exception:
            pass
        try:
            self.p.wait(timeout=2)
        except Exception:
            pass


    def close(self):
        self._kill()
        shutil.rmtree(self.dir, ignore_errors=True)


def get_shell(ctx: Context) -> Shell:
    sh = ctx.state.get("shell")
    if sh is None:
        sh = ctx.state["shell"] = Shell(ctx.cwd)
    return sh


TIMEOUT_RE = re.compile(r"^timeout=(\d+)\s+")


def _sh(a: Action, ctx: Context) -> Result:
    cmd = a.argstr
    timeout = 120.0
    m = TIMEOUT_RE.match(cmd)
    if m:
        timeout, cmd = float(m.group(1)), cmd[m.end():]
    denied = ctx.guard(cmd)
    if denied:
        return Result(denied, ok=False, denied=True)
    sh = get_shell(ctx)
    out, code, timed_out = sh.run(cmd, timeout, ctx.cancelled)
    ctx.cwd = sh.cwd
    text, raw = ctx.fit(out)
    if not text.strip():
        text = "(no output)"
    if timed_out:
        text += f"\n[timed out after {timeout:.0f}s; shell restarted in {sh.cwd}. Run long jobs as `cmd > log 2>&1 &`]"
        return Result(text, ok=False, raw_tokens=raw)
    if code:
        text += f"\n[exit {code}]"
    return Result(text, ok=code == 0, raw_tokens=raw)


def toolset() -> Toolset:
    return Toolset(
        name="shell",
        summary="persistent bash",
        core=True,
        tools=[Tool("sh", "$ CMD", "bash in a persistent session (cwd/env persist); heredocs ok", _sh)],
        doc=(
            "Nonzero exit stops the batch (append `|| true` when failure is expected). stdin is "
            "/dev/null; prefix `timeout=N ` for runs over 120s. Output is compressed: prefer flags "
            "that print less (-q, --porcelain, | head, | wc -l). On macOS prefer `osascript`, "
            "`open`, `defaults`, `shortcuts run`, `mdfind` over driving the GUI."
        ),
        close=lambda ctx: ctx.state.get("shell") and ctx.state["shell"].close(),
    )
