from __future__ import annotations

from ..errors import FailureMode, RagError
from .base import ChatResult, EmbeddingResult, ProviderConfig


def _client(config: ProviderConfig):
    if not config.openai_api_key:
        raise RagError(
            FailureMode.PROVIDER_NOT_CONFIGURED,
            "OpenAI is not configured on the server.",
            detail="OPENAI_API_KEY is empty",
        )
    try:
        import openai
    except ImportError as exc:  # pragma: no cover
        raise RagError(
            FailureMode.PROVIDER_NOT_CONFIGURED, "OpenAI SDK is not installed."
        ) from exc
    return openai, openai.OpenAI(
        api_key=config.openai_api_key,
        timeout=config.request_timeout_s,
        max_retries=config.max_retries,
    )


def _translate(openai, exc: Exception) -> RagError:
    """Map SDK exceptions onto the failure taxonomy."""
    detail = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, openai.APITimeoutError):
        return RagError(FailureMode.PROVIDER_TIMEOUT, "The model provider timed out.", detail=detail)
    if isinstance(exc, openai.RateLimitError):
        return RagError(FailureMode.PROVIDER_RATE_LIMIT, "The model provider is rate limiting requests.", detail=detail)
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return RagError(FailureMode.PROVIDER_AUTH, "The server's model credentials were rejected.", detail=detail)
    if isinstance(exc, openai.APIConnectionError):
        return RagError(FailureMode.PROVIDER_CONNECTION, "Could not reach the model provider.", detail=detail)
    return RagError(FailureMode.PROVIDER_ERROR, "The model provider returned an error.", detail=detail)


class OpenAIEmbeddings:
    name = "openai"

    def __init__(self, config: ProviderConfig) -> None:
        self._config = config
        self.model = config.openai_embedding_model

    def embed(self, texts: list[str]) -> EmbeddingResult:
        openai, client = _client(self._config)
        try:
            resp = client.embeddings.create(
                model=self.model,
                input=texts,
                dimensions=self._config.embedding_dimensions,
            )
        except openai.OpenAIError as exc:
            raise _translate(openai, exc) from exc
        ordered = sorted(resp.data, key=lambda d: d.index)
        return EmbeddingResult(
            vectors=[list(d.embedding) for d in ordered],
            input_tokens=getattr(resp.usage, "prompt_tokens", 0) or 0,
            model=self.model,
        )


class OpenAIChat:
    name = "openai"

    def __init__(self, config: ProviderConfig) -> None:
        self._config = config
        self.model = config.openai_chat_model

    def complete(self, system: str, user: str) -> ChatResult:
        openai, client = _client(self._config)
        kwargs = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_completion_tokens": self._config.max_output_tokens,
        }
        if self._config.temperature is not None:
            kwargs["temperature"] = self._config.temperature
        try:
            resp = client.chat.completions.create(**kwargs)
        except openai.OpenAIError as exc:
            raise _translate(openai, exc) from exc
        choice = resp.choices[0]
        usage = resp.usage
        return ChatResult(
            text=(choice.message.content or "").strip(),
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            model=resp.model or self.model,
            stop_reason=choice.finish_reason,
        )
