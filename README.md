# RAG Knowledge & Context Retrieval Assistant

A full-stack retrieval-augmented generation (RAG) system. You upload documents; it chunks and embeds them into PostgreSQL with **pgvector**. When you ask a question, it retrieves the most similar passages and has an LLM (**OpenAI** or **Claude**) answer **only from those passages, with `[n]` citations**. Each citation is then checked against the sources that were actually supplied.

Every query is instrumented for **latency per stage, token usage, dollar cost and failure mode**. The results are written as structured JSON logs and to a `QueryLog` table, and an observability dashboard displays them.

> **Live demo:** _add your Vercel URL here_ · **Deploy your own for free:** see [DEPLOY.md](DEPLOY.md) (Vercel + Render + Neon)

**Stack:** Next.js 15 · React 19 · TypeScript · Python 3.12 · Django 5 · Django REST Framework · PostgreSQL 16 + pgvector · OpenAI / Claude / Gemini APIs · Docker Compose

---

## Architecture

```mermaid
flowchart LR
    subgraph Browser
      UI[Next.js UI<br/>Assistant + Observability]
    end
    subgraph Next.js server
      P[/api/backend/* proxy<br/>adds X-API-Key from env/]
    end
    subgraph Django REST API
      V[Serializers<br/>input validation] --> ING[Ingestion<br/>extract → normalise → dedupe → chunk → embed]
      V --> QA[Query pipeline<br/>embed → retrieve → ground → generate → verify citations]
      QA --> T[Telemetry<br/>JSON logs + QueryLog]
    end
    DB[(PostgreSQL + pgvector<br/>HNSW cosine index)]
    LLM[[OpenAI embeddings<br/>OpenAI / Claude chat]]

    UI --> P --> V
    ING --> DB
    QA --> DB
    ING --> LLM
    QA --> LLM
```

### Query pipeline

1. **Validate.** The question is normalised (control characters stripped) and length-bounded. `top_k`, `provider` and `document_ids` are checked against allowlists and ranges.
2. **Embed** the question with the configured embedding model.
3. **Retrieve** with a single parameterized pgvector query: `ORDER BY embedding <=> %s::vector LIMIT %s`. An HNSW index serves it, and results can optionally be filtered to selected documents.
4. **Gate.** Chunks below `MIN_SIMILARITY` are dropped. If nothing is left, the API returns `no_relevant_context` **without calling the LLM**, so it neither pays for nor hallucinates an answer it can't ground.
5. **Ground.** The highest-scoring chunks are packed into a token budget (`MAX_CONTEXT_TOKENS`) as numbered `<source>` blocks. Their content is HTML-escaped so a document can't close the tag and inject instructions. The system prompt tells the model to cite every claim, use no outside knowledge, and reply `INSUFFICIENT_CONTEXT` when the sources don't answer the question.
6. **Generate** with OpenAI or Claude, chosen per request.
7. **Verify.** `[n]` citations are parsed. Citations to sources that were never supplied are stripped and flagged `invalid_citation`. Answers with no citations are flagged `uncited_answer`. Only answers with valid citations count as `grounded`.
8. **Record** latency per stage, tokens, cost, outcome and failure mode in a JSON log line and a `QueryLog` row.

### Chunking

Text is split into sentence/paragraph units. Oversized units are split on words, and oversized "words" such as base64 blobs on characters. The units are then packed greedily into chunks of at most `CHUNK_SIZE_TOKENS` (default 400), with about `CHUNK_OVERLAP_TOKENS` (60) of overlap so facts that cross a boundary stay retrievable. The budget is checked by counting the actual span with `tiktoken`, so it is a hard limit rather than an estimate. Each chunk stores its character offsets into the source.

---

## Quick start (Docker)

```bash
cp .env.example .env
# Set DJANGO_SECRET_KEY, POSTGRES_PASSWORD, API_KEY and OPENAI_API_KEY (and/or ANTHROPIC_API_KEY)
docker compose up --build
```

- App: http://localhost:3000 (try uploading `backend/seed_data/employee-handbook.md`)
- API: http://localhost:8000/api/health/

**No API keys?** Set `EMBEDDING_PROVIDER=local` and `LLM_PROVIDER=local`. The whole pipeline then runs offline: feature-hashed embeddings and an extractive "LLM" that quotes the best-matching sentences with citations. This mode is useful for demos and CI. Also set `MIN_SIMILARITY=0.1` and `CHUNK_SIZE_TOKENS=150`. The hashing embedder matches on keywords and produces lower cosine scores than real embedding models.

