from django.contrib import admin

from .models import Chunk, DailySpend, Document, QueryLog


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ["title", "status", "chunk_count", "token_count", "embedding_cost_usd", "created_at"]
    list_filter = ["status", "source_type"]
    search_fields = ["title", "filename"]
    readonly_fields = [f.name for f in Document._meta.fields]


@admin.register(Chunk)
class ChunkAdmin(admin.ModelAdmin):
    list_display = ["document", "ordinal", "token_count"]
    exclude = ["embedding"]
    readonly_fields = ["document", "ordinal", "content", "start_char", "end_char", "token_count"]


@admin.register(QueryLog)
class QueryLogAdmin(admin.ModelAdmin):
    list_display = ["created_at", "status", "failure_mode", "llm_provider", "latency_ms", "cost_usd"]
    list_filter = ["status", "failure_mode", "llm_provider"]
    readonly_fields = [f.name for f in QueryLog._meta.fields]


@admin.register(DailySpend)
class DailySpendAdmin(admin.ModelAdmin):
    list_display = ["day", "usd"]
    ordering = ["-day"]
