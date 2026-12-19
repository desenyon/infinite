"""Observation diffs: re-observing a UI ships only what changed."""
from __future__ import annotations

import difflib


def outline_diff(prev: str, cur: str, max_ratio: float = 0.5, context: int = 0) -> str | None:
    """Compact line diff of two outlines.

    Returns "(no change)" when identical, a +/- diff when it is meaningfully smaller than `cur`,
    or None when a full snapshot is cheaper to read (more than `max_ratio` of lines changed).
    """
    if prev == cur:
        return "(no change)"
    a, b = prev.splitlines(), cur.splitlines()
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    out: list[str] = []
    changed = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            if context and out:
                out.extend("  " + l for l in a[i1 : min(i2, i1 + context)])
            continue
        if context:
            out.extend("  " + l for l in a[max(i1 - context, 0) : i1])
        for l in a[i1:i2]:
            out.append("- " + l.strip())
        for l in b[j1:j2]:
            out.append("+ " + l.strip())
        changed += max(i2 - i1, j2 - j1)
    if changed > max_ratio * max(len(b), 1):
        return None
    return "\n".join(out)
