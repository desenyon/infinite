"""Lossy-but-safe compression of command output before it reaches a model.

Every transform preserves the information a model acts on (errors, final state, counts) and drops
what it never needs (colour codes, progress redraws, repeated lines, the middle of huge logs).
"""
from __future__ import annotations

import json
import re

from . import tokens

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
DIGITS_RE = re.compile(r"\d+")
HEX_RE = re.compile(r"\b[0-9a-f]{7,}\b")
SALIENT_RE = re.compile(
    r"error|exception|traceback|fatal|fail|panic|denied|not found|no such|undefined|"
    r"warning|assert|refused|timeout|cannot|can't|invalid|E\d{3,}|^\s*at\s|^\s*File \"",
    re.I,
)

# Environment that makes CLIs emit less noise. Applied to every shell the runtime starts.
QUIET_ENV = {
    "NO_COLOR": "1",
    "CLICOLOR": "0",
    "FORCE_COLOR": "0",
    "PY_COLORS": "0",
    "TERM": "dumb",
    "CI": "1",
    "PAGER": "cat",
    "GIT_PAGER": "cat",
    "MANPAGER": "cat",
    "LESS": "-FRX",
    "PIP_PROGRESS_BAR": "off",
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    "NPM_CONFIG_PROGRESS": "false",
    "NPM_CONFIG_FUND": "false",
    "NPM_CONFIG_UPDATE_NOTIFIER": "false",
    "HOMEBREW_NO_AUTO_UPDATE": "1",
    "HOMEBREW_NO_ENV_HINTS": "1",
    "HOMEBREW_NO_EMOJI": "1",
    "PYTHONUNBUFFERED": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "CARGO_TERM_COLOR": "never",
    "CARGO_TERM_PROGRESS_WHEN": "never",
    "DOCKER_CLI_HINTS": "false",
    "UV_NO_PROGRESS": "1",
}


def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


def resolve_cr(s: str) -> str:
    """Apply carriage-return redraws: keep only what a terminal would finally show per line."""
    if "\r" not in s:
        return s
    out = []
    for line in s.split("\n"):
        if "\r" in line:
            parts = [p for p in line.rstrip("\r").split("\r")]
            line = parts[-1] if parts else ""
        out.append(line)
    return "\n".join(out)


def _shape(line: str) -> str:
    return DIGITS_RE.sub("#", HEX_RE.sub("@", line.strip()))


def collapse_runs(lines: list[str], min_run: int = 3) -> list[str]:
    """Collapse runs of identical or same-shape lines (counters, progress, repeated warnings)."""
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        j = i + 1
        shape = _shape(lines[i])
        progress = lines[i].startswith(("Downloading ", "Uploading "))
        while j < n and (lines[j] == lines[i] or (progress and _shape(lines[j]) == shape)):
            j += 1
        run = j - i
        if run >= min_run and shape:
            if all(lines[k] == lines[i] for k in range(i, j)):
                out.append(f"{lines[i]}  [×{run}]")
            else:
                out.append(lines[i])
                out.append(f"  … {run - 2} similar lines …")
                out.append(lines[j - 1])
        elif run >= min_run:  # run of blank lines
            out.append("")
        else:
            out.extend(lines[i:j])
        i = j
    return out


def clip_line(line: str, max_chars: int) -> str:
    if len(line) <= max_chars:
        return line
    keep = max_chars - 24
    return f"{line[: keep // 2 + keep // 4]} …[+{len(line) - keep} chars]… {line[-(keep // 4):]}"


def head_tail(lines: list[str], budget: int, salient_cap: int = 12) -> list[str]:
    """Fit lines into a token budget: keep head + tail, plus salient lines from the middle."""
    total = sum(tokens.count(l) + 1 for l in lines)
    if total <= budget:
        return lines
    head_b, tail_b = int(budget * 0.35), int(budget * 0.45)
    mid_b = budget - head_b - tail_b
    h, used = 0, 0
    while h < len(lines) and used + tokens.count(lines[h]) + 1 <= head_b:
        used += tokens.count(lines[h]) + 1
        h += 1
    t, used = len(lines), 0
    while t > h and used + tokens.count(lines[t - 1]) + 1 <= tail_b:
        t -= 1
        used += tokens.count(lines[t]) + 1
    middle = lines[h:t]
    picked: list[tuple[int, str]] = []
    used = 0
    for idx, line in enumerate(middle):
        if len(picked) >= salient_cap:
            break
        if SALIENT_RE.search(line):
            c = tokens.count(line) + 1
            if used + c > mid_b:
                break
            picked.append((idx, line))
            used += c
    out = lines[:h]
    cursor = 0
    for idx, line in picked:
        if idx > cursor:
            out.append(f"  … {idx - cursor} lines elided …")
        out.append(line)
        cursor = idx + 1
    if len(middle) > cursor:
        out.append(f"  … {len(middle) - cursor} lines elided …")
    out.extend(lines[t:])
    return out


def outline_json(value, max_items: int = 5, max_str: int = 120, depth: int = 0, max_depth: int = 6):
    """Shrink a JSON value: long arrays sampled, long strings clipped, deep nesting summarized."""
    if depth >= max_depth:
        if isinstance(value, dict):
            return f"{{…{len(value)} keys}}"
        if isinstance(value, list):
            return f"[…{len(value)} items]"
    if isinstance(value, dict):
        return {k: outline_json(v, max_items, max_str, depth + 1, max_depth) for k, v in value.items()}
    if isinstance(value, list):
        items = [outline_json(v, max_items, max_str, depth + 1, max_depth) for v in value[:max_items]]
        if len(value) > max_items:
            items.append(f"…+{len(value) - max_items} more")
        return items
    if isinstance(value, str) and len(value) > max_str:
        return value[:max_str] + f"…[+{len(value) - max_str}]"
    return value


def _maybe_json(text: str, budget: int) -> str | None:
    s = text.strip()
    if not s or s[0] not in "[{" or len(s) < 200:
        return None
    try:
        value = json.loads(s)
    except Exception:
        return None
    compact = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    if tokens.count(compact) <= budget:
        return compact
    for items, strs in ((8, 200), (4, 100), (2, 60), (1, 40)):
        out = json.dumps(outline_json(value, items, strs), separators=(",", ":"), ensure_ascii=False)
        if tokens.count(out) <= budget:
            return out
    return None


def compress(text: str, budget: int = 1200, max_line: int = 400) -> str:
    """Full pipeline. `budget` is the token ceiling for the returned text."""
    if not text:
        return ""
    text = resolve_cr(strip_ansi(text)).replace("\t", "    ")
    js = _maybe_json(text, budget)
    if js is not None:
        return js
    lines = [l.rstrip() for l in text.split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    lines = [clip_line(l, max_line) for l in lines]
    lines = collapse_runs(lines)
    lines = head_tail(lines, budget)
    return "\n".join(lines)
