"""Question answering: embed -> retrieve -> ground -> generate -> verify."""
from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings
from django.db import DatabaseError

from core.logging import log_event
from rag.errors import FailureMode, RagError
from rag.prompts import SYSTEM_PROMPT, PromptSource, build_user_prompt, check_citations
from rag.sanitize import redact_secrets, sha256_hex

from .demo import check_budget, record_spend
from .models import QueryLog
from .providers import chat_provider, embedding_provider, price_book
from .telemetry import StageTimer
from .vector_store import RetrievedChunk, get_vector_store

logger = logging.getLogger("rag.query")

NO_CONTEXT_ANSWER = "I couldn't find anything relevant to this question in the indexed documents."
INSUFFICIENT_ANSWER = "The indexed documents don't contain enough information to answer this question."

_CITATION_GROUP = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")


@dataclass
class QueryOutcome:
    """Mutable record of one query; becomes both the response and the QueryLog."""

    request_id: str
    question: str
    top_k: int
    provider: str
    chat_model: str = ""
    embedding_model: str = ""
    answer: str = ""
    status: str = QueryLog.Status.ERROR
    failure_mode: str = ""
    error_detail: str = ""
    sources: list[dict] = field(default_factory=list)
    top_score: float | None = None
    embedding_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    cost_known: bool = True
    citation_count: int = 0
    invalid_citation_count: int = 0


def _strip_invalid_citations(answer: str, valid: set[int]) -> str:
    def repl(match: re.Match) -> str:
        keep = [n for n in (int(p) for p in match.group(1).split(",")) if n in valid]
        return "".join(f"[{n}]" for n in keep)

    return _CITATION_GROUP.sub(repl, answer)


def _select_context(chunks: list[RetrievedChunk], max_tokens: int) -> list[RetrievedChunk]:
    """Keep highest-scoring chunks until the context token budget is spent."""
    selected, used = [], 0
    for chunk in chunks:
        if selected and used + chunk.token_count > max_tokens:
            break
        selected.append(chunk)
        used += chunk.token_count
    return selected


def _source_payload(number: int, chunk: RetrievedChunk, cited: bool) -> dict:
    return {
        "number": number,
        "document_id": str(chunk.document_id),
        "document_title": chunk.document_title,
        "chunk_id": chunk.chunk_id,
        "chunk_ordinal": chunk.ordinal,
        "start_char": chunk.start_char,
        "end_char": chunk.end_char,
        "score": round(chunk.score, 4),
        "content": chunk.content,
        "cited": cited,
    }


def _persist(outcome: QueryOutcome, timer: StageTimer, latency_ms: float) -> QueryLog | None:
    store_text = settings.RAG["LOG_QUESTION_TEXT"]
    try:
        return QueryLog.objects.create(
            request_id=outcome.request_id,
            question_sha256=sha256_hex(outcome.question),
            question_chars=len(outcome.question),
            question_text=outcome.question if store_text else "",
            llm_provider=outcome.provider,
            chat_model=outcome.chat_model,
            embedding_model=outcome.embedding_model,
            top_k=outcome.top_k,
            retrieved_count=len(outcome.sources),
            top_score=outcome.top_score,
            latency_ms=latency_ms,
            embed_ms=timer.stages.get("embed", 0.0),
            retrieve_ms=timer.stages.get("retrieve", 0.0),
            generate_ms=timer.stages.get("generate", 0.0),
            embedding_tokens=outcome.embedding_tokens,
            prompt_tokens=outcome.prompt_tokens,
            completion_tokens=outcome.completion_tokens,
            cost_usd=outcome.cost_usd,
            cost_known=outcome.cost_known,
            status=outcome.status,
            failure_mode=outcome.failure_mode,
            error_detail=redact_secrets(outcome.error_detail)[:500],
            citation_count=outcome.citation_count,
            invalid_citation_count=outcome.invalid_citation_count,
        )
    except DatabaseError as exc:  # telemetry must never break the request
        log_event(logger, "rag.query.log_persist_failed", level=logging.ERROR, detail=str(exc))
        return None


def _log(outcome: QueryOutcome, timer: StageTimer, latency_ms: float, level: int) -> None:
    fields = dict(
        status=outcome.status,
        failure_mode=outcome.failure_mode or None,
        provider=outcome.provider,
        chat_model=outcome.chat_model,
        embedding_model=outcome.embedding_model,
        question_sha256=sha256_hex(outcome.question)[:16],
        question_chars=len(outcome.question),
        top_k=outcome.top_k,
        retrieved=len(outcome.sources),
        top_score=outcome.top_score,
        latency_ms=latency_ms,
        stages_ms=timer.stages,
        embedding_tokens=outcome.embedding_tokens,
        prompt_tokens=outcome.prompt_tokens,
        completion_tokens=outcome.completion_tokens,
        cost_usd=outcome.cost_usd,
        cost_known=outcome.cost_known,
        citations=outcome.citation_count,
        invalid_citations=outcome.invalid_citation_count,
    )
    if outcome.error_detail:
        fields["detail"] = outcome.error_detail
    if settings.RAG["LOG_QUESTION_TEXT"]:
        fields["question"] = outcome.question
    event = "rag.query.failed" if outcome.status == QueryLog.Status.ERROR else "rag.query.completed"
    log_event(logger, event, level=level, **fields)


