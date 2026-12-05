import type {
  ApiErrorBody,
  AppConfig,
  DocumentItem,
  Metrics,
  Paginated,
  QueryLogItem,
  QueryRequest,
  QueryResponse,
} from "./types";

const BASE = "/api/backend";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly requestId: string | null,
    public readonly details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isErrorBody(value: unknown): value is ApiErrorBody {
  return (
    typeof value === "object" &&
    value !== null &&
    "error" in value &&
    typeof (value as ApiErrorBody).error?.code === "string"
  );
}

/** Flatten DRF validation details into one readable line. */
function describeDetails(details: unknown): string | null {
  if (!details || typeof details !== "object") return null;
  const parts: string[] = [];
  for (const [field, msgs] of Object.entries(details as Record<string, unknown>)) {
    const text = Array.isArray(msgs) ? msgs.join(" ") : String(msgs);
    parts.push(field === "non_field_errors" ? text : `${field}: ${text}`);
  }
  return parts.length ? parts.join(" · ") : null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}/${path}`, { cache: "no-store", ...init });
  } catch {
    throw new ApiError(0, "network_error", "Network error: could not reach the server.", null);
  }
  if (res.status === 204) return undefined as T;

  const body: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const requestId = res.headers.get("x-request-id");
    if (isErrorBody(body)) {
      const extra = body.error.code === "validation_error" ? describeDetails(body.error.details) : null;
      throw new ApiError(
        res.status,
        body.error.code,
        extra ?? body.error.message,
        body.error.request_id ?? requestId,
        body.error.details,
      );
    }
    throw new ApiError(res.status, "http_error", `Request failed (${res.status}).`, requestId);
  }
  return body as T;
}

const json = (payload: unknown): RequestInit => ({
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify(payload),
});

export const api = {
  config: () => request<AppConfig>("config"),

  listDocuments: (search = "") => {
    const params = new URLSearchParams({ limit: "100" });
    if (search) params.set("search", search);
    return request<Paginated<DocumentItem>>(`documents?${params}`);
  },

  uploadFile: (file: File, title?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (title) form.append("title", title);
    return request<DocumentItem>("documents", { method: "POST", body: form });
  },

  createTextDocument: (title: string, text: string) =>
    request<DocumentItem>("documents", json({ title, text })),

  deleteDocument: (id: string) =>
    request<void>(`documents/${encodeURIComponent(id)}`, { method: "DELETE" }),

  ask: (payload: QueryRequest) => request<QueryResponse>("query", json(payload)),

  metrics: (hours: number) => request<Metrics>(`metrics?hours=${hours}`),

  queryLogs: (limit = 25) => request<Paginated<QueryLogItem>>(`query-logs?limit=${limit}`),
};
