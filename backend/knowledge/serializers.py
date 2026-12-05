"""Request validation. Every input is bounded (length, size, range, type)
before it reaches the pipeline."""
from __future__ import annotations

import os

from django.conf import settings
from rest_framework import serializers

from rag.extract import ALLOWED_CONTENT_TYPES, ALLOWED_EXTENSIONS
from rag.sanitize import normalize_question, strip_control_chars

from .models import Chunk, Document, QueryLog


class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = [
            "id", "title", "source_type", "filename", "content_type", "size_bytes",
            "pinned", "status", "error_code", "char_count", "chunk_count", "token_count",
            "embedding_model", "embedding_tokens", "embedding_cost_usd",
            "ingest_latency_ms", "created_at", "updated_at",
        ]
        read_only_fields = fields


class ChunkSerializer(serializers.ModelSerializer):
    class Meta:
        model = Chunk
        fields = ["id", "ordinal", "content", "start_char", "end_char", "token_count"]
        read_only_fields = fields


class DocumentCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    file = serializers.FileField(required=False, allow_empty_file=False, max_length=255)
    text = serializers.CharField(required=False, allow_blank=False, trim_whitespace=True)

    def validate_title(self, value: str) -> str:
        return " ".join(strip_control_chars(value).split())

    def validate_text(self, value: str) -> str:
        if len(value) > settings.MAX_DOCUMENT_CHARS:
            raise serializers.ValidationError(
                f"Text is too long (limit {settings.MAX_DOCUMENT_CHARS:,} characters)."
            )
        return value

    def validate_file(self, upload):
        if upload.size > settings.MAX_UPLOAD_BYTES:
            raise serializers.ValidationError(
                f"File is too large (limit {settings.MAX_UPLOAD_BYTES // (1024 * 1024)} MB)."
            )
        name = os.path.basename(upload.name or "")
        ext = os.path.splitext(name)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise serializers.ValidationError(
                f"Unsupported file type. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
            )
        content_type = (upload.content_type or "").split(";")[0].strip().lower()
        if content_type not in ALLOWED_CONTENT_TYPES[ext]:
            raise serializers.ValidationError(f"Content type '{content_type}' does not match '{ext}'.")
        return upload

    def validate(self, attrs):
        has_file, has_text = "file" in attrs, bool(attrs.get("text"))
        if has_file == has_text:
            raise serializers.ValidationError("Provide exactly one of 'file' or 'text'.")
        if has_text and not attrs.get("title"):
            raise serializers.ValidationError({"title": "A title is required for pasted text."})
        return attrs


class QueryRequestSerializer(serializers.Serializer):
    question = serializers.CharField(min_length=3, trim_whitespace=True)
    top_k = serializers.IntegerField(required=False, min_value=1)
    document_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, allow_empty=True, max_length=50
    )
    provider = serializers.CharField(required=False, max_length=32)

    def validate_question(self, value: str) -> str:
        value = normalize_question(value)
        limit = settings.RAG["MAX_QUESTION_CHARS"]
        if len(value) > limit:
            raise serializers.ValidationError(f"Question is too long (limit {limit} characters).")
        if len(value) < 3:
            raise serializers.ValidationError("Question is too short.")
        return value

    def validate_top_k(self, value: int) -> int:
        if value > settings.RAG["MAX_TOP_K"]:
            raise serializers.ValidationError(f"top_k must be <= {settings.RAG['MAX_TOP_K']}.")
        return value

    def validate_provider(self, value: str) -> str:
        if value not in settings.RAG["ENABLED_LLM_PROVIDERS"]:
            raise serializers.ValidationError(
                f"Unknown provider. Choose one of: {', '.join(settings.RAG['ENABLED_LLM_PROVIDERS'])}."
            )
        return value

    def validate_document_ids(self, value):
        ids = list(dict.fromkeys(value))  # de-duplicate, keep order
        if ids:
            found = set(
                Document.objects.filter(id__in=ids, status=Document.Status.READY).values_list("id", flat=True)
            )
            missing = [str(i) for i in ids if i not in found]
            if missing:
                raise serializers.ValidationError(f"Unknown or not-ready document ids: {', '.join(missing)}")
        return ids


class QueryLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = QueryLog
        exclude = ["question_sha256"]
