/**
 * Server-side proxy to the Django API.
 *
 * The browser only ever talks to this Next.js origin. This handler forwards
 * to BACKEND_URL and attaches BACKEND_API_KEY from the server environment, so
 * the key never ships in client JavaScript. Only known API prefixes are
 * forwarded, and only a small allowlist of headers passes in either direction.
 */
import { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
// Room for a free-tier backend cold start (~1 min) plus LLM generation.
export const maxDuration = 120;

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
const BACKEND_API_KEY = process.env.BACKEND_API_KEY ?? "";
const TIMEOUT_MS = Number(process.env.BACKEND_TIMEOUT_MS ?? 110_000);

const ALLOWED_PATH = /^(ping|health|config|documents|query|query-logs|metrics)(\/[A-Za-z0-9-]+)*\/?$/;
const VALID_REQUEST_ID = /^[A-Za-z0-9-]{8,64}$/;
const FORWARD_RESPONSE_HEADERS = ["content-type", "x-request-id", "retry-after"];

function errorResponse(status: number, code: string, message: string, requestId: string) {
  return Response.json({ error: { code, message, request_id: requestId } }, { status });
}

async function proxy(req: NextRequest): Promise<Response> {
  const incomingId = req.headers.get("x-request-id") ?? "";
  const requestId = VALID_REQUEST_ID.test(incomingId) ? incomingId : crypto.randomUUID();

  const path = req.nextUrl.pathname.replace(/^\/api\/backend\/?/, "");
  if (!ALLOWED_PATH.test(path)) {
    return errorResponse(404, "not_found", "Not found.", requestId);
  }

  const target = new URL(`/api/${path.endsWith("/") ? path : `${path}/`}`, BACKEND_URL);
  target.search = req.nextUrl.search;

  const headers = new Headers({ accept: "application/json", "x-request-id": requestId });
  const contentType = req.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  if (BACKEND_API_KEY) headers.set("x-api-key", BACKEND_API_KEY);
  // Real visitor IP for per-visitor rate limiting (Django trusts it only
  // alongside the API key). Vercel and most proxies set x-forwarded-for.
  const clientIp = (req.headers.get("x-forwarded-for") ?? req.headers.get("x-real-ip") ?? "")
    .split(",")[0]
    ?.trim();
  if (clientIp && /^[0-9a-fA-F:.]{3,45}$/.test(clientIp)) headers.set("x-client-ip", clientIp);

  const init: RequestInit = {
    method: req.method,
    headers,
    cache: "no-store",
    signal: AbortSignal.timeout(TIMEOUT_MS),
  };
  if (req.method !== "GET" && req.method !== "HEAD") {
    init.body = await req.arrayBuffer();
  }

  try {
    const upstream = await fetch(target, init);
    const responseHeaders = new Headers();
    for (const name of FORWARD_RESPONSE_HEADERS) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    const body = upstream.status === 204 ? null : await upstream.arrayBuffer();
    return new Response(body, { status: upstream.status, headers: responseHeaders });
  } catch (err) {
    const timedOut = err instanceof DOMException && err.name === "TimeoutError";
    console.error(
      JSON.stringify({
        event: "proxy.upstream_error",
        request_id: requestId,
        path,
        timed_out: timedOut,
        error: err instanceof Error ? err.message : String(err),
      }),
    );
    return timedOut
      ? errorResponse(504, "backend_timeout", "The API server took too long to respond.", requestId)
      : errorResponse(502, "backend_unreachable", "The API server is unreachable.", requestId);
  }
}

export { proxy as GET, proxy as POST, proxy as DELETE };
