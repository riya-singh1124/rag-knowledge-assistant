"""Provider registry.

EMBEDDING_PROVIDER: "gemini" | "openai" | "local"
LLM_PROVIDER:       "gemini" | "openai" | "anthropic" | "local"

The chat provider can also be chosen per request from the enabled set.
"""
from __future__ import annotations

from ..errors import FailureMode, RagError
from .anthropic_provider import AnthropicChat
from .base import (
    ChatProvider,
    ChatResult,
    EmbeddingProvider,
    EmbeddingResult,
    ProviderConfig,
)
from .local import ExtractiveChat, HashingEmbeddings
from .openai_provider import GeminiChat, GeminiEmbeddings, OpenAIChat, OpenAIEmbeddings

EMBEDDING_PROVIDERS = {"gemini": GeminiEmbeddings, "openai": OpenAIEmbeddings, "local": HashingEmbeddings}
CHAT_PROVIDERS = {
    "gemini": GeminiChat,
    "openai": OpenAIChat,
    "anthropic": AnthropicChat,
    "local": ExtractiveChat,
}


def get_embedding_provider(name: str, config: ProviderConfig) -> EmbeddingProvider:
    try:
        return EMBEDDING_PROVIDERS[name](config)
    except KeyError:
        raise RagError(
            FailureMode.PROVIDER_NOT_CONFIGURED, f"Unknown embedding provider '{name}'."
        ) from None


def get_chat_provider(name: str, config: ProviderConfig) -> ChatProvider:
    try:
        return CHAT_PROVIDERS[name](config)
    except KeyError:
        raise RagError(
            FailureMode.PROVIDER_NOT_CONFIGURED, f"Unknown chat provider '{name}'."
        ) from None


__all__ = [
    "ChatProvider",
    "ChatResult",
    "EmbeddingProvider",
    "EmbeddingResult",
    "ProviderConfig",
    "CHAT_PROVIDERS",
    "EMBEDDING_PROVIDERS",
    "get_chat_provider",
    "get_embedding_provider",
]
