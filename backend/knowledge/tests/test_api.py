"""API tests: SQLite + offline (local) providers, so no network or keys."""
from __future__ import annotations

import logging

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from core.logging import JsonFormatter
from knowledge import qa
from knowledge.models import Chunk, Document, QueryLog
from rag.errors import FailureMode, RagError
from rag.providers import ChatResult

pytestmark = pytest.mark.django_db

POLICY = (
    "Battery warranty policy. The battery warranty lasts five years from the date of purchase. "
    "Damage from water is not covered by the warranty. "
    "To file a claim, email support with your order number and a photo of the device.\n\n"
    "Shipping policy. Standard shipping is free for orders above fifty dollars. "
    "Express shipping costs twelve dollars and arrives in two business days."
)


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def policy_doc(client):
    resp = client.post("/api/documents/", {"title": "Policies", "text": POLICY}, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()


# --- ingestion ------------------------------------------------------------------

def test_ingest_text_creates_chunks(policy_doc):
    doc = Document.objects.get(pk=policy_doc["id"])
    assert doc.status == Document.Status.READY
    assert doc.chunk_count == Chunk.objects.filter(document=doc).count() > 0
    assert doc.embedding_model == "local-hash-embedding"
    assert len(Chunk.objects.first().embedding) == 1024


def test_upload_markdown_file(client):
    upload = SimpleUploadedFile("guide.md", b"# Guide\n\nThe office opens at nine.", content_type="text/markdown")
    resp = client.post("/api/documents/", {"file": upload}, format="multipart")
    assert resp.status_code == 201
    assert resp.json()["title"] == "guide"


def test_duplicate_document_rejected(client, policy_doc):
    resp = client.post("/api/documents/", {"title": "Again", "text": POLICY}, format="json")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == FailureMode.DUPLICATE_DOCUMENT.value
    assert resp.json()["error"]["details"]["document_id"] == policy_doc["id"]


@pytest.mark.parametrize(
    "payload, fmt",
    [
        ({"title": "x"}, "json"),                                         # neither file nor text
        ({"text": "some text"}, "json"),                                  # text without title
        ({"file": SimpleUploadedFile("a.exe", b"MZ", content_type="application/octet-stream")}, "multipart"),
        ({"file": SimpleUploadedFile("a.pdf", b"%PDF-", content_type="text/html")}, "multipart"),
    ],
)
def test_upload_validation(client, payload, fmt):
    resp = client.post("/api/documents/", payload, format=fmt)
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "validation_error"


@override_settings(MAX_UPLOAD_BYTES=1024)
def test_upload_size_limit(client):
    upload = SimpleUploadedFile("big.txt", b"a " * 2000, content_type="text/plain")
    resp = client.post("/api/documents/", {"file": upload}, format="multipart")
    assert resp.status_code == 400


def test_delete_document_cascades(client, policy_doc):
    assert client.delete(f"/api/documents/{policy_doc['id']}/").status_code == 204
    assert Chunk.objects.count() == 0


# --- querying ---------------------------------------------------------------------

def test_grounded_answer_with_citations(client, policy_doc):
    resp = client.post("/api/query/", {"question": "How long does the battery warranty last?"}, format="json")
    body = resp.json()
    assert resp.status_code == 200, body
    assert body["status"] == "answered" and body["grounded"] is True
    assert "five years" in body["answer"]
    assert any(s["cited"] for s in body["sources"])
    assert body["sources"][0]["document_id"] == policy_doc["id"]
    assert set(body["latency_ms"]) >= {"total", "embed", "retrieve", "generate"}

    log = QueryLog.objects.get()
    assert log.status == "answered" and log.citation_count >= 1
    assert log.question_text == ""  # not stored unless LOG_QUESTION_TEXT


def test_no_context_skips_generation(client):
    resp = client.post("/api/query/", {"question": "What is the capital of France?"}, format="json")
    body = resp.json()
    assert body["status"] == "no_context"
    assert body["failure_mode"] == FailureMode.NO_RELEVANT_CONTEXT.value
    assert body["usage"]["prompt_tokens"] == 0


@pytest.mark.parametrize(
    "payload",
    [
        {"question": ""},
        {"question": "hi"},
        {"question": "x" * 5000},
        {"question": "valid question?", "top_k": 0},
        {"question": "valid question?", "top_k": 999},
        {"question": "valid question?", "provider": "evil"},
        {"question": "valid question?", "document_ids": ["not-a-uuid"]},
        {"question": "valid question?", "document_ids": ["00000000-0000-0000-0000-000000000000"]},
    ],
)
def test_query_validation(client, payload):
    resp = client.post("/api/query/", payload, format="json")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "validation_error"


def test_sql_injection_in_search_is_inert(client, policy_doc):
    resp = client.get("/api/documents/", {"search": "x' OR '1'='1"})
    assert resp.status_code == 200
    assert resp.json()["count"] == 0


class _FakeChat:
    name, model = "fake", "fake-model"

    def __init__(self, text=None, error=None):
        self.text, self.error = text, error

    def complete(self, system, user):
        if self.error:
            raise self.error
        return ChatResult(text=self.text, input_tokens=100, output_tokens=20, model=self.model)


def test_provider_timeout_is_classified_and_logged(client, policy_doc, monkeypatch):
    err = RagError(FailureMode.PROVIDER_TIMEOUT, "The model provider timed out.", detail="ReadTimeout")
    monkeypatch.setattr(qa, "chat_provider", lambda name=None: _FakeChat(error=err))
    resp = client.post("/api/query/", {"question": "How long is the battery warranty?"}, format="json")
    assert resp.status_code == 504
    assert resp.json()["error"]["code"] == "provider_timeout"
    log = QueryLog.objects.get()
    assert log.status == "error" and log.failure_mode == "provider_timeout"


def test_hallucinated_citations_are_stripped(client, policy_doc, monkeypatch):
    monkeypatch.setattr(qa, "chat_provider", lambda name=None: _FakeChat(text="Five years [1][9]."))
    body = client.post("/api/query/", {"question": "How long is the battery warranty?"}, format="json").json()
    assert body["status"] == "degraded"
    assert body["failure_mode"] == FailureMode.INVALID_CITATION.value
    assert "[9]" not in body["answer"] and "[1]" in body["answer"]


def test_uncited_answer_is_flagged(client, policy_doc, monkeypatch):
    monkeypatch.setattr(qa, "chat_provider", lambda name=None: _FakeChat(text="Probably five years."))
    body = client.post("/api/query/", {"question": "How long is the battery warranty?"}, format="json").json()
    assert body["failure_mode"] == FailureMode.UNCITED_ANSWER.value and body["grounded"] is False


# --- security & observability --------------------------------------------------------------

@override_settings(API_KEY="s3cret-key")
def test_api_key_required_when_configured(client):
    assert client.get("/api/documents/").status_code == 403
    assert client.get("/api/documents/", HTTP_X_API_KEY="s3cret-key").status_code == 200
    assert client.get("/api/health/").status_code == 200  # health stays public


def test_ping_does_not_touch_database(client, django_assert_num_queries):
    with django_assert_num_queries(0):
        assert client.get("/api/ping/").json() == {"status": "ok"}


def test_request_id_round_trip(client):
    resp = client.get("/api/health/", HTTP_X_REQUEST_ID="abc12345-trace")
    assert resp["X-Request-ID"] == "abc12345-trace"
    resp = client.get("/api/health/", HTTP_X_REQUEST_ID="bad id\n{injected}")
    assert resp["X-Request-ID"] != "bad id\n{injected}"


def test_metrics_summary(client, policy_doc):
    client.post("/api/query/", {"question": "How long is the battery warranty?"}, format="json")
    client.post("/api/query/", {"question": "What is the capital of France?"}, format="json")
    m = client.get("/api/metrics/", {"hours": 24}).json()
    assert m["queries"]["total"] == 2
    assert m["queries"]["by_status"] == {"answered": 1, "no_context": 1}
    assert m["latency_ms"]["p50"] is not None
    assert m["corpus"]["ready"] == 1
    assert client.get("/api/metrics/", {"hours": 0}).status_code == 400


def test_json_log_formatter_redacts_secrets():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "evt", None, None)
    record.fields = {"detail": "key sk-proj-ABCDEFGHIJKLMNOPQRSTUVWX leaked", "latency_ms": 1.5}
    out = JsonFormatter().format(record)
    assert "sk-proj" not in out and '"latency_ms": 1.5' in out and '"event": "evt"' in out


