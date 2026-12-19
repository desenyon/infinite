"""Line-oriented action protocol.

Why not JSON tool calls: a JSON call costs ~25-60 output tokens of scaffolding per action and every
tool schema rides in the prompt on every step. One command per line costs a handful of tokens,
batches naturally, and works on models with no native tool calling.

Grammar (one action per line; anything else is ignored as a note):
    $ <shell command>                  shell; `<<TAG` heredocs continue until a line == TAG
    ```sh ... ```                      multi-line shell block
    <command> [args...]                registered command (shlex-split args)
    <command> [args...] <<TAG          ...with a body, terminated by a line == TAG
    done <result>                      finish
    ask <question>                     ask the user
    # note                             free-form note (kept out of history)
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1\s*$")
FENCE_RE = re.compile(r"^```\s*(sh|bash|zsh|shell|console)?\s*$")


@dataclass
class Action:
    name: str
    args: list[str] = field(default_factory=list)
    argstr: str = ""
    body: str | None = None
    raw: str = ""
    partial: bool = False  # heredoc/fence still open at end of input (streaming)

    def __str__(self) -> str:
        return self.raw


@dataclass
class Parsed:
    actions: list[Action]
    notes: list[str]


def _split(s: str) -> list[str]:
    try:
        return shlex.split(s, posix=True)
    except ValueError:
        return s.split()


def parse(text: str, commands: set[str]) -> Parsed:
    lines = text.replace("\r\n", "\n").split("\n")
    actions: list[Action] = []
    notes: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        i += 1
        if not s:
            continue
        fence = FENCE_RE.match(s)
        if fence and fence.group(1):
            body: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            closed = i < len(lines)
            i += 1  # closing fence
            cmd = "\n".join(body).strip()
            if cmd or not closed:
                actions.append(Action("sh", [], cmd, None, "```sh\n" + cmd + "\n```", partial=not closed))
            continue
        if s.startswith("```"):
            continue
        if s.startswith("#"):
            notes.append(s.lstrip("# "))
            continue
        if s.startswith("$ ") or s == "$":
            cmd = s[1:].strip()
            raw = [s]
            m = HEREDOC_RE.search(cmd)
            closed = True
            if m:
                tag, closed = m.group(2), False
                while i < len(lines):
                    raw.append(lines[i])
                    cmd += "\n" + lines[i]
                    i += 1
                    if lines[i - 1].strip() == tag:
                        closed = True
                        break
            if cmd:
                actions.append(Action("sh", [], cmd, None, "\n".join(raw), partial=not closed))
            continue
        head, _, rest = s.partition(" ")
        head = head.rstrip(":")
        if head in ("done", "ask"):
            actions.append(Action(head, [rest.strip()] if rest.strip() else [], rest.strip(), None, s))
            if head == "done":
                break
            continue
        if head not in commands:
            notes.append(s)
            continue
        body = None
        raw = [s]
        m = HEREDOC_RE.search(rest)
        if m:
            tag = m.group(2)
            rest = rest[: m.start()].rstrip()
            buf: list[str] = []
            while i < len(lines) and lines[i].strip() != tag:
                buf.append(lines[i])
                i += 1
            raw.extend(buf)
            closed = i < len(lines)
            if closed:
                raw.append(lines[i])
                i += 1
            body = "\n".join(buf)
            actions.append(Action(head, _split(rest), rest.strip(), body, "\n".join(raw), partial=not closed))
            continue
        actions.append(Action(head, _split(rest), rest.strip(), body, "\n".join(raw)))
    return Parsed(actions, notes)


class StreamParser:
    """Parse completed records only once."""

    def __init__(self, commands):
        self.commands = commands
        self.pending = ""
        self.block = []
        self.tag = None

    def feed(self, chunk):
        lines = (self.pending + chunk).split("\n")
        self.pending = lines.pop()
        actions = []
        for line in lines:
            self.block.append(line)
            if self.tag is not None:
                closed = line.strip().startswith(chr(96)*3) if self.tag == "" else line.strip() == self.tag
                if not closed:
                    continue
            parsed = parse("\n".join(self.block), self.commands)
            if parsed.actions and parsed.actions[-1].partial:
                tag = HEREDOC_RE.search(line.strip())
                self.tag = tag.group(2) if tag else ""
                continue
            self.block.clear()
            self.tag = None
            actions.extend(parsed.actions)
        return actions
