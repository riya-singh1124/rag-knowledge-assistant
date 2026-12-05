"""Structure-aware chunking with token budgets and overlap.

Text is first split into sentence/paragraph "units" (oversized units are split
on words, and oversized words on characters). Units are then packed greedily
into chunks of at most `chunk_size` tokens. Consecutive chunks share roughly
`chunk_overlap` tokens of trailing context so that facts spanning a boundary
are still retrievable.

Each chunk keeps its character offsets into the source text, which lets the UI
point to exactly where a cited passage came from.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterator

from .tokens import count_tokens

# Sentence end (., !, ? plus optional closing quotes/brackets) before
# whitespace, a blank line (paragraph break), or the end of a markdown heading
# line (so "## Title" becomes its own unit instead of fusing with the next
# sentence).
_BOUNDARY = re.compile(r"[.!?]+[\"')\]]*(?=\s)|\n\s*\n|(?m:^#{1,6}[ \t][^\n]*\n)")
_WORD = re.compile(r"\S+")


@dataclass(frozen=True)
class TextChunk:
    ordinal: int
    text: str
    start_char: int
    end_char: int
    token_count: int


@dataclass(frozen=True)
class _Unit:
    start: int
    end: int
    tokens: int


def _trimmed(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if start < end:
        yield start, end


def _sentence_spans(text: str) -> Iterator[tuple[int, int]]:
    pos = 0
    for match in _BOUNDARY.finditer(text):
        yield from _trimmed(text, pos, match.end())
        pos = match.end()
    yield from _trimmed(text, pos, len(text))


def _split_oversized(
    text: str, start: int, end: int, max_tokens: int, counter: Callable[[str], int]
) -> Iterator[_Unit]:
    """Split a span that is too large on word boundaries (then characters).

    Windows are measured on the real span (including whitespace) so the budget
    holds for any tokenizer.
    """
    window_start: int | None = None
    window_end = start
    window_tokens = 0
    for word in _WORD.finditer(text, start, end):
        w_start, w_end = word.span()

        if counter(word.group()) > max_tokens:
            # Flush the current window, then hard-split the giant "word",
            # halving each piece until it fits the budget.
            if window_start is not None:
                yield _Unit(window_start, window_end, window_tokens)
                window_start, window_tokens = None, 0
            s = w_start
            while s < w_end:
                e = min(s + max_tokens * 3, w_end)
                while e - s > 1 and counter(text[s:e]) > max_tokens:
                    e = s + (e - s) // 2
                yield _Unit(s, e, counter(text[s:e]))
                s = e
            continue

        if window_start is not None:
            candidate = counter(text[window_start:w_end])
            if candidate > max_tokens:
                yield _Unit(window_start, window_end, window_tokens)
                window_start = None
        if window_start is None:
            window_start = w_start
            candidate = counter(text[w_start:w_end])
        window_end = w_end
        window_tokens = candidate

    if window_start is not None:
        yield _Unit(window_start, window_end, window_tokens)


def _units(text: str, max_tokens: int, counter: Callable[[str], int]) -> list[_Unit]:
    units: list[_Unit] = []
    for start, end in _sentence_spans(text):
        tokens = counter(text[start:end])
        if tokens <= max_tokens:
            units.append(_Unit(start, end, tokens))
        else:
            units.extend(_split_oversized(text, start, end, max_tokens, counter))
    return units


def chunk_text(
    text: str,
    *,
    chunk_size: int = 400,
    chunk_overlap: int = 60,
    counter: Callable[[str], int] = count_tokens,
) -> list[TextChunk]:
    if chunk_size < 16:
        raise ValueError("chunk_size must be at least 16 tokens")
    if not 0 <= chunk_overlap < chunk_size:
        raise ValueError("chunk_overlap must be >= 0 and smaller than chunk_size")

    units = _units(text, chunk_size, counter)
    chunks: list[TextChunk] = []
    i, n = 0, len(units)

    while i < n:
        # Greedily pack units into this chunk (always take at least one). The
        # unit sum is a cheap pre-check; the real span is counted to confirm.
        j, tokens = i + 1, units[i].tokens
        while j < n and tokens + units[j].tokens <= chunk_size:
            span_tokens = counter(text[units[i].start:units[j].end])
            if span_tokens > chunk_size:
                break
            tokens = span_tokens
            j += 1

        start, end = units[i].start, units[j - 1].end
        body = text[start:end]
        chunks.append(
            TextChunk(
                ordinal=len(chunks),
                text=body,
                start_char=start,
                end_char=end,
                token_count=counter(body),
            )
        )
        if j >= n:
            break

        # Step back over trailing units to create overlap, but always advance
        # by at least one unit so the loop terminates.
        k, overlap = j, 0
        while k - 1 > i and overlap + units[k - 1].tokens <= chunk_overlap:
            k -= 1
            overlap += units[k].tokens
        i = k

    return chunks