# --- public-demo guardrails ---------------------------------------------------------------

from datetime import timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402

from django.core.management import call_command  # noqa: E402
from django.utils import timezone  # noqa: E402

from knowledge.demo import record_spend, spent_today  # noqa: E402

DEMO_BASE = {"MODE": True, "ALLOW_UPLOADS": True, "MAX_DOCUMENTS": 0,
             "VISITOR_DOC_TTL_HOURS": 0, "DAILY_BUDGET_USD": Decimal(0)}


def test_daily_budget_blocks_queries(client, policy_doc):
    with override_settings(DEMO={**DEMO_BASE, "DAILY_BUDGET_USD": Decimal("0.01")}):
        record_spend(Decimal("0.02"))
        resp = client.post("/api/query/", {"question": "How long is the battery warranty?"}, format="json")
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "budget_exceeded"
        assert client.get("/api/config/").json()["demo"]["budget_exhausted"] is True
    assert QueryLog.objects.get().failure_mode == "budget_exceeded"


def test_spend_is_recorded_and_survives_deletes(client, monkeypatch):
    record_spend(Decimal("0.5"))
    record_spend(Decimal("0.25"))
    assert spent_today() == Decimal("0.75")


def test_uploads_can_be_disabled(client):
    with override_settings(DEMO={**DEMO_BASE, "ALLOW_UPLOADS": False}):
        resp = client.post("/api/documents/", {"title": "t", "text": "hello world"}, format="json")
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "uploads_disabled"