def answer_question(
    *,
    question: str,
    top_k: int,
    request_id: str,
    document_ids: list[uuid.UUID] | None = None,
    provider: str | None = None,
) -> dict:
    rag = settings.RAG
    provider = provider or rag["LLM_PROVIDER"]
    timer = StageTimer()
    outcome = QueryOutcome(request_id=request_id, question=question, top_k=top_k, provider=provider)
    prices = price_book()

    try:
        check_budget()  # before any paid API call
        chat = chat_provider(provider)
        embedder = embedding_provider()
        outcome.chat_model = chat.model
        outcome.embedding_model = embedder.model

        # 1. Embed the question.
        with timer.stage("embed"):
            emb = embedder.embed([question])
        outcome.embedding_tokens = emb.input_tokens
        emb_cost = prices.cost(embedder.model, emb.input_tokens)

        # 2. Retrieve nearest chunks, drop anything below the similarity floor.
        with timer.stage("retrieve"):
            try:
                hits = get_vector_store().search(emb.vectors[0], top_k=top_k, document_ids=document_ids)
            except DatabaseError as exc:
                raise RagError(
                    FailureMode.RETRIEVAL_ERROR, "Search is temporarily unavailable.",
                    detail=f"{type(exc).__name__}: {exc}",
                ) from exc
        if hits:
            outcome.top_score = round(hits[0].score, 4)
        relevant = [h for h in hits if h.score >= rag["MIN_SIMILARITY"]]
        context = _select_context(relevant, rag["MAX_CONTEXT_TOKENS"])

        if not context:
            # Don't pay for a generation we know can't be grounded.
            outcome.status = QueryLog.Status.NO_CONTEXT
            outcome.failure_mode = FailureMode.NO_RELEVANT_CONTEXT.value
            outcome.answer = NO_CONTEXT_ANSWER
            outcome.cost_usd, outcome.cost_known = emb_cost.usd, emb_cost.known
        else:
            # 3. Build the grounded prompt and generate.
            sources = [
                PromptSource(number=i, title=c.document_title, text=c.content)
                for i, c in enumerate(context, start=1)
            ]
            with timer.stage("generate"):
                result = chat.complete(SYSTEM_PROMPT, build_user_prompt(question, sources))
            outcome.chat_model = result.model or chat.model
            outcome.prompt_tokens = result.input_tokens
            outcome.completion_tokens = result.output_tokens
            chat_cost = prices.cost(chat.model, result.input_tokens, result.output_tokens)
            outcome.cost_usd = emb_cost.usd + chat_cost.usd
            outcome.cost_known = emb_cost.known and chat_cost.known

            if not result.text:
                raise RagError(FailureMode.EMPTY_COMPLETION, "The model returned an empty answer.",
                               detail=f"stop_reason={result.stop_reason}")

            # 4. Verify citations against the sources we actually supplied.
            check = check_citations(result.text, len(sources))
            valid = set(check.valid)
            outcome.citation_count = len(valid)
            outcome.invalid_citation_count = len(check.invalid)

            if check.insufficient:
                outcome.status = QueryLog.Status.INSUFFICIENT
                outcome.failure_mode = FailureMode.INSUFFICIENT_CONTEXT.value
                outcome.answer = INSUFFICIENT_ANSWER
                valid = set()
            else:
                outcome.answer = _strip_invalid_citations(check.answer, valid)
                if check.invalid:
                    outcome.status = QueryLog.Status.DEGRADED
                    outcome.failure_mode = FailureMode.INVALID_CITATION.value
                elif not valid:
                    outcome.status = QueryLog.Status.DEGRADED
                    outcome.failure_mode = FailureMode.UNCITED_ANSWER.value
                else:
                    outcome.status = QueryLog.Status.ANSWERED

            outcome.sources = [
                _source_payload(i, c, i in valid) for i, c in enumerate(context, start=1)
            ]

    except RagError as exc:
        outcome.status = QueryLog.Status.ERROR
        outcome.failure_mode = exc.mode.value
        outcome.error_detail = exc.detail or exc.public_message
        latency = timer.total_ms
        _log(outcome, timer, latency, logging.WARNING if exc.http_status < 500 else logging.ERROR)
        _persist(outcome, timer, latency)
        record_spend(outcome.cost_usd)
        raise
    except Exception as exc:
        outcome.status = QueryLog.Status.ERROR
        outcome.failure_mode = FailureMode.INTERNAL_ERROR.value
        outcome.error_detail = f"{type(exc).__name__}: {exc}"
        latency = timer.total_ms
        logger.exception("rag.query.unhandled")
        _log(outcome, timer, latency, logging.ERROR)
        _persist(outcome, timer, latency)
        record_spend(outcome.cost_usd)
        raise RagError(FailureMode.INTERNAL_ERROR, "Something went wrong answering this question.") from exc

    latency = timer.total_ms
    level = logging.INFO if outcome.status == QueryLog.Status.ANSWERED else logging.WARNING
    _log(outcome, timer, latency, level)
    row = _persist(outcome, timer, latency)
    record_spend(outcome.cost_usd)

    return {
        "query_id": str(row.id) if row else None,
        "request_id": request_id,
        "answer": outcome.answer,
        "status": outcome.status,
        "grounded": outcome.status == QueryLog.Status.ANSWERED,
        "failure_mode": outcome.failure_mode or None,
        "sources": outcome.sources,
        "usage": {
            "provider": outcome.provider,
            "chat_model": outcome.chat_model,
            "embedding_model": outcome.embedding_model,
            "embedding_tokens": outcome.embedding_tokens,
            "prompt_tokens": outcome.prompt_tokens,
            "completion_tokens": outcome.completion_tokens,
            "cost_usd": str(outcome.cost_usd),
            "cost_known": outcome.cost_known,
        },
        "latency_ms": {"total": latency, **timer.stages},
    }
