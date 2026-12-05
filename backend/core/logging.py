"""Structured JSON logging.

Every log line is a single JSON object with a stable `event` name, the request
id, and any structured fields passed via `log_event(...)`. Strings are passed
through secret redaction before they are written.

Example line:
{"ts": "2026-12-03T12:52:01.123Z", "level": "INFO", "logger": "rag.query",
 "event": "rag.query.completed", "request_id": "3f1c...", "latency_ms": 812.4,
 "stages_ms": {"embed": 95.1, "retrieve": 7.9, "generate": 701.3},
 "prompt_tokens": 1830, "completion_tokens": 142, "cost_usd": "0.00508000", ...}
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from rag.sanitize import redact_secrets

from .context import current_request_id

_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys()) | {
    "message",
    "asctime",
    "fields",
}


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_clean(v) for v in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_secrets(str(value))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        request_id = current_request_id()
        if request_id:
            payload["request_id"] = request_id

        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload.update(fields)
        # Also pick up ad-hoc `extra=` keys from third-party loggers.
        for key, value in record.__dict__.items():
            if key not in _RESERVED and key not in payload and not key.startswith("_"):
                payload[key] = value

        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            payload["exc"] = self.formatException(record.exc_info)

        return json.dumps(_clean(payload), ensure_ascii=False)


def log_event(logger: logging.Logger, event: str, *, level: int = logging.INFO, exc_info=None, **fields) -> None:
    logger.log(level, event, extra={"fields": fields}, exc_info=exc_info)
