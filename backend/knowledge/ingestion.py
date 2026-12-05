"""Document ingestion: normalise -> dedupe -> chunk -> embed -> store."""
from __future__ import annotations

import logging
from itertools import islice

from django.conf import settings
from django.db import IntegrityError, transaction

from core.logging import log_event
from rag.chunking import chunk_text
from rag.errors import FailureMode, RagError
from rag.sanitize import normalize_document_text, sha256_hex

from .demo import record_spend
from .models import Chunk, Document
from .providers import embedding_provider, price_book
from .telemetry import StageTimer

logger = logging.getLogger("rag.ingest")


def _batched(items, size):
    it = iter(items)
    while batch := list(islice(it, size)):
        yield batch


def ingest_document(
    *,
    title: str,
    text: str,
    source_type: str,
    filename: str = "",
    content_type: str = "",
    size_bytes: int = 0,
    pinned: bool = False,
) -> Document:
    rag = settings.RAG
    timer = StageTimer()

    with timer.stage("normalize"):
        text = normalize_document_text(text)
    if not text:
        raise RagError(FailureMode.EMPTY_DOCUMENT, "No readable text was found in the document.")
    if len(text) > settings.MAX_DOCUMENT_CHARS:
        raise RagError(
            FailureMode.VALIDATION_ERROR,
            f"Document is too long ({len(text):,} characters; limit {settings.MAX_DOCUMENT_CHARS:,}).",
        )

    checksum = sha256_hex(text)
    existing = Document.objects.filter(checksum=checksum).first()
    if existing is not None:
        if existing.status == Document.Status.FAILED:
            existing.delete()  # allow retrying a failed ingest
        else:
            raise RagError(
                FailureMode.DUPLICATE_DOCUMENT,
                "This document has already been indexed.",
                extra={"document_id": str(existing.id)},
            )

    with timer.stage("chunk"):
        pieces = chunk_text(
            text,
            chunk_size=rag["CHUNK_SIZE_TOKENS"],
            chunk_overlap=min(rag["CHUNK_OVERLAP_TOKENS"], rag["CHUNK_SIZE_TOKENS"] - 1),
        )
    if not pieces:
        raise RagError(FailureMode.EMPTY_DOCUMENT, "No readable text was found in the document.")

    try:
        document = Document.objects.create(
            title=title,
            source_type=source_type,
            filename=filename,
            content_type=content_type,
            size_bytes=size_bytes,
            checksum=checksum,
            status=Document.Status.PROCESSING,
            pinned=pinned,
            char_count=len(text),
            chunk_count=len(pieces),
            token_count=sum(p.token_count for p in pieces),
        )
    except IntegrityError:  # concurrent upload of the same content
        raise RagError(FailureMode.DUPLICATE_DOCUMENT, "This document has already been indexed.") from None

    log_event(logger, "rag.ingest.started", document_id=str(document.id), chunks=len(pieces),
              chars=len(text), source_type=source_type)

    try:
        embedder = embedding_provider()
        vectors: list[list[float]] = []
        embedding_tokens = 0
        with timer.stage("embed"):
            for batch in _batched(pieces, rag["EMBED_BATCH_SIZE"]):
                result = embedder.embed([p.text for p in batch])
                if len(result.vectors) != len(batch):
                    raise RagError(
                        FailureMode.PROVIDER_ERROR,
                        "The embedding provider returned an unexpected response.",
                        detail=f"expected {len(batch)} vectors, got {len(result.vectors)}",
                    )
                vectors.extend(result.vectors)
                embedding_tokens += result.input_tokens

        cost = price_book().cost(embedder.model, embedding_tokens)
        with timer.stage("store"), transaction.atomic():
            Chunk.objects.bulk_create(
                [
                    Chunk(
                        document=document,
                        ordinal=p.ordinal,
                        content=p.text,
                        start_char=p.start_char,
                        end_char=p.end_char,
                        token_count=p.token_count,
                        embedding=v,
                    )
                    for p, v in zip(pieces, vectors)
                ],
                batch_size=500,
            )
            document.status = Document.Status.READY
            document.embedding_model = embedder.model
            document.embedding_tokens = embedding_tokens
            document.embedding_cost_usd = cost.usd
            document.ingest_latency_ms = timer.total_ms
            document.save()

    except Exception as exc:
        rag_exc = exc if isinstance(exc, RagError) else RagError(
            FailureMode.INTERNAL_ERROR, "Indexing failed.", detail=f"{type(exc).__name__}: {exc}"
        )
        Document.objects.filter(pk=document.pk).update(
            status=Document.Status.FAILED, error_code=rag_exc.mode.value
        )
        log_event(
            logger,
            "rag.ingest.failed",
            level=logging.ERROR,
            exc_info=exc if not isinstance(exc, RagError) else None,
            document_id=str(document.id),
            failure_mode=rag_exc.mode.value,
            detail=rag_exc.detail,
            latency_ms=timer.total_ms,
            stages_ms=timer.stages,
        )
        if rag_exc is exc:
            raise
        raise rag_exc from exc

    record_spend(cost.usd)
    log_event(
        logger,
        "rag.ingest.completed",
        document_id=str(document.id),
        chunks=len(pieces),
        doc_tokens=document.token_count,
        embedding_model=embedder.model,
        embedding_tokens=embedding_tokens,
        cost_usd=cost.usd,
        cost_known=cost.known,
        latency_ms=document.ingest_latency_ms,
        stages_ms=timer.stages,
    )
    return document
