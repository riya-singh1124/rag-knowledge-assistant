from __future__ import annotations

import os

from django.conf import settings
from django.db import connection
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from rag.errors import FailureMode, RagError
from rag.extract import extract_text

from .demo import check_upload_allowed, demo_status
from .ingestion import ingest_document
from .metrics import summarize
from .models import Document, QueryLog
from .providers import provider_status
from .qa import answer_question
from .serializers import (
    ChunkSerializer,
    DocumentCreateSerializer,
    DocumentSerializer,
    QueryLogSerializer,
    QueryRequestSerializer,
)


class PingView(APIView):
    """Liveness only - never touches the database, so uptime checks and
    keep-warm pings don't keep a scale-to-zero database awake."""

    permission_classes = [AllowAny]
    throttle_classes: list = []

    def get(self, request):
        return Response({"status": "ok"})


class HealthView(APIView):
    """Liveness + dependency check. Public (no API key) for load balancers."""

    permission_classes = [AllowAny]
    throttle_scope = "read"

    def get(self, request):
        db_ok, pgvector = True, None
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                if connection.vendor == "postgresql":
                    cursor.execute("SELECT extversion FROM pg_extension WHERE extname = %s", ["vector"])
                    row = cursor.fetchone()
                    pgvector = row[0] if row else None
        except Exception:
            db_ok = False
        healthy = db_ok and (connection.vendor != "postgresql" or pgvector is not None)
        return Response(
            {"status": "ok" if healthy else "degraded", "database": db_ok, "pgvector": pgvector},
            status=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class ConfigView(APIView):
    """Non-secret runtime config the UI needs (limits, provider availability)."""

    throttle_scope = "read"

    def get(self, request):
        rag = settings.RAG
        return Response(
            {
                **provider_status(),
                "default_top_k": rag["DEFAULT_TOP_K"],
                "max_top_k": rag["MAX_TOP_K"],
                "max_question_chars": rag["MAX_QUESTION_CHARS"],
                "max_upload_bytes": settings.MAX_UPLOAD_BYTES,
                "chunk_size_tokens": rag["CHUNK_SIZE_TOKENS"],
                "chunk_overlap_tokens": rag["CHUNK_OVERLAP_TOKENS"],
                "min_similarity": rag["MIN_SIMILARITY"],
                "demo": demo_status(),
            }
        )


class DocumentListCreateView(generics.ListAPIView):
    serializer_class = DocumentSerializer

    def get_throttles(self):
        self.throttle_scope = "upload" if self.request.method == "POST" else "read"
        return super().get_throttles()

    def get_queryset(self):
        qs = Document.objects.all()
        status_filter = self.request.query_params.get("status")
        if status_filter:
            if status_filter not in Document.Status.values:
                raise ValidationError({"status": f"Must be one of {Document.Status.values}."})
            qs = qs.filter(status=status_filter)
        search = self.request.query_params.get("search", "").strip()[:100]
        if search:
            qs = qs.filter(title__icontains=search)  # ORM -> parameterized LIKE
        return qs

    def post(self, request):
        check_upload_allowed()  # demo caps: uploads on/off, doc limit, daily budget
        payload = DocumentCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        if "file" in data:
            upload = data["file"]
            filename = os.path.basename(upload.name)
            raw = upload.read(settings.MAX_UPLOAD_BYTES + 1)
            if len(raw) > settings.MAX_UPLOAD_BYTES:  # don't trust the declared size
                raise RagError(FailureMode.VALIDATION_ERROR, "File is too large.")
            text = extract_text(filename, raw, max_pdf_pages=settings.MAX_PDF_PAGES)
            document = ingest_document(
                title=data.get("title") or os.path.splitext(filename)[0][:255],
                text=text,
                source_type=Document.SourceType.UPLOAD,
                filename=filename,
                content_type=(upload.content_type or "")[:100],
                size_bytes=len(raw),
            )
        else:
            text = data["text"]
            document = ingest_document(
                title=data["title"],
                text=text,
                source_type=Document.SourceType.TEXT,
                size_bytes=len(text.encode("utf-8")),
            )
        return Response(DocumentSerializer(document).data, status=status.HTTP_201_CREATED)


class DocumentDetailView(generics.RetrieveDestroyAPIView):
    serializer_class = DocumentSerializer
    queryset = Document.objects.all()
    throttle_scope = "read"

    def perform_destroy(self, instance):
        if instance.pinned:
            raise RagError(FailureMode.PROTECTED_DOCUMENT, "Sample documents can't be deleted.")
        instance.delete()


class DocumentChunksView(generics.ListAPIView):
    serializer_class = ChunkSerializer
    throttle_scope = "read"

    def get_queryset(self):
        document = get_object_or_404(Document, pk=self.kwargs["pk"])
        return document.chunks.defer("embedding").order_by("ordinal")


class QueryView(APIView):
    throttle_scope = "query"

    def post(self, request):
        payload = QueryRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        result = answer_question(
            question=data["question"],
            top_k=data.get("top_k") or settings.RAG["DEFAULT_TOP_K"],
            document_ids=data.get("document_ids") or None,
            provider=data.get("provider"),
            request_id=getattr(request, "request_id", ""),
        )
        return Response(result)


class QueryLogListView(generics.ListAPIView):
    serializer_class = QueryLogSerializer
    throttle_scope = "read"

    def get_queryset(self):
        qs = QueryLog.objects.all()
        for param, choices in (("status", QueryLog.Status.values), ("failure_mode", [m.value for m in FailureMode])):
            value = self.request.query_params.get(param)
            if value:
                if value not in choices:
                    raise ValidationError({param: "Invalid value."})
                qs = qs.filter(**{param: value})
        return qs


class MetricsView(APIView):
    throttle_scope = "read"

    def get(self, request):
        raw = request.query_params.get("hours", "24")
        try:
            hours = int(raw)
        except ValueError:
            raise ValidationError({"hours": "Must be an integer."}) from None
        if not 1 <= hours <= 24 * 30:
            raise ValidationError({"hours": "Must be between 1 and 720."})
        return Response(summarize(hours))
