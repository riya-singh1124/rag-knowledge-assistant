"""Builds provider objects and the price book from Django settings."""
from __future__ import annotations

from functools import lru_cache

from django.conf import settings

from rag.errors import FailureMode, RagError
from rag.pricing import PriceBook
from rag.providers import (
    ChatProvider,
    EmbeddingProvider,
    ProviderConfig,
    get_chat_provider,
    get_embedding_provider,
)


def provider_config() -> ProviderConfig:
    rag = settings.RAG
    temperature = rag["LLM_TEMPERATURE"]
    return ProviderConfig(
        openai_api_key=rag["OPENAI_API_KEY"],
        anthropic_api_key=rag["ANTHROPIC_API_KEY"],
        openai_embedding_model=rag["OPENAI_EMBEDDING_MODEL"],
        openai_chat_model=rag["OPENAI_CHAT_MODEL"],
        anthropic_chat_model=rag["ANTHROPIC_CHAT_MODEL"],
        gemini_api_key=rag["GEMINI_API_KEY"],
        gemini_base_url=rag["GEMINI_BASE_URL"],
        gemini_chat_model=rag["GEMINI_CHAT_MODEL"],
        gemini_embedding_model=rag["GEMINI_EMBEDDING_MODEL"],
        gemini_reasoning_effort=rag["GEMINI_REASONING_EFFORT"] or None,
        embedding_dimensions=rag["EMBEDDING_DIMENSIONS"],
        request_timeout_s=rag["LLM_TIMEOUT_S"],
        max_retries=rag["LLM_MAX_RETRIES"],
        max_output_tokens=rag["LLM_MAX_OUTPUT_TOKENS"],
        temperature=None if temperature in (None, "", "none") else float(temperature),
    )


def embedding_provider() -> EmbeddingProvider:
    return get_embedding_provider(settings.RAG["EMBEDDING_PROVIDER"], provider_config())


def chat_provider(name: str | None = None) -> ChatProvider:
    name = name or settings.RAG["LLM_PROVIDER"]
    if name not in settings.RAG["ENABLED_LLM_PROVIDERS"]:
        raise RagError(FailureMode.VALIDATION_ERROR, f"Provider '{name}' is not enabled.")
    return get_chat_provider(name, provider_config())


def provider_status() -> dict:
    """Which providers are usable - booleans only, never key material."""
    rag = settings.RAG
    has_key = {
        "openai": bool(rag["OPENAI_API_KEY"]),
        "anthropic": bool(rag["ANTHROPIC_API_KEY"]),
        "gemini": bool(rag["GEMINI_API_KEY"]),
        "local": True,
    }
    return {
        "embedding_provider": rag["EMBEDDING_PROVIDER"],
        "embedding_ready": has_key.get(rag["EMBEDDING_PROVIDER"], False),
        "default_llm_provider": rag["LLM_PROVIDER"],
        "llm_providers": [
            {"name": name, "configured": has_key.get(name, False)}
            for name in rag["ENABLED_LLM_PROVIDERS"]
        ],
    }


@lru_cache(maxsize=1)
def price_book() -> PriceBook:
    rag = settings.RAG
    book = PriceBook.from_json_override(rag["MODEL_PRICING_JSON"] or None)
    if rag["GEMINI_FREE_TIER"]:
        # Free tier: record $0 as a *known* cost so the dashboard doesn't warn.
        book.set_free(rag["GEMINI_CHAT_MODEL"], rag["GEMINI_EMBEDDING_MODEL"])
    return book
