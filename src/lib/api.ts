/**
 * Live connection to the Python FastAPI execution engine.
 *
 * Connectivity is probed with `GET /health`; every tool is invoked with
 * `POST /api/tools/{tool_name}` and a `{ args }` JSON body. Every request the
 * dashboard makes carries the engine's shared-secret `X-API-Key` header
 * alongside `Content-Type: application/json`.
 */

export const ENGINE_ORIGIN =
  "https://8000-d-764e6634516f6c7864394c5a.proxy.boxlite.ai";

/**
 * Why development goes through the Vite dev-server proxy
 * ------------------------------------------------------
 * The engine answers every request carrying an `Origin` header with TWO
 * `Access-Control-Allow-Origin` headers:
 *
 *     Access-Control-Allow-Origin: http://localhost:5173
 *     Access-Control-Allow-Origin: *
 *
 * The Fetch standard permits exactly one, so the browser rejects the response
 * ("The 'Access-Control-Allow-Origin' header contains multiple values
 *  'http://localhost:5173, *', but only one is allowed") and the call fails with
 * `TypeError: Failed to fetch`. This is a server-side misconfiguration (two
 * CORS middlewares are stacked on the FastAPI app).
 *
 * Sending requests to `/engine` instead keeps them same-origin from the
 * browser's point of view — no CORS check runs at all — and the Vite dev server
 * performs the server-to-server hop, where CORS never applies. This matters
 * more now that a custom `X-API-Key` header is sent: a custom header would
 * otherwise force a preflight `OPTIONS` request, which the same-origin proxy
 * also removes from the picture.
 *
 * A production build has no dev-server proxy to lean on, so the engine itself
 * must be fixed to emit a single `Access-Control-Allow-Origin` header (or the
 * static build must be served behind a same-origin proxy for the API).
 */
export const PROXY_PATH = "/engine";

export const BASE_URL = import.meta.env.DEV ? PROXY_PATH : ENGINE_ORIGIN;

export const HEALTH_PATH = "/health";

/**
 * Shared secret the execution engine requires on every request.
 *
 * This dashboard is a static SPA, so this value ships inside the client bundle
 * and is readable by anyone who opens devtools. It is intentionally a
 * non-privileged token that only unlocks the deterministic tool endpoints —
 * never reuse it for anything that moves money or exposes personal data. If the
 * engine ever needs a privileged key, the browser must call a same-origin
 * function that holds the secret server-side instead.
 */
export const API_KEY_HEADER = "X-API-Key";
export const API_KEY = "fintax-secret-key-2026";

/** Headers attached to every call, GET and POST alike. */
export const REQUEST_HEADERS: Record<string, string> = {
  "Content-Type": "application/json",
  [API_KEY_HEADER]: API_KEY,
};

/** Everything we know about a single HTTP round-trip, for the audit log. */
export interface RequestTrace {
  method: "GET" | "POST";
  url: string;
  requestBody?: string;
  status?: number;
  statusText?: string;
  durationMs: number;
  responseSnippet?: string;
  /** 1-based index of this try when the call is retried. */
  attempt?: number;
  /** The raw `fetch` rejection, e.g. `TypeError: Failed to fetch`. */
  transportError?: string;
}

const CORS_NOTE =
  "CORS/network: the engine returns two Access-Control-Allow-Origin headers and browsers accept only one.";

export class ToolError extends Error {
  readonly trace: RequestTrace;

  constructor(message: string, trace: RequestTrace) {
    super(message);
    this.name = "ToolError";
    this.trace = trace;
  }
}

/** The exact error text a browser produces, e.g. `TypeError: Failed to fetch`. */
function describeError(err: unknown): string {
  if (err instanceof Error) {
    return err.message ? `${err.name}: ${err.message}` : err.name;
  }
  return String(err);
}

/** Human-readable cause of a failed try, for retry notices. */
function traceReason(trace: RequestTrace): string {
  if (trace.transportError) return `${trace.transportError} (no response)`;
  const status = trace.status ? `HTTP ${trace.status}` : "no HTTP status";
  return `${status} ${trace.statusText ?? ""}`.trim();
}

export function traceToLogMessage(trace: RequestTrace): string {
  const attemptNote =
    trace.attempt && trace.attempt > 1 ? ` (attempt ${trace.attempt})` : "";
  const lines = [`${trace.method} ${trace.url}${attemptNote}`];
  if (trace.requestBody) lines.push(`body: ${trace.requestBody}`);

  if (trace.transportError) {
    lines.push(
      `no response — ${trace.transportError} (after ${trace.durationMs} ms)`,
      CORS_NOTE,
    );
  } else {
    lines.push(
      `→ HTTP ${trace.status} ${trace.statusText ?? ""}`.trim() +
        ` (${trace.durationMs} ms)`,
    );
    if (trace.responseSnippet) lines.push(`response: ${trace.responseSnippet}`);
  }
  return lines.join("\n");
}

/** Full, human-readable explanation of a failed call — used by the audit log. */
export function errorLogMessage(err: unknown): string {
  if (err instanceof ToolError) return traceToLogMessage(err.trace);
  return describeError(err);
}

function detailToMessage(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((item) => {
      if (item && typeof item === "object" && "msg" in item) {
        return String((item as { msg: unknown }).msg);
      }
      return String(item);
    });
    if (parts.length) return parts.join("; ");
  }
  return `The execution engine rejected the request (HTTP ${status}).`;
}

/* ------------------------------------------------------------------ *
 * Retries
 * ------------------------------------------------------------------ */

