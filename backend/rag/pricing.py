"""Token cost accounting.

Prices are USD per 1M tokens. They change often, so the defaults below can be
overridden (or extended) at runtime with the MODEL_PRICING_JSON environment
variable, e.g.

    MODEL_PRICING_JSON='{"my-model": {"input": 1.0, "output": 4.0}}'

Unknown models are costed at 0 and flagged so the gap shows up in logs instead
of silently under-reporting spend.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal

_MILLION = Decimal(1_000_000)
_QUANT = Decimal("0.00000001")


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: Decimal
    output_per_mtok: Decimal = Decimal(0)


# Defaults: verify against provider pricing pages before relying on them.
DEFAULT_PRICES: dict[str, ModelPrice] = {
    # Embeddings
    "text-embedding-3-small": ModelPrice(Decimal("0.02")),
    "text-embedding-3-large": ModelPrice(Decimal("0.13")),
    # OpenAI chat
    "gpt-4o-mini": ModelPrice(Decimal("0.15"), Decimal("0.60")),
    "gpt-4o": ModelPrice(Decimal("2.50"), Decimal("10.00")),
    # Anthropic chat
    "claude-sonnet-5-5": ModelPrice(Decimal("2.00"), Decimal("10.00")),
    # Offline/local providers are free
    "local-hash-embedding": ModelPrice(Decimal(0)),
    "local-extractive": ModelPrice(Decimal(0), Decimal(0)),
}


@dataclass(frozen=True)
class Cost:
    usd: Decimal
    known: bool


class PriceBook:
    def __init__(self, prices: dict[str, ModelPrice] | None = None) -> None:
        self._prices = dict(DEFAULT_PRICES if prices is None else prices)

    @classmethod
    def from_json_override(cls, raw: str | None) -> "PriceBook":
        book = cls()
        if raw:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("MODEL_PRICING_JSON must be a JSON object")
            for model, entry in data.items():
                book._prices[str(model)] = ModelPrice(
                    Decimal(str(entry.get("input", 0))),
                    Decimal(str(entry.get("output", 0))),
                )
        return book

    def set_free(self, *models: str) -> None:
        for model in models:
            if model:
                self._prices[model] = ModelPrice(Decimal(0), Decimal(0))

    def cost(self, model: str, input_tokens: int, output_tokens: int = 0) -> Cost:
        price = self._prices.get(model)
        if price is None:
            return Cost(Decimal(0), known=False)
        usd = (
            Decimal(input_tokens) * price.input_per_mtok
            + Decimal(output_tokens) * price.output_per_mtok
        ) / _MILLION
        return Cost(usd.quantize(_QUANT), known=True)
