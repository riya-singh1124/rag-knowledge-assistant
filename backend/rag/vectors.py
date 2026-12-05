"""Small vector helpers shared by the store and the local embedder."""
from __future__ import annotations

import json
import math
from typing import Sequence


def to_pgvector_literal(vector: Sequence[float]) -> str:
    """Serialise to pgvector's text format: '[0.1,0.2,...]'.

    Floats are formatted by Python (never user strings), and the result is
    always passed as a bound query parameter, never interpolated into SQL.
    """
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def parse_vector(value) -> list[float] | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [float(x) for x in value]
    if hasattr(value, "tolist"):  # numpy arrays from pgvector adapters
        return [float(x) for x in value.tolist()]
    return [float(x) for x in json.loads(str(value))]


def l2_normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        return vector
    return [x / norm for x in vector]


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        raise ValueError(f"dimension mismatch: {len(a)} != {len(b)}")
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)
