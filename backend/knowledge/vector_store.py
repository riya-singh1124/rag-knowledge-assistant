"""Similarity search over chunk embeddings.

PgVectorStore runs one parameterized SQL query using pgvector's cosine
distance operator (`<=>`), served by the HNSW index created in the initial
migration. All values - the query vector, status, document filter and limit -
are bound parameters. The only interpolated pieces are table names, which come
from Django model metadata, never from user input.

PythonVectorStore is a brute-force fallback used on non-Postgres databases
(the SQLite test suite).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol, Sequence

from django.db import connection, transaction

from rag.vectors import cosine_similarity, to_pgvector_literal

from .models import Chunk, Document


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: int
    document_id: uuid.UUID
    document_title: str
    ordinal: int
    content: str
    start_char: int
    end_char: int
    token_count: int
    score: float


class VectorStore(Protocol):
    def search(
        self,
        query_vector: Sequence[float],
        *,
        top_k: int,
        document_ids: Sequence[uuid.UUID] | None = None,
    ) -> list[RetrievedChunk]: ...


class PgVectorStore:
    def search(self, query_vector, *, top_k, document_ids=None):
        chunk_table = connection.ops.quote_name(Chunk._meta.db_table)
        doc_table = connection.ops.quote_name(Document._meta.db_table)
        vector = to_pgvector_literal(query_vector)

        doc_filter = ""
        params: list = [vector, Document.Status.READY]
        if document_ids:
            doc_filter = "AND c.document_id = ANY(%s)"
            params.append([uuid.UUID(str(d)) for d in document_ids])
        params.extend([vector, int(top_k)])

        sql = f"""
            SELECT c.id, c.document_id, d.title, c.ordinal, c.content,
                   c.start_char, c.end_char, c.token_count,
                   1 - (c.embedding <=> %s::vector) AS score
            FROM {chunk_table} AS c
            JOIN {doc_table} AS d ON d.id = c.document_id
            WHERE d.status = %s {doc_filter}
            ORDER BY c.embedding <=> %s::vector
            LIMIT %s
        """
        with transaction.atomic(), connection.cursor() as cursor:
            # Widen the HNSW candidate list (transaction-local) so filtered
            # queries still return enough rows.
            cursor.execute(
                "SELECT set_config('hnsw.ef_search', %s, true)",
                [str(max(40, int(top_k) * 4))],
            )
            cursor.execute(sql, params)
            rows = cursor.fetchall()

        return [
            RetrievedChunk(
                chunk_id=r[0],
                document_id=r[1] if isinstance(r[1], uuid.UUID) else uuid.UUID(str(r[1])),
                document_title=r[2],
                ordinal=r[3],
                content=r[4],
                start_char=r[5],
                end_char=r[6],
                token_count=r[7],
                score=float(r[8]),
            )
            for r in rows
        ]


class PythonVectorStore:
    def search(self, query_vector, *, top_k, document_ids=None):
        qs = Chunk.objects.filter(document__status=Document.Status.READY).select_related("document")
        if document_ids:
            qs = qs.filter(document_id__in=list(document_ids))
        scored = [
            RetrievedChunk(
                chunk_id=c.id,
                document_id=c.document_id,
                document_title=c.document.title,
                ordinal=c.ordinal,
                content=c.content,
                start_char=c.start_char,
                end_char=c.end_char,
                token_count=c.token_count,
                score=cosine_similarity(query_vector, c.embedding),
            )
            for c in qs.iterator()
        ]
        scored.sort(key=lambda r: r.score, reverse=True)
        return scored[:top_k]


def get_vector_store() -> VectorStore:
    return PgVectorStore() if connection.vendor == "postgresql" else PythonVectorStore()
