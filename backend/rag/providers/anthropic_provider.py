from __future__ import annotations

from ..errors import FailureMode, RagError
from .base import ChatResult, ProviderConfig


def _translate(anthropic, exc: Exception) -> RagError:
    detail = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, anthropic.APITimeoutError):
        return RagError(FailureMode.PROVIDER_TIMEOUT, "The model provider timed out.", detail=detail)
    if isinstance(exc, anthropic.RateLimitError):
        return RagError(FailureMode.PROVIDER_RATE_LIMIT, "The model provider is rate limiting requests.", detail=detail)
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return RagError(FailureMode.PROVIDER_AUTH, "The server's model credentials were rejected.", detail=detail)
    if isinstance(exc, anthropic.APIConnectionError):
        return RagError(FailureMode.PROVIDER_CONNECTION, "Could not reach the model provider.", detail=detail)
    return RagError(FailureMode.PROVIDER_ERROR, "The model provider returned an error.", detail=detail)


class AnthropicChat:
    """Claude via the Messages API. (Anthropic has no embeddings endpoint, so
    embeddings always come from the configured embedding provider.)"""

    name = "anthropic"

    def __init__(self, config: ProviderConfig) -> None:
        self._config = config
        self.model = config.anthropic_chat_model

    def complete(self, system: str, user: str) -> ChatResult:
        if not self._config.anthropic_api_key:
            raise RagError(
                FailureMode.PROVIDER_NOT_CONFIGURED,
                "Claude is not configured on the server.",
                detail="ANTHROPIC_API_KEY is empty",
            )
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise RagError(FailureMode.PROVIDER_NOT_CONFIGURED, "Anthropic SDK is not installed.") from exc

        client = anthropic.Anthropic(
            api_key=self._config.anthropic_api_key,
            timeout=self._config.request_timeout_s,
            max_retries=self._config.max_retries,
        )
        kwargs = {
            "model": self.model,
            "max_tokens": self._config.max_output_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if self._config.temperature is not None:
            kwargs["temperature"] = self._config.temperature
        try:
            resp = client.messages.create(**kwargs)
        except anthropic.AnthropicError as exc:
            raise _translate(anthropic, exc) from exc

        text = "".join(block.text for block in resp.content if getattr(block, "type", "") == "text")
        return ChatResult(
            text=text.strip(),
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            model=resp.model or self.model,
            stop_reason=resp.stop_reason,
        )
