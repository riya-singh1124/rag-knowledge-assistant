"""OpenAI, plus any OpenAI-compatible API (used here for Google Gemini).

Gemini exposes Chat Completions and Embeddings through an OpenAI-compatible
endpoint, so the same SDK and code path serve both; only the base URL, key,
model names and a couple of request parameters differ.
"""
from __future__ import annotations

from ..errors import FailureMode, RagError
from ..vectors import l2_normalize
from .base import ChatResult, EmbeddingResult, ProviderConfig


def _client(api_key: str | None, base_url: str | None, label: str, env_var: str, config: ProviderConfig):
    if not api_key:
        raise RagError(
            FailureMode.PROVIDER_NOT_CONFIGURED,
            f"{label} is not configured on the server.",
            detail=f"{env_var} is empty",
        )
    try:
        import openai
    except ImportError as exc:  # pragma: no cover
        raise RagError(FailureMode.PROVIDER_NOT_CONFIGURED, "OpenAI SDK is not installed.") from exc
    kwargs = {"api_key": api_key, "timeout": config.request_timeout_s, "max_retries": config.max_retries}
    if base_url:
        kwargs["base_url"] = base_url
    return openai, openai.OpenAI(**kwargs)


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


def fit_dimensions(vector: list[float], dims: int) -> list[float]:
    """Make an embedding match the database column size.

    Models trained with Matryoshka representation learning (OpenAI
    text-embedding-3, Gemini embeddings) keep the most important information in
    the leading dimensions, so a longer vector can be truncated and
    re-normalised. This covers endpoints that ignore the `dimensions` request
    parameter. A shorter vector can't be fixed and is an error.
    """
    if len(vector) == dims:
        return vector
    if len(vector) > dims:
        return l2_normalize(list(vector[:dims]))
    raise RagError(
        FailureMode.PROVIDER_ERROR,
        "The embedding model returned vectors of the wrong size.",
        detail=f"got {len(vector)} dimensions, database expects {dims}; check EMBEDDING_DIMENSIONS",
    )


class OpenAIEmbeddings:
    name = "openai"
    label = "OpenAI"
    env_var = "OPENAI_API_KEY"

    def __init__(self, config: ProviderConfig) -> None:
        self._config = config
        self.model = config.openai_embedding_model
        self._api_key = config.openai_api_key
        self._base_url: str | None = None

    def embed(self, texts: list[str]) -> EmbeddingResult:
        openai, client = _client(self._api_key, self._base_url, self.label, self.env_var, self._config)
        dims = self._config.embedding_dimensions
        try:
            resp = client.embeddings.create(
                model=self.model,
                input=texts,
                dimensions=dims,
                encoding_format="float",  # some compatible APIs don't support base64
            )
        except openai.OpenAIError as exc:
            raise _translate(openai, exc) from exc
        ordered = list(resp.data)
        # Some compatible APIs (Gemini) leave `index` empty and return items in order.
        if all(isinstance(getattr(d, "index", None), int) for d in ordered):
            ordered.sort(key=lambda d: d.index)
        usage = getattr(resp, "usage", None)
        return EmbeddingResult(
            vectors=[fit_dimensions(list(d.embedding), dims) for d in ordered],
            input_tokens=(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0,
            model=self.model,
        )


class OpenAIChat:
    name = "openai"
    label = "OpenAI"
    env_var = "OPENAI_API_KEY"
    max_tokens_param = "max_completion_tokens"

    def __init__(self, config: ProviderConfig) -> None:
        self._config = config
        self.model = config.openai_chat_model
        self._api_key = config.openai_api_key
        self._base_url: str | None = None
        self._reasoning_effort: str | None = None

    def complete(self, system: str, user: str) -> ChatResult:
        openai, client = _client(self._api_key, self._base_url, self.label, self.env_var, self._config)
        kwargs = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            self.max_tokens_param: self._config.max_output_tokens,
        }
        if self._config.temperature is not None:
            kwargs["temperature"] = self._config.temperature
        if self._reasoning_effort:
            kwargs["reasoning_effort"] = self._reasoning_effort
        try:
            resp = client.chat.completions.create(**kwargs)
        except openai.OpenAIError as exc:
            raise _translate(openai, exc) from exc
        choice = resp.choices[0]
        usage = resp.usage
        return ChatResult(
            text=(choice.message.content or "").strip(),
            input_tokens=(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0,
            output_tokens=(getattr(usage, "completion_tokens", 0) or 0) if usage else 0,
            model=resp.model or self.model,
            stop_reason=choice.finish_reason,
        )


class GeminiEmbeddings(OpenAIEmbeddings):
    name = "gemini"
    label = "Gemini"
    env_var = "GEMINI_API_KEY"

    def __init__(self, config: ProviderConfig) -> None:
        super().__init__(config)
        self.model = config.gemini_embedding_model
        self._api_key = config.gemini_api_key
        self._base_url = config.gemini_base_url


class GeminiChat(OpenAIChat):
    name = "gemini"
    label = "Gemini"
    env_var = "GEMINI_API_KEY"
    max_tokens_param = "max_tokens"

    def __init__(self, config: ProviderConfig) -> None:
        super().__init__(config)
        self.model = config.gemini_chat_model
        self._api_key = config.gemini_api_key
        self._base_url = config.gemini_base_url
        # Gemini 3 models always "think"; keep it low so answers stay fast and
        # thinking doesn't use up the output-token budget.
        self._reasoning_effort = config.gemini_reasoning_effort or None
