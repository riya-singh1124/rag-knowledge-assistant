"""Token counting.

Uses tiktoken when it is installed (exact for OpenAI models, a close estimate for
Claude); otherwise falls back to the common ~4 characters per token heuristic so
the pipeline still runs in minimal environments.
"""
from __future__ import annotations

import math
from functools import lru_cache

try:  # pragma: no cover - depends on environment
    import tiktoken
except ImportError:  # pragma: no cover
    tiktoken = None


@lru_cache(maxsize=1)
def _encoder():
    if tiktoken is None:
        return None
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception:  # encoding files unavailable offline
        return None


def count_tokens(text: str) -> int:
    if not text:
        return 0
    enc = _encoder()
    if enc is not None:
        return len(enc.encode(text, disallowed_special=()))
    return max(1, math.ceil(len(text) / 4))
