from __future__ import annotations

import logging
import re
import time
import uuid

from .context import request_id_var
from .logging import log_event

logger = logging.getLogger("http")

_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9\-]{8,64}$")


class RequestContextMiddleware:
    """Assigns a request id, times the request and emits one access-log event.

    An incoming X-Request-ID is honoured only if it is well-formed, so clients
    (or the Next.js proxy) can correlate logs end-to-end without being able to
    inject arbitrary strings into the log stream.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        request.request_id = request_id
        started = time.perf_counter()
        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            response["X-Request-ID"] = request_id
            return response
        finally:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
            log_event(
                logger,
                "http.request",
                level=level,
                method=request.method,
                path=request.path,
                status=status,
                latency_ms=latency_ms,
            )
            request_id_var.reset(token)
