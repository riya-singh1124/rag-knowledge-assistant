from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class EmbeddingResult:
    vectors: list[list[float]]
    input_tokens: int
    model: str


@dataclass(frozen=True)
class ChatResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    stop_reason: str | None = None


@dataclass(frozen=True)
class ProviderConfig:
    """Everything a provider needs. Built from environment variables by Django
    settings; secrets are never hard-coded or logged."""

    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    openai_embedding_model: str = "text-embedding-3-small"
    openai_chat_model: str = "gpt-4o-mini"
    anthropic_chat_model: str = "claude-sonnet-5-5"
    embedding_dimensions: int = 1536
    request_timeout_s: float = 30.0
    max_retries: int = 2
    max_output_tokens: int = 700
    temperature: float | None = 0.1
    extra: dict = field(default_factory=dict)


class EmbeddingProvider(Protocol):
    name: str
    model: str

    def embed(self, texts: list[str]) -> EmbeddingResult: ...


class ChatProvider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str) -> ChatResult: ...