> **Providers:** `gemini` (free tier, via Google's OpenAI-compatible endpoint, so it shares the OpenAI code path), `openai`, `anthropic` (chat only) and `local` (offline). Embeddings come from Gemini, OpenAI or the local embedder even when Claude writes the answer, because Anthropic doesn't offer an embeddings endpoint. If an endpoint ignores the `dimensions` parameter, longer embeddings are truncated and re-normalised to fit the column. That's valid for Matryoshka-trained models such as text-embedding-3 and gemini-embedding-001. `EMBEDDING_DIMENSIONS` sets the `vector(N)` column size, so changing it after the first migration means re-creating the table and re-indexing.

## Local development

```bash
# Database
docker compose up db

# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py migrate          # creates the pgvector extension + HNSW index
DJANGO_DEBUG=true python manage.py runserver

# Frontend
cd frontend
cp .env.example .env.local        # BACKEND_URL / BACKEND_API_KEY
npm install && npm run dev
```

## Tests

```bash
cd backend
pytest                       # all tests: SQLite + offline providers, no network or keys needed
pytest tests/unit            # framework-free RAG core only (no Django needed)
```

What the tests cover:

- **Chunking:** token budget is a hard limit, overlap is present, the loop always makes progress, and oversized input is split.
- **Pricing**, prompt escaping, citation parsing, vector serialisation, file-type and binary rejection, and secret redaction in logs.
- **API:** ingestion, duplicate detection (409), upload validation (size, extension, MIME mismatch) and query validation (length, `top_k` range, unknown provider, bad and unknown UUIDs).
- **Outcomes:** grounded answers with citations; the no-context path skipping the LLM; provider timeouts mapping to 504 and being logged; hallucinated citations being stripped; uncited answers being flagged.
- **Security:** a SQL-injection string in search stays inert, the API key is enforced, request-id header injection is rejected, and the metrics aggregation is correct.

---

## API

All endpoints are under `/api/`. When `API_KEY` is set, every endpoint except `health/` requires an `X-API-Key` header. Errors always have this shape:

```json
{"error": {"code": "provider_timeout", "message": "The model provider timed out.", "request_id": "9f2c…", "details": null}}
```

| Method | Path | Purpose |
|---|---|---|
| GET | `ping/` | Liveness only, no DB access (public; for uptime checks and keep-warm) |
| GET | `health/` | DB + pgvector check (public) |
| GET | `config/` | Non-secret runtime config: limits, which providers are configured |
| GET | `documents/?search=&status=` | List documents (paginated) |
| POST | `documents/` | Index a document: multipart `file` (+ optional `title`) or JSON `{title, text}` |
| GET / DELETE | `documents/{id}/` | Get or delete (cascades to chunks) |
| GET | `documents/{id}/chunks/` | Inspect a document's chunks |
| POST | `query/` | `{question, top_k?, provider?, document_ids?}` → answer + sources + usage + latency |
| GET | `query-logs/?status=&failure_mode=` | Per-query telemetry rows |
| GET | `metrics/?hours=24` | Aggregates: p50/p95/p99 latency, stage averages, cost, tokens, failure modes, per-model, hourly series |

Example query response (abridged):

```json
{
  "answer": "Employees may work remotely up to 3 days per week [1]. Fully remote needs department-head approval [1].",
  "status": "answered",
  "grounded": true,
  "sources": [{"number": 1, "document_title": "employee-handbook", "chunk_ordinal": 2, "score": 0.612, "cited": true, "content": "…"}],
  "usage": {"provider": "anthropic", "chat_model": "claude-sonnet-5-5", "prompt_tokens": 1243, "completion_tokens": 48, "embedding_tokens": 9, "cost_usd": "0.00296618", "cost_known": true},
  "latency_ms": {"total": 1384.2, "embed": 141.7, "retrieve": 6.3, "generate": 1229.8},
  "request_id": "5b1e…"
}
```

---

## Observability

### Structured logs

Every line on stdout is one JSON object with a stable `event` name and the `request_id`. The request id is honoured from `X-Request-ID` when well-formed (the Next.js proxy forwards it), returned in the response header, and stored on the `QueryLog` row, so a user-visible id maps straight to the logs.

```json
{"ts":"2026-12-03T12:52:01.123Z","level":"INFO","logger":"rag.query","event":"rag.query.completed","request_id":"5b1e…",
 "status":"answered","provider":"anthropic","chat_model":"claude-sonnet-5-5","question_sha256":"a41f09c2…","question_chars":52,
 "top_k":5,"retrieved":5,"top_score":0.612,"latency_ms":1384.2,"stages_ms":{"embed":141.7,"retrieve":6.3,"generate":1229.8},
 "embedding_tokens":9,"prompt_tokens":1243,"completion_tokens":48,"cost_usd":"0.00296618","cost_known":true,"citations":1,"invalid_citations":0}
```

Events: `http.request`, `rag.ingest.started|completed|failed`, `rag.query.completed|failed`, `api.error`, `api.unhandled_exception`.

**Privacy:** questions are logged as a SHA-256 prefix plus a length, unless `LOG_QUESTION_TEXT=true`. All log strings pass through a redaction filter that masks API-key patterns (`sk-…`, `sk-ant-…`, bearer tokens).

### Failure-mode taxonomy

| Code | HTTP | Meaning |
|---|---|---|
| `validation_error` | 400 | Bad input (length, range, type, unknown ids) |
| `unsupported_file` / `extraction_failed` / `empty_document` | 415 / 422 / 422 | Upload couldn't be turned into text |
| `duplicate_document` | 409 | Same normalised content already indexed (SHA-256) |
| `provider_not_configured` / `provider_auth` | 503 / 502 | Missing or rejected API key |
| `provider_rate_limit` | 503 + `Retry-After` | Upstream 429 (after SDK retries) |
| `provider_timeout` / `provider_connection` / `provider_error` | 504 / 502 / 502 | Upstream failures |
| `empty_completion` | 502 | Model returned nothing |
| `retrieval_error` | 500 | Vector search failed |
| `no_relevant_context` | 200 | Nothing above the similarity floor; LLM not called |
| `insufficient_context` | 200 | Model said the sources don't answer it |
| `invalid_citation` / `uncited_answer` | 200 | Answer returned but marked as not grounded |

### Cost accounting

`rag/pricing.py` holds USD-per-1M-token prices for common models. You can override or extend them at runtime with `MODEL_PRICING_JSON`. Costs are computed with `Decimal`. A model with no configured price is costed at $0 but flagged `cost_known=false`, and the dashboard counts those queries, so missing prices can't silently hide spend. **Check the defaults against current provider pricing.**

---

## Security

- **Secrets come only from the environment** (`.env` locally, git-ignored, with `.env.example` committed). Django refuses to start without `DJANGO_SECRET_KEY` unless `DEBUG` is on.
- **API key stays server-side.** The browser calls the Next.js proxy, which adds `X-API-Key` from `BACKEND_API_KEY`. The key is never in client JS. Django compares it in constant time.
- **Parameterized queries everywhere.** The ORM handles CRUD and filters. The raw pgvector search binds the vector, status, document ids and limit as parameters. Only table names, which come from model metadata, are interpolated. A test confirms an injection string in `?search=` is inert.
- **Input validation:** serializer-level bounds on every field; uploads are checked by size (declared and actual bytes), extension, MIME and extension agreement, PDF magic bytes, binary sniffing, page count and extracted length.
- **Prompt-injection hygiene:** source text is escaped and explicitly labelled as untrusted data in the system prompt.
- **Public-demo guardrails** (`DEMO_*` settings): a daily model-spend cap (an atomic per-day ledger that deleting documents can't reset), a cap on visitor uploads, automatic deletion of old uploads, and pinned sample documents that can't be deleted. Rate limits are keyed on the real visitor IP, which the proxy forwards and Django trusts only alongside the API key.
- **Limits:** DRF scoped throttles (`query` 30/min, `upload` 10/min by default), JSON-only renderer in production, security headers on both tiers, containers run as non-root, and DB and API ports bind to localhost in Compose.

---

## Project structure

```
backend/
  config/            settings (env-driven), urls, wsgi/asgi, test settings
  core/              env helpers, JSON logging, request-id middleware, API-key permission, error handler
  rag/               framework-free core: chunking, tokens, prompts, citations, pricing, extraction,
                     providers/ (openai, anthropic, local)
  knowledge/         Django app: models, pgvector field + migration, vector store, ingestion,
                     query pipeline, metrics, serializers, views, tests
  tests/unit/        tests for the rag/ core (no Django needed)
frontend/
  src/app/           layout, assistant page, metrics page, /api/backend proxy route
  src/components/    Workspace, DocumentPanel, AskPanel, AnswerCard, MetricsDashboard, StatusBadge
  src/lib/           typed API client, response types, formatters
backend/seed_data/  sample documents (indexed + pinned by `manage.py seed_demo`)
docker-compose.yml   pgvector Postgres + backend + frontend
```

## Possible extensions

- Async ingestion (Celery or RQ) for large PDFs, with status polling. The `processing` state already exists.
- Hybrid search: add Postgres full-text `ts_rank` and fuse it with vector scores (reciprocal rank fusion).
- Re-ranking retrieved chunks with a cross-encoder before generation.
- Streaming answers (SSE) with time-to-first-token as an extra latency metric.
- Exporting logs to OpenTelemetry, Datadog or Loki. They are already one JSON object per line.