/** Details of one failed try, handed to `RetryOptions.onRetry`. */
export interface RetryAttemptInfo {
  /** 1-based index of the try that just failed. */
  failedAttempt: number;
  /** How many tries are allowed in total. */
  totalAttempts: number;
  /** Milliseconds to wait before the next try. */
  delayMs: number;
  /** The failure that triggered the retry. */
  trace: RequestTrace;
  /** The thrown error, either a `ToolError` or a transport failure. */
  error: unknown;
  /** One-line summary suitable for a log line. */
  reason: string;
}

export interface RetryOptions {
  /** Total tries, including the first. Defaults to 1 (no retries). */
  attempts?: number;
  /** First backoff delay; doubles each try. */
  baseDelayMs?: number;
  /** Called right before each retry so the UI can log the attempt. */
  onRetry?: (info: RetryAttemptInfo) => void;
  /** Decide per failure whether to try again. */
  shouldRetry?: (trace: RequestTrace) => boolean;
}

export const DEFAULT_RETRY_ATTEMPTS = 3;
export const DEFAULT_RETRY_BASE_DELAY_MS = 500;

/**
 * A dropped connection is always worth another try. On the HTTP side only
 * genuinely transient statuses qualify — 429 and 5xx. A 4xx (bad key, bad args)
 * will fail identically every time, so retrying it just delays the error.
 */
export function isRetryableFailure(trace: RequestTrace): boolean {
  if (trace.transportError) return true;
  const status = trace.status ?? 0;
  return status === 429 || status >= 500;
}

/** Backoff presets used by the dashboard. */
export const RETRY_BACKOFF: RetryOptions = {
  attempts: DEFAULT_RETRY_ATTEMPTS,
  baseDelayMs: DEFAULT_RETRY_BASE_DELAY_MS,
};

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

/** A single HTTP round-trip. Throws `ToolError` on any failure. */
async function performRequest<T>(
  method: "GET" | "POST",
  url: string,
  body: Record<string, unknown> | undefined,
  attempt: number,
): Promise<T> {
  const started = performance.now();
  const trace: RequestTrace = {
    method,
    url,
    requestBody: body ? JSON.stringify(body) : undefined,
    durationMs: 0,
    attempt,
  };

  const init: RequestInit = {
    method,
    headers: REQUEST_HEADERS,
    ...(body ? { body: JSON.stringify(body) } : {}),
  };

  let res: Response | undefined;
  let text = "";

  try {
    res = await fetch(url, init);
    trace.status = res.status;
    trace.statusText = res.statusText;
    text = await res.text();
  } catch (err) {
    trace.durationMs = Math.round(performance.now() - started);
    trace.transportError = describeError(err);
    throw new ToolError(
      res
        ? `The engine replied but the body could not be read: ${describeError(err)}`
        : `Could not reach the engine — ${describeError(err)} (${method} ${url})`,
      trace,
    );
  }

  if (!res) {
    throw new ToolError(`Could not reach the engine (${method} ${url}).`, trace);
  }

  trace.durationMs = Math.round(performance.now() - started);
  trace.responseSnippet = text.slice(0, 400);

  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!res.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? (data as { detail: unknown }).detail
        : null;
    throw new ToolError(detailToMessage(detail, res.status), trace);
  }

  if (data && typeof data === "object" && "result" in data) {
    return (data as { result: T }).result;
  }
  return data as T;
}

/**
 * `performRequest` plus optional exponential-backoff retries. Retries are opt-in
 * per call site so that a write-like tool is never fired twice by accident.
 */
async function request<T>(
  method: "GET" | "POST",
  url: string,
  body?: Record<string, unknown>,
  retry?: RetryOptions,
): Promise<T> {
  const totalAttempts = Math.max(1, Math.floor(retry?.attempts ?? 1));
  const baseDelayMs = retry?.baseDelayMs ?? DEFAULT_RETRY_BASE_DELAY_MS;
  const shouldRetry = retry?.shouldRetry ?? isRetryableFailure;

  let lastError: unknown;

  for (let attempt = 1; attempt <= totalAttempts; attempt += 1) {
    try {
      return await performRequest<T>(method, url, body, attempt);
    } catch (err) {
      lastError = err;
      const trace = err instanceof ToolError ? err.trace : undefined;
      const isLast = attempt >= totalAttempts;
      if (isLast || !trace || !shouldRetry(trace)) break;

      const delayMs = baseDelayMs * 2 ** (attempt - 1);
      const info: RetryAttemptInfo = {
        failedAttempt: attempt,
        totalAttempts,
        delayMs,
        trace,
        error: err,
        reason: traceReason(trace),
      };
      retry?.onRetry?.(info);
      await sleep(delayMs);
    }
  }

  throw lastError;
}

export interface HealthResult {
  status: string;
  tools?: string[];
}

/** `GET /health` — the cheapest way to confirm the engine is reachable. */
export async function checkHealth(): Promise<HealthResult> {
  return request<HealthResult>("GET", `${BASE_URL}${HEALTH_PATH}`);
}

/**
 * Calls a deterministic tool. The body is always `{ args }`.
 * The engine wraps every successful payload in a `{ tool, result }` envelope —
 * this unwraps it and returns `result` directly.
 *
 * Pass `retry` to have transient failures (dropped connection, 429, 5xx) tried
 * again with exponential backoff.
 */
export async function callTool<T>(
  toolName: string,
  args: Record<string, unknown>,
  retry?: RetryOptions,
): Promise<T> {
  return request<T>(
    "POST",
    `${BASE_URL}/api/tools/${encodeURIComponent(toolName)}`,
    { args },
    retry,
  );
}
