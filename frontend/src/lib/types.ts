export type DocumentStatus = "processing" | "ready" | "failed";

export interface DocumentItem {
  id: string;
  title: string;
  source_type: "upload" | "text";
  filename: string;
  content_type: string;
  size_bytes: number;
  pinned: boolean;
  status: DocumentStatus;
  error_code: string;
  char_count: number;
  chunk_count: number;
  token_count: number;
  embedding_model: string;
  embedding_tokens: number;
  embedding_cost_usd: string;
  ingest_latency_ms: number;
  created_at: string;
  updated_at: string;
}

export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface AppConfig {
  embedding_provider: string;
  embedding_ready: boolean;
  default_llm_provider: string;
  llm_providers: { name: string; configured: boolean }[];
  default_top_k: number;
  max_top_k: number;
  max_question_chars: number;
  max_upload_bytes: number;
  chunk_size_tokens: number;
  chunk_overlap_tokens: number;
  min_similarity: number;
  demo: {
    demo_mode: boolean;
    uploads_enabled: boolean;
    max_documents: number | null;
    visitor_doc_ttl_hours: number | null;
    daily_budget_usd: string | null;
    budget_exhausted: boolean;
  };
}

export interface Source {
  number: number;
  document_id: string;
  document_title: string;
  chunk_id: number;
  chunk_ordinal: number;
  start_char: number;
  end_char: number;
  score: number;
  content: string;
  cited: boolean;
}

export type QueryStatus = "answered" | "no_context" | "insufficient" | "degraded" | "error";

export interface QueryResponse {
  query_id: string | null;
  request_id: string;
  answer: string;
  status: QueryStatus;
  grounded: boolean;
  failure_mode: string | null;
  sources: Source[];
  usage: {
    provider: string;
    chat_model: string;
    embedding_model: string;
    embedding_tokens: number;
    prompt_tokens: number;
    completion_tokens: number;
    cost_usd: string;
    cost_known: boolean;
  };
  latency_ms: { total: number; embed?: number; retrieve?: number; generate?: number };
}

export interface QueryRequest {
  question: string;
  top_k?: number;
  document_ids?: string[];
  provider?: string;
}

export interface Metrics {
  window_hours: number;
  queries: {
    total: number;
    errors: number;
    error_rate: number;
    grounded_rate: number;
    by_status: Partial<Record<QueryStatus, number>>;
    by_failure_mode: { failure_mode: string; count: number }[];
    avg_top_score: number | null;
  };
  latency_ms: {
    avg: number | null;
    p50: number | null;
    p95: number | null;
    p99: number | null;
    stages_avg: { embed: number | null; retrieve: number | null; generate: number | null };
  };
  tokens: { prompt: number; completion: number; embedding: number };
  cost_usd: { total: string; avg_per_query: string; queries_with_unknown_price: number };
  by_model: {
    provider: string;
    chat_model: string;
    queries: number;
    errors: number;
    cost_usd: string;
    avg_latency_ms: number | null;
    prompt_tokens: number;
    completion_tokens: number;
  }[];
  timeseries: { bucket: string; queries: number; errors: number; avg_latency_ms: number | null; cost_usd: string }[];
  corpus: {
    documents: number;
    ready: number;
    failed: number;
    chunks: number;
    ingest_embedding_tokens: number;
    ingest_cost_usd: string;
  };
}

export interface QueryLogItem {
  id: string;
  request_id: string;
  created_at: string;
  question_chars: number;
  question_text: string;
  llm_provider: string;
  chat_model: string;
  embedding_model: string;
  top_k: number;
  retrieved_count: number;
  top_score: number | null;
  latency_ms: number;
  embed_ms: number;
  retrieve_ms: number;
  generate_ms: number;
  embedding_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
  cost_known: boolean;
  status: QueryStatus;
  failure_mode: string;
  error_detail: string;
  citation_count: number;
  invalid_citation_count: number;
}

export interface ApiErrorBody {
  error: { code: string; message: string; request_id?: string | null; details?: unknown };
}
