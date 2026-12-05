"""Offline providers for development, demos and tests.

* HashingEmbeddings: feature-hashed unigrams + bigrams, L2-normalised. Purely
  lexical, but deterministic and good enough to exercise the whole pipeline
  (including pgvector search) without an API key.
* ExtractiveChat: picks the sentences from the supplied sources that overlap
  most with the question and returns them with [n] citations. No generation,
  so it can't hallucinate - useful as a baseline.
"""
from __future__ import annotations

import hashlib
import html
import re

from ..prompts import INSUFFICIENT_CONTEXT
from ..tokens import count_tokens
from ..vectors import l2_normalize
from .base import ChatResult, EmbeddingResult, ProviderConfig

_TOKEN = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an the and or of to in on for is are was were be been it this that with as at by "
    "from what which who whom how why when where does do did can could should would i you "
    "we they he she its their our your".split()
)
_SOURCE_BLOCK = re.compile(r'<source id="(\d+)"[^>]*>\n(.*?)\n</source>', re.S)
_QUESTION = re.compile(r"Question:\s*(.*?)\n\nAnswer with citations:", re.S)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _terms(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS]


class HashingEmbeddings:
    name = "local"
    model = "local-hash-embedding"

    def __init__(self, config: ProviderConfig) -> None:
        self._dims = config.embedding_dimensions

    def _bucket(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        return value % self._dims, (1.0 if (value >> 63) & 1 else -1.0)

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dims
        terms = _terms(text)
        features = terms + [f"{a}_{b}" for a, b in zip(terms, terms[1:])]
        for feature in features:
            idx, sign = self._bucket(feature)
            vec[idx] += sign
        return l2_normalize(vec)

    def embed(self, texts: list[str]) -> EmbeddingResult:
        return EmbeddingResult(
            vectors=[self._embed_one(t) for t in texts],
            input_tokens=sum(count_tokens(t) for t in texts),
            model=self.model,
        )


class ExtractiveChat:
    name = "local"
    model = "local-extractive"

    def __init__(self, config: ProviderConfig, max_sentences: int = 3) -> None:
        self._max_sentences = max_sentences

    def complete(self, system: str, user: str) -> ChatResult:
        q_match = _QUESTION.search(user)
        question_terms = set(_terms(q_match.group(1) if q_match else user))
        scored: list[tuple[float, int, str]] = []
        for number, body in _SOURCE_BLOCK.findall(user):
            for sentence in _SENTENCE.split(html.unescape(body)):
                sentence = " ".join(sentence.split())
                terms = set(_terms(sentence))
                if not terms:
                    continue
                overlap = len(terms & question_terms)
                if overlap:
                    scored.append((overlap / (len(terms) ** 0.5), int(number), sentence))

        scored.sort(key=lambda s: s[0], reverse=True)
        picked = scored[: self._max_sentences]
        if not picked:
            text = INSUFFICIENT_CONTEXT
        else:
            text = " ".join(
                f"{s.rstrip('.!?')}. [{n}]" for _, n, s in picked
            )
        return ChatResult(
            text=text,
            input_tokens=count_tokens(system) + count_tokens(user),
            output_tokens=count_tokens(text),
            model=self.model,
            stop_reason="end",
        )
