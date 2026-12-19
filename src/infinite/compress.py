"""Lossy-but-safe compression of command output before it reaches a model.

Prioritize errors, final state and counts over colour codes, progress redraws and repetitive logs.
The budget is measured by the configured token estimator.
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
    r"warning|assert|refused|timeout|cannot|can't|invalid|e\d{3,}|^\s*at\s|^\s*file \"|"
    r"(?:http(?:/[\d.]+)?|status)[:= ]+[45]\d\d\b",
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
    return ANSI_RE.sub("", s) if "\x1b" in s else s


def resolve_cr(s: str) -> str:
    """Apply carriage-return redraws: keep only what a terminal would finally show per line."""
    if "\r" not in s:
        return s
    out = []
    for line in s.split("\n"):
        if "\r" in line:
            line = line.rstrip("\r").rpartition("\r")[2]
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
        first = lines[i]
        # Shape matching is expensive and could discard changing status
        # codes. Only use it for non-diagnostic transfer progress.
        shape = None
        if first.startswith(("Downloading ", "Uploading ")) and not SALIENT_RE.search(first.lower()):
            shape = _shape(first)
        identical = True
        while j < n:
            other = lines[j]
            if other != first:
                if not shape or SALIENT_RE.search(other.lower()) or _shape(other) != shape:
                    break
                identical = False
            j += 1
        run = j - i
        if run >= min_run and first.strip():
            if identical:
                out.append(f"{first}  [×{run}]")
            else:
                out.append(first)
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
    if max_chars <= 0:
        return ""
    if max_chars < 28:
        return line[:max_chars - 1] + "…"
    # Include both ends, even when a tiny budget leaves only a few characters.
    keep = max_chars - 24
    tail = max(1, keep // 4)
    return f"{line[:keep-tail]} …[+{len(line) - keep} chars]… {line[-tail:]}"


def _fit_line(line: str, limit: int) -> str:
    """Bound even a minified line, without splitting encoded Unicode."""
    if limit <= 0:
        return ""
    if tokens.count(line) <= limit:
        return line
    lo, hi = 0, len(line)
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if tokens.count(clip_line(line, mid)) <= limit:
            lo = mid
        else:
            hi = mid
    return clip_line(line, lo)


def head_tail(lines: list[str], budget: int, salient_cap: int = 12) -> list[str]:
    """Reserve space for ends, then include affordable diagnostics and omission counts."""
    if not lines or budget <= 0:
        return []
    text = "\n".join(lines)
    if tokens.count(text) <= budget:
        return lines
    if len(lines) == 1 or budget < 16:
        return [_fit_line(text, budget)]

    def edge(rows, limit):
        kept = []
        for row in rows:
            cost = tokens.count(row) + 1
            if cost > limit:
                if not kept:
                    kept.append(_fit_line(row, limit - 1))
                break
            kept.append(row)
            limit -= cost
        return kept

    head = edge(lines, int(budget * 0.35))
    tail = edge(reversed(lines), int(budget * 0.40))
    start, end = len(head), len(lines) - len(tail)
    middle = []
    available = budget - tokens.count("\n".join(head + tail)) - 1
    cursor = start
    # Account for the omission marker before each diagnostic and at the end.
    # A long traceback must not suppress a short error that follows it.
    marker_cost = tokens.count(f"… {len(lines)} lines elided …") + 1
    for idx in range(start, end):
        if salient_cap <= 0 or available <= marker_cost:
            break
        line = lines[idx]
        if not SALIENT_RE.search(line.lower()):
            continue
        cost = tokens.count(line) + 1 + (marker_cost if idx > cursor else 0)
        if cost + marker_cost > available:
            continue
        if idx > cursor:
            middle.append(f"… {idx-cursor} lines elided …")
        middle.append(line)
        cursor = idx + 1
        available -= cost
        salient_cap -= 1
    if cursor < end:
        middle.append(f"… {end-cursor} lines elided …" if available >= marker_cost else "…")
    result = head + middle + tail[::-1]
    # Token boundaries can change when rows are joined.
    combined = "\n".join(result)
    if tokens.count(combined) > budget:
        return [_fit_line(combined, budget)]
    return result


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
        # Include the last record when sampling, e.g. a job's final status.
        sample_tail = len(value) > max_items >= 2
        stop = max_items - 1 if sample_tail else max_items
        items = [outline_json(v, max_items, max_str, depth + 1, max_depth) for v in value[:stop]]
        if len(value) > max_items:
            items.append(f"…+{len(value) - max_items} more")
        if sample_tail:
            items.append(outline_json(value[-1], max_items, max_str, depth + 1, max_depth))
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
    if not text or budget <= 0 or max_line <= 0:
        return ""
    text = resolve_cr(strip_ansi(text)).replace("\t", "    ")
    js = _maybe_json(text, budget)
    if js is not None:
        return js
    lines = [l.rstrip() for l in text.split("\n")]
    start = 0
    while start < len(lines) and not lines[start]:
        start += 1
    while lines and not lines[-1]:
        lines.pop()
    # Compare original rows before clipping. Distinct long lines can have
    # identical visible prefixes and suffixes after clipping.
    lines = [clip_line(l, max_line) for l in collapse_runs(lines[start:])]
    lines = head_tail(lines, budget)
    return "\n".join(lines)
