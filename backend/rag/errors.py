"""Failure-mode taxonomy.

Every failure the pipeline can hit is mapped to a stable, machine-readable code.
The code is returned to clients, written to structured logs and persisted on the
QueryLog row, so failures can be counted and alerted on by category instead of
by grepping free-text error messages.
"""
from __future__ import annotations

from enum import Enum


class FailureMode(str, Enum):
    # Client-side / input problems
    VALIDATION_ERROR = "validation_error"
    UNSUPPORTED_FILE = "unsupported_file"
    EXTRACTION_FAILED = "extraction_failed"
    EMPTY_DOCUMENT = "empty_document"
    DUPLICATE_DOCUMENT = "duplicate_document"

    # Upstream model providers
    PROVIDER_NOT_CONFIGURED = "provider_not_configured"
    PROVIDER_AUTH = "provider_auth"
    PROVIDER_RATE_LIMIT = "provider_rate_limit"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_CONNECTION = "provider_connection"
    PROVIDER_ERROR = "provider_error"
    EMPTY_COMPLETION = "empty_completion"

    # Retrieval / grounding outcomes (not exceptions, but tracked the same way)
    RETRIEVAL_ERROR = "retrieval_error"
    NO_RELEVANT_CONTEXT = "no_relevant_context"
    INSUFFICIENT_CONTEXT = "insufficient_context"
    UNCITED_ANSWER = "uncited_answer"
    INVALID_CITATION = "invalid_citation"

    # Public-demo guardrails
    BUDGET_EXCEEDED = "budget_exceeded"
    QUOTA_EXCEEDED = "quota_exceeded"
    UPLOADS_DISABLED = "uploads_disabled"
    PROTECTED_DOCUMENT = "protected_document"

    INTERNAL_ERROR = "internal_error"


# HTTP status to return when a failure aborts the request.
HTTP_STATUS = {
    FailureMode.VALIDATION_ERROR: 400,
    FailureMode.UNSUPPORTED_FILE: 415,
    FailureMode.EXTRACTION_FAILED: 422,
    FailureMode.EMPTY_DOCUMENT: 422,
    FailureMode.DUPLICATE_DOCUMENT: 409,
    FailureMode.PROVIDER_NOT_CONFIGURED: 503,
    FailureMode.PROVIDER_AUTH: 502,
    FailureMode.PROVIDER_RATE_LIMIT: 503,
    FailureMode.PROVIDER_TIMEOUT: 504,
    FailureMode.PROVIDER_CONNECTION: 502,
    FailureMode.PROVIDER_ERROR: 502,
    FailureMode.EMPTY_COMPLETION: 502,
    FailureMode.RETRIEVAL_ERROR: 500,
    FailureMode.BUDGET_EXCEEDED: 503,
    FailureMode.QUOTA_EXCEEDED: 429,
    FailureMode.UPLOADS_DISABLED: 403,
    FailureMode.PROTECTED_DOCUMENT: 403,
    FailureMode.INTERNAL_ERROR: 500,
}

RETRYABLE = {
    FailureMode.PROVIDER_RATE_LIMIT,
    FailureMode.PROVIDER_TIMEOUT,
    FailureMode.PROVIDER_CONNECTION,
}


class RagError(Exception):
    """An expected, classified failure. Safe to show `public_message` to clients."""

    def __init__(
        self,
        mode: FailureMode,
        public_message: str,
        *,
        detail: str | None = None,
        extra: dict | None = None,
    ) -> None:
        super().__init__(detail or public_message)
        self.mode = mode
        self.public_message = public_message
        self.detail = detail  # internal only: logged, never returned to clients
        self.extra = extra or {}

    @property
    def http_status(self) -> int:
        return HTTP_STATUS.get(self.mode, 500)

    @property
    def retryable(self) -> bool:
        return self.mode in RETRYABLE
