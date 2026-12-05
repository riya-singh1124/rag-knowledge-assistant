from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models

from .fields import VectorField

EMBEDDING_DIMENSIONS = settings.RAG["EMBEDDING_DIMENSIONS"]


class Document(models.Model):
    class Status(models.TextChoices):
        PROCESSING = "processing"
        READY = "ready"
        FAILED = "failed"

    class SourceType(models.TextChoices):
        UPLOAD = "upload"
        TEXT = "text"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255)
    source_type = models.CharField(max_length=16, choices=SourceType.choices)
    filename = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    size_bytes = models.PositiveIntegerField(default=0)
    # SHA-256 of normalised text: used to reject duplicate uploads.
    checksum = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PROCESSING)
    # Pinned documents (demo samples) can't be deleted and aren't pruned.
    pinned = models.BooleanField(default=False)
    error_code = models.CharField(max_length=64, blank=True)

    char_count = models.PositiveIntegerField(default=0)
    chunk_count = models.PositiveIntegerField(default=0)
    token_count = models.PositiveIntegerField(default=0)

    embedding_model = models.CharField(max_length=100, blank=True)
    embedding_tokens = models.PositiveIntegerField(default=0)
    embedding_cost_usd = models.DecimalField(max_digits=12, decimal_places=8, default=0)
    ingest_latency_ms = models.FloatField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "-created_at"], name="doc_status_created_idx")]

    def __str__(self) -> str:
        return self.title


class Chunk(models.Model):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="chunks")
    ordinal = models.PositiveIntegerField()
    content = models.TextField()
    start_char = models.PositiveIntegerField()
    end_char = models.PositiveIntegerField()
    token_count = models.PositiveIntegerField()
    embedding = VectorField(dimensions=EMBEDDING_DIMENSIONS)

    class Meta:
        ordering = ["document", "ordinal"]
        constraints = [
            models.UniqueConstraint(fields=["document", "ordinal"], name="uniq_chunk_ordinal")
        ]

    def __str__(self) -> str:
        return f"{self.document_id}#{self.ordinal}"


class QueryLog(models.Model):
    """One row per /api/query call: latency, tokens, cost and outcome."""

    class Status(models.TextChoices):
        ANSWERED = "answered"          # grounded answer with valid citations
        NO_CONTEXT = "no_context"      # nothing retrieved above the similarity floor
        INSUFFICIENT = "insufficient"  # model said the sources don't answer it
        DEGRADED = "degraded"          # answered, but uncited / bad citations
        ERROR = "error"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_id = models.CharField(max_length=64, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    question_sha256 = models.CharField(max_length=64)
    question_chars = models.PositiveIntegerField()
    question_text = models.TextField(blank=True)  # only stored if LOG_QUESTION_TEXT

    llm_provider = models.CharField(max_length=32)
    chat_model = models.CharField(max_length=100, blank=True)
    embedding_model = models.CharField(max_length=100, blank=True)
    top_k = models.PositiveSmallIntegerField()
    retrieved_count = models.PositiveSmallIntegerField(default=0)
    top_score = models.FloatField(null=True)

    latency_ms = models.FloatField(default=0)
    embed_ms = models.FloatField(default=0)
    retrieve_ms = models.FloatField(default=0)
    generate_ms = models.FloatField(default=0)

    embedding_tokens = models.PositiveIntegerField(default=0)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=12, decimal_places=8, default=0)
    cost_known = models.BooleanField(default=True)

    status = models.CharField(max_length=16, choices=Status.choices)
    failure_mode = models.CharField(max_length=64, blank=True, db_index=True)
    error_detail = models.CharField(max_length=500, blank=True)
    citation_count = models.PositiveSmallIntegerField(default=0)
    invalid_citation_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]


class DailySpend(models.Model):
    """Running model spend per UTC day, used to enforce DAILY_BUDGET_USD.

    Kept separately from QueryLog/Document so deleting documents can't reset
    the counter.
    """

    day = models.DateField(primary_key=True)
    usd = models.DecimalField(max_digits=12, decimal_places=8, default=0)

    def __str__(self) -> str:
        return f"{self.day}: ${self.usd}"
