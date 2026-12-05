"""Guardrails for running the app as a public demo.

* Daily spend cap across queries and indexing (DAILY_BUDGET_USD)
* Cap on visitor-uploaded documents (MAX_DOCUMENTS)
* Automatic pruning of old visitor uploads (VISITOR_DOC_TTL_HOURS)
* Uploads can be switched off entirely (ALLOW_UPLOADS)

The budget check runs before any paid API call. Concurrent requests can
overshoot the cap by at most a few requests' worth of cost.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError
from django.db.models import F
from django.utils import timezone

from core.logging import log_event
from rag.errors import FailureMode, RagError

from .models import DailySpend, Document

logger = logging.getLogger("rag.demo")


def _today():
    return timezone.now().date()  # UTC (USE_TZ=True, TIME_ZONE="UTC")


def spent_today() -> Decimal:
    row = DailySpend.objects.filter(day=_today()).first()
    return row.usd if row else Decimal(0)


def record_spend(amount: Decimal) -> None:
    if not amount or amount <= 0:
        return
    day = _today()
    if DailySpend.objects.filter(day=day).update(usd=F("usd") + amount):
        return
    try:
        DailySpend.objects.create(day=day, usd=amount)
    except IntegrityError:  # another request created today's row first
        DailySpend.objects.filter(day=day).update(usd=F("usd") + amount)


def check_budget() -> None:
    budget: Decimal = settings.DEMO["DAILY_BUDGET_USD"]
    if budget <= 0:
        return
    spent = spent_today()
    if spent >= budget:
        raise RagError(
            FailureMode.BUDGET_EXCEEDED,
            "This demo has used its model budget for today. Please try again tomorrow (UTC).",
            detail=f"spent={spent} budget={budget}",
        )


def check_upload_allowed() -> None:
    demo = settings.DEMO
    if not demo["ALLOW_UPLOADS"]:
        raise RagError(FailureMode.UPLOADS_DISABLED, "Uploads are turned off in this demo.")
    prune_expired_uploads()
    limit = demo["MAX_DOCUMENTS"]
    if limit and Document.objects.filter(pinned=False).count() >= limit:
        raise RagError(
            FailureMode.QUOTA_EXCEEDED,
            f"The demo holds at most {limit} uploaded documents. Delete one, or try again later.",
        )
    check_budget()


def prune_expired_uploads() -> int:
    ttl = settings.DEMO["VISITOR_DOC_TTL_HOURS"]
    if not ttl:
        return 0
    cutoff = timezone.now() - timedelta(hours=ttl)
    deleted, _ = Document.objects.filter(pinned=False, created_at__lt=cutoff).delete()
    if deleted:
        log_event(logger, "rag.demo.pruned", deleted_rows=deleted, ttl_hours=ttl)
    return deleted


def demo_status() -> dict:
    demo = settings.DEMO
    budget = demo["DAILY_BUDGET_USD"]
    spent = spent_today()
    return {
        "demo_mode": demo["MODE"],
        "uploads_enabled": demo["ALLOW_UPLOADS"],
        "max_documents": demo["MAX_DOCUMENTS"] or None,
        "visitor_doc_ttl_hours": demo["VISITOR_DOC_TTL_HOURS"] or None,
        "daily_budget_usd": str(budget) if budget > 0 else None,
        "budget_exhausted": bool(budget > 0 and spent >= budget),
    }