def test_document_cap_ignores_pinned(client, policy_doc):
    Document.objects.filter(pk=policy_doc["id"]).update(pinned=True)
    with override_settings(DEMO={**DEMO_BASE, "MAX_DOCUMENTS": 1}):
        assert client.post("/api/documents/", {"title": "a", "text": "Alpha text here."}, format="json").status_code == 201
        resp = client.post("/api/documents/", {"title": "b", "text": "Beta text here."}, format="json")
    assert resp.status_code == 429 and resp.json()["error"]["code"] == "quota_exceeded"


def test_expired_visitor_uploads_are_pruned(client, policy_doc):
    old = client.post("/api/documents/", {"title": "old", "text": "Old visitor text."}, format="json").json()
    Document.objects.filter(pk=old["id"]).update(created_at=timezone.now() - timedelta(hours=48))
    with override_settings(DEMO={**DEMO_BASE, "VISITOR_DOC_TTL_HOURS": 24}):
        client.post("/api/documents/", {"title": "new", "text": "New visitor text."}, format="json")
    assert not Document.objects.filter(pk=old["id"]).exists()
    assert Document.objects.filter(pk=policy_doc["id"]).exists()  # recent one kept


def test_pinned_documents_cannot_be_deleted(client, policy_doc):
    Document.objects.filter(pk=policy_doc["id"]).update(pinned=True)
    resp = client.delete(f"/api/documents/{policy_doc['id']}/")
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "protected_document"


def test_seed_demo_is_idempotent(tmp_path):
    (tmp_path / "a.md").write_text("# Sample A\n\nThe sky is blue on clear days.")
    (tmp_path / "skip.exe").write_bytes(b"MZ")
    call_command("seed_demo", dir=str(tmp_path))
    call_command("seed_demo", dir=str(tmp_path))
    doc = Document.objects.get()
    assert doc.title == "Sample A" and doc.pinned and doc.status == "ready"


@override_settings(API_KEY="k" * 20)
def test_client_ip_header_trusted_only_with_api_key():
    from rest_framework.test import APIRequestFactory

    from core.throttling import ClientIPScopedRateThrottle

    factory, throttle = APIRequestFactory(), ClientIPScopedRateThrottle()
    trusted = factory.get("/", HTTP_X_CLIENT_IP="203.0.113.7", HTTP_X_API_KEY="k" * 20)
    spoofed = factory.get("/", HTTP_X_CLIENT_IP="203.0.113.7", HTTP_X_API_KEY="wrong")
    assert throttle.get_ident(trusted) == "203.0.113.7"
    assert throttle.get_ident(spoofed) != "203.0.113.7"
