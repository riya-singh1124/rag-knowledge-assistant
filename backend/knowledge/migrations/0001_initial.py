import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import knowledge.fields


def create_pgvector_extension(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("CREATE EXTENSION IF NOT EXISTS vector")


def create_vector_index(apps, schema_editor):
    # HNSW index for approximate nearest-neighbour search by cosine distance.
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "CREATE INDEX IF NOT EXISTS knowledge_chunk_embedding_hnsw "
            "ON knowledge_chunk USING hnsw (embedding vector_cosine_ops) "
            "WITH (m = 16, ef_construction = 64)"
        )


def drop_vector_index(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP INDEX IF EXISTS knowledge_chunk_embedding_hnsw")


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        migrations.RunPython(create_pgvector_extension, migrations.RunPython.noop),
        migrations.CreateModel(
            name="Document",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("title", models.CharField(max_length=255)),
                ("source_type", models.CharField(choices=[("upload", "Upload"), ("text", "Text")], max_length=16)),
                ("filename", models.CharField(blank=True, max_length=255)),
                ("content_type", models.CharField(blank=True, max_length=100)),
                ("size_bytes", models.PositiveIntegerField(default=0)),
                ("checksum", models.CharField(max_length=64, unique=True)),
                ("status", models.CharField(choices=[("processing", "Processing"), ("ready", "Ready"), ("failed", "Failed")], default="processing", max_length=16)),
                ("error_code", models.CharField(blank=True, max_length=64)),
                ("char_count", models.PositiveIntegerField(default=0)),
                ("chunk_count", models.PositiveIntegerField(default=0)),
                ("token_count", models.PositiveIntegerField(default=0)),
                ("embedding_model", models.CharField(blank=True, max_length=100)),
                ("embedding_tokens", models.PositiveIntegerField(default=0)),
                ("embedding_cost_usd", models.DecimalField(decimal_places=8, default=0, max_digits=12)),
                ("ingest_latency_ms", models.FloatField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddIndex(
            model_name="document",
            index=models.Index(fields=["status", "-created_at"], name="doc_status_created_idx"),
        ),
        migrations.CreateModel(
            name="Chunk",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ordinal", models.PositiveIntegerField()),
                ("content", models.TextField()),
                ("start_char", models.PositiveIntegerField()),
                ("end_char", models.PositiveIntegerField()),
                ("token_count", models.PositiveIntegerField()),
                ("embedding", knowledge.fields.VectorField(dimensions=settings.RAG["EMBEDDING_DIMENSIONS"])),
                ("document", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="chunks", to="knowledge.document")),
            ],
            options={"ordering": ["document", "ordinal"]},
        ),
        migrations.AddConstraint(
            model_name="chunk",
            constraint=models.UniqueConstraint(fields=("document", "ordinal"), name="uniq_chunk_ordinal"),
        ),
        migrations.RunPython(create_vector_index, drop_vector_index),
        migrations.CreateModel(
            name="QueryLog",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("request_id", models.CharField(db_index=True, max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("question_sha256", models.CharField(max_length=64)),
                ("question_chars", models.PositiveIntegerField()),
                ("question_text", models.TextField(blank=True)),
                ("llm_provider", models.CharField(max_length=32)),
                ("chat_model", models.CharField(blank=True, max_length=100)),
                ("embedding_model", models.CharField(blank=True, max_length=100)),
                ("top_k", models.PositiveSmallIntegerField()),
                ("retrieved_count", models.PositiveSmallIntegerField(default=0)),
                ("top_score", models.FloatField(null=True)),
                ("latency_ms", models.FloatField(default=0)),
                ("embed_ms", models.FloatField(default=0)),
                ("retrieve_ms", models.FloatField(default=0)),
                ("generate_ms", models.FloatField(default=0)),
                ("embedding_tokens", models.PositiveIntegerField(default=0)),
                ("prompt_tokens", models.PositiveIntegerField(default=0)),
                ("completion_tokens", models.PositiveIntegerField(default=0)),
                ("cost_usd", models.DecimalField(decimal_places=8, default=0, max_digits=12)),
                ("cost_known", models.BooleanField(default=True)),
                ("status", models.CharField(choices=[("answered", "Answered"), ("no_context", "No Context"), ("insufficient", "Insufficient"), ("degraded", "Degraded"), ("error", "Error")], max_length=16)),
                ("failure_mode", models.CharField(blank=True, db_index=True, max_length=64)),
                ("error_detail", models.CharField(blank=True, max_length=500)),
                ("citation_count", models.PositiveSmallIntegerField(default=0)),
                ("invalid_citation_count", models.PositiveSmallIntegerField(default=0)),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
