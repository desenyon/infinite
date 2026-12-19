"""Token estimation for text and images, provider-aware."""
from __future__ import annotations

import math
from functools import lru_cache


@lru_cache(maxsize=1)
def _encoder():
    try:
        import tiktoken

        return tiktoken.get_encoding("o200k_base")
    except Exception:
        return None


def count(text: str) -> int:
    """Approximate token count. Exact for OpenAI o200k when tiktoken is installed."""
    if not text:
        return 0
    enc = _encoder()
    if enc is not None:
        return len(enc.encode(text, disallowed_special=()))
    # Heuristic calibrated on mixed code/prose: ~3.6 chars/token; whitespace runs are cheap.
    return max(1, math.ceil(len(text) / 3.6))


def image_tokens(width: int, height: int, provider: str = "anthropic") -> int:
    """Input-token cost of one image as billed by the provider."""
    if width <= 0 or height <= 0:
        return 0
    if provider == "anthropic":
        # Images are downscaled so the long edge <= 1568 and area <= ~1.15MP; cost = w*h/750.
        s = min(1.0, 1568 / max(width, height), math.sqrt(1_150_000 / (width * height)))
        return math.ceil((width * s) * (height * s) / 750)
    # OpenAI high detail: fit in 2048x2048, shortest side -> 768, 512px tiles.
    w, h = float(width), float(height)
    s = min(1.0, 2048 / max(w, h))
    w, h = w * s, h * s
    s = min(1.0, 768 / min(w, h))
    w, h = w * s, h * s
    return 85 + 170 * math.ceil(w / 512) * math.ceil(h / 512)
