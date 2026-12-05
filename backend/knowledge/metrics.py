"""Aggregations for the observability dashboard."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncHour
from django.utils import timezone

from .models import Chunk, Document, QueryLog
from .telemetry import percentile

_MAX_LATENCY_SAMPLES = 50_000


def _r(value, digits=2):
    return None if value is None else round(float(value), digits)


def summarize(hours: int) -> dict:
    since = timezone.now() - timedelta(hours=hours)
    qs = QueryLog.objects.filter(created_at__gte=since)
    err = Q(status=QueryLog.Status.ERROR)

    totals = qs.aggregate(
        queries=Count("id"),
        errors=Count("id", filter=err),
        cost=Sum("cost_usd"),
        prompt_tokens=Sum("prompt_tokens"),
        completion_tokens=Sum("completion_tokens"),
        embedding_tokens=Sum("embedding_tokens"),
        avg_latency=Avg("latency_ms"),
        avg_embed=Avg("embed_ms"),
        avg_retrieve=Avg("retrieve_ms"),
        avg_generate=Avg("generate_ms"),
        avg_top_score=Avg("top_score"),
        unknown_cost=Count("id", filter=Q(cost_known=False)),
    )
    count = totals["queries"] or 0
    latencies = sorted(
        qs.exclude(err).order_by("-created_at").values_list("latency_ms", flat=True)[:_MAX_LATENCY_SAMPLES]
    )
    cost = totals["cost"] or Decimal(0)

    by_status = {row["status"]: row["n"] for row in qs.values("status").annotate(n=Count("id"))}
    by_failure = [
        {"failure_mode": row["failure_mode"], "count": row["n"]}
        for row in qs.exclude(failure_mode="").values("failure_mode").annotate(n=Count("id")).order_by("-n")
    ]
    by_model = [
        {
            "provider": row["llm_provider"],
            "chat_model": row["chat_model"],
            "queries": row["n"],
            "errors": row["errors"],
            "cost_usd": str(row["cost"] or 0),
            "avg_latency_ms": _r(row["lat"]),
            "prompt_tokens": row["pt"] or 0,
            "completion_tokens": row["ct"] or 0,
        }
        for row in qs.values("llm_provider", "chat_model")
        .annotate(
            n=Count("id"), errors=Count("id", filter=err), cost=Sum("cost_usd"),
            lat=Avg("latency_ms"), pt=Sum("prompt_tokens"), ct=Sum("completion_tokens"),
        )
        .order_by("-n")
    ]
    timeseries = [
        {
            "bucket": row["bucket"].isoformat(),
            "queries": row["n"],
            "errors": row["errors"],
            "avg_latency_ms": _r(row["lat"]),
            "cost_usd": str(row["cost"] or 0),
        }
        for row in qs.annotate(bucket=TruncHour("created_at"))
        .values("bucket")
        .annotate(n=Count("id"), errors=Count("id", filter=err), lat=Avg("latency_ms"), cost=Sum("cost_usd"))
        .order_by("bucket")
    ]

    docs = Document.objects.aggregate(
        total=Count("id"),
        ready=Count("id", filter=Q(status=Document.Status.READY)),
        failed=Count("id", filter=Q(status=Document.Status.FAILED)),
        ingest_cost=Sum("embedding_cost_usd"),
        ingest_tokens=Sum("embedding_tokens"),
    )

    return {
        "window_hours": hours,
        "queries": {
            "total": count,
            "errors": totals["errors"] or 0,
            "error_rate": round((totals["errors"] or 0) / count, 4) if count else 0.0,
            "grounded_rate": round(by_status.get(QueryLog.Status.ANSWERED, 0) / count, 4) if count else 0.0,
            "by_status": by_status,
            "by_failure_mode": by_failure,
            "avg_top_score": _r(totals["avg_top_score"], 4),
        },
        "latency_ms": {
            "avg": _r(totals["avg_latency"]),
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "p99": percentile(latencies, 99),
            "stages_avg": {
                "embed": _r(totals["avg_embed"]),
                "retrieve": _r(totals["avg_retrieve"]),
                "generate": _r(totals["avg_generate"]),
            },
        },
        "tokens": {
            "prompt": totals["prompt_tokens"] or 0,
            "completion": totals["completion_tokens"] or 0,
            "embedding": totals["embedding_tokens"] or 0,
        },
        "cost_usd": {
            "total": str(cost),
            "avg_per_query": str((cost / count).quantize(Decimal("0.00000001"))) if count else "0",
            "queries_with_unknown_price": totals["unknown_cost"] or 0,
        },
        "by_model": by_model,
        "timeseries": timeseries,
        "corpus": {
            "documents": docs["total"] or 0,
            "ready": docs["ready"] or 0,
            "failed": docs["failed"] or 0,
            "chunks": Chunk.objects.count(),
            "ingest_embedding_tokens": docs["ingest_tokens"] or 0,
            "ingest_cost_usd": str(docs["ingest_cost"] or 0),
        },
    }
