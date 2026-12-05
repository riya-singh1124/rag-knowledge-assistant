"""Uniform error responses.

Every error body has the same shape:
  {"error": {"code": "<failure_mode>", "message": "...", "request_id": "...", "details": {...}}}
Internal details (stack traces, provider messages) are logged, never returned.
"""
from __future__ import annotations

import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions as drf_exc
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from rag.errors import FailureMode, RagError

from .context import current_request_id
from .logging import log_event

logger = logging.getLogger("api.errors")


def _body(code: str, message: str, details=None) -> dict:
    error = {"code": code, "message": message, "request_id": current_request_id()}
    if details:
        error["details"] = details
    return {"error": error}


def api_exception_handler(exc, context):
    if isinstance(exc, RagError):
        log_event(
            logger,
            "api.error",
            level=logging.WARNING if exc.http_status < 500 else logging.ERROR,
            failure_mode=exc.mode.value,
            status=exc.http_status,
            detail=exc.detail,
            retryable=exc.retryable,
        )
        headers = {"Retry-After": "5"} if exc.mode is FailureMode.PROVIDER_RATE_LIMIT else None
        return Response(
            _body(exc.mode.value, exc.public_message, exc.extra or None),
            status=exc.http_status,
            headers=headers,
        )

    response = drf_exception_handler(exc, context)
    if response is not None:
        if isinstance(exc, drf_exc.ValidationError):
            code, message, details = FailureMode.VALIDATION_ERROR.value, "Invalid request.", response.data
        elif isinstance(exc, drf_exc.Throttled):
            code, message, details = "rate_limited", "Too many requests. Slow down.", {"wait_s": exc.wait}
        elif isinstance(exc, (drf_exc.NotAuthenticated, drf_exc.PermissionDenied, drf_exc.AuthenticationFailed, DjangoPermissionDenied)):
            code, message, details = "unauthorized", str(getattr(exc, "detail", "Permission denied.")), None
        elif isinstance(exc, (drf_exc.NotFound, Http404)):
            code, message, details = "not_found", "Not found.", None
        else:
            code, message, details = getattr(exc, "default_code", "error"), str(getattr(exc, "detail", exc)), None
        response.data = _body(code, message, details)
        return response

    # Unhandled: log with traceback, return a generic 500.
    log_event(
        logger,
        "api.unhandled_exception",
        level=logging.ERROR,
        exc_info=exc,
        failure_mode=FailureMode.INTERNAL_ERROR.value,
    )
    return Response(_body(FailureMode.INTERNAL_ERROR.value, "Internal server error."), status=500)
