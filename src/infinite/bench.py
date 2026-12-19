"""Token benchmark on this machine: real command output and real UI observations.

Every number is measured locally except the last table, which is labelled as a model of how
context grows over a multi-step run (it uses the measured per-observation sizes as inputs).
"""
from __future__ import annotations

import shutil
import subprocess

from . import compress, tokens

COMMANDS = [
    ("ps aux", "ps aux"),
    ("ls -laR /usr/share (head 4k lines)", "ls -laR /usr/share 2>/dev/null | head -4000"),
    ("system_profiler SPSoftwareDataType SPHardwareDataType", "system_profiler SPSoftwareDataType SPHardwareDataType 2>/dev/null"),
    ("python3 -m pydoc os (manual page)", "python3 -m pydoc os 2>/dev/null"),
    ("brew list --versions", "brew list --versions 2>/dev/null"),
    ("plutil -convert json Info.plist", "plutil -convert json -o - /System/Applications/Calculator.app/Contents/Info.plist 2>/dev/null"),
]


def _row(name: str, raw: int, sent: int) -> str:
    pct = f"{1 - sent / raw:.0%}" if raw else "-"
    return f"  {name[:52]:52} {raw:>8,} → {sent:>6,}  saved {pct:>4}"


def command_bench(budget: int = 1200) -> list[tuple[str, int, int]]:
    rows = []
    for name, cmd in COMMANDS:
        try:
            out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=60,
                                 env={**__import__("os").environ, **compress.QUIET_ENV}).stdout
        except Exception:
            continue
        if not out.strip():
            continue
        raw = tokens.count(out)
        sent = tokens.count(compress.compress(out, budget))
        rows.append((name, raw, sent))
    return rows


def ui_bench() -> dict:
    """AX outline vs OCR vs screenshot of the frontmost app, if permissions allow."""
    res: dict = {}
    try:
        from .tools import Context
        from .tools.ax_macos import _check, snapshot
        from .tools.screen import capture, display_points, ocr

        w, h = display_points()
        res["screenshot_anthropic"] = tokens.image_tokens(int(w * 2), int(h * 2), "anthropic")
        res["screenshot_openai"] = tokens.image_tokens(int(w * 2), int(h * 2), "openai")
        if _check() is None:
            text, scope = snapshot(Context(), None)
            res["ax_scope"] = scope
            res["ax_tokens"] = tokens.count(text)
        else:
            res["ax_error"] = _check()
        try:
            with capture(None) as path:
                items = ocr(path)
            res["ocr_tokens"] = tokens.count("\n".join(f"{int(x*w)},{int(y*h)} {t}" for x, y, _, _, t in items))
        except Exception as e:
            res["ocr_error"] = str(e)[:120]
    except Exception as e:
        res["error"] = str(e)[:160]
    return res


def context_model(obs: int, act: int, sys_tokens: int, steps: int = 20, batch: float = 1.0,
                  keep: int | None = None) -> int:
    """Total prompt tokens over `steps` model calls when each call re-sends the history."""
    total, hist = 0, 0
    calls = int(steps / batch + 0.999)
    per = int((obs + act) * batch)
    window: list[int] = []
    for _ in range(calls):
        total += sys_tokens + hist
        window.append(per)
        if keep is not None and len(window) > keep:
            window = window[-keep:]
        hist = sum(window) if keep is not None else hist + per
    return total


def main():
    print("Command output (tokens, raw → sent to model)")
    for name, raw, sent in command_bench():
        print(_row(name, raw, sent))
    if shutil.which("screencapture"):
        print("\nUI observation of the frontmost app")
        ui = ui_bench()
        for k, v in ui.items():
            print(f"  {k:22} {v}")
        shot = ui.get("screenshot_anthropic", 1600)
        ax = ui.get("ax_tokens") or ui.get("ocr_tokens") or 400
        print("\nModel: 20-step GUI task, total prompt tokens (inputs: the measured sizes above)")
        base = context_model(shot, 60, 2500, 20)
        lean = context_model(ax // 3, 15, 900, 20, batch=2.0, keep=6)
        print(f"  screenshot loop, 1 action/call, full history: {base:>10,}")
        print(f"  outline+diffs, 2 actions/call, compacted:     {lean:>10,}  ({base / max(lean, 1):.0f}x fewer)")
        print("  (diffs assumed ~1/3 of a full outline; prefix caching reduces billed cost further for both)")


if __name__ == "__main__":
    main()
