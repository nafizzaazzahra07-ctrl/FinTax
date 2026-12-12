import { formatStepValue } from "./format";

export type LogLevel = "info" | "warn" | "error";

export interface LogEntry {
  id: string;
  time: string | null;
  clock: string | null;
  tag: string | null;
  tool: string;
  message: string;
  level: LogLevel;
}

let counter = 0;

export function nextId(): string {
  counter += 1;
  return `${Date.now().toString(36)}-${counter}`;
}

function extractClock(time: string | null): string | null {
  if (!time) return null;
  const match = time.match(/T(\d{2}:\d{2}:\d{2})/);
  return match ? match[1] : null;
}

/**
 * Parses engine log lines such as:
 *   [2026-12-12T13:17:14+00:00] [ID] get_wallet_and_tax_status: Status ledger dibaca...
 * into a structured entry. Lines without a timestamp/tag are passed through.
 */
export function parseLogLine(tool: string, raw: string): LogEntry {
  let rest = raw.trim();
  let time: string | null = null;
  let tag: string | null = null;

  const timeMatch = rest.match(/^\[([^\]]+)\]\s*/);
  if (timeMatch && /^\d{4}-\d{2}-\d{2}T/.test(timeMatch[1])) {
    time = timeMatch[1];
    rest = rest.slice(timeMatch[0].length);
  }

  const tagMatch = rest.match(/^\[([^\]]+)\]\s*/);
  if (tagMatch) {
    tag = tagMatch[1];
    rest = rest.slice(tagMatch[0].length);
  }

  return {
    id: nextId(),
    time,
    clock: extractClock(time),
    tag,
    tool,
    message: rest.trim() || raw.trim(),
    level: "info",
  };
}

/**
 * Extracts the audit trail from any tool response: the engine's `activity_log`
 * when present, otherwise the `steps` array (used by the tax calculator).
 */
export function entriesFromResponse(tool: string, result: unknown): LogEntry[] {
  const data = (result ?? {}) as Record<string, unknown>;

  const logLines = Array.isArray(data.activity_log)
    ? (data.activity_log as unknown[])
    : [];
  if (logLines.length) {
    return logLines.map((line) => parseLogLine(tool, String(line)));
  }

  const steps = Array.isArray(data.steps)
    ? (data.steps as Array<Record<string, unknown>>)
    : [];
  return steps.map((step) => ({
    id: nextId(),
    time: null,
    clock: null,
    tag: null,
    tool,
    message: `${String(step.step)}${
      step.formula ? ` — ${String(step.formula)}` : ""
    } = ${formatStepValue(step.value)}`,
    level: "info" as const,
  }));
}

function makeEntry(
  tool: string,
  tag: string | null,
  message: string,
  level: LogLevel,
): LogEntry {
  const now = new Date().toISOString();
  return {
    id: nextId(),
    time: now,
    clock: extractClock(now),
    tag,
    tool,
    message,
    level,
  };
}

/** A locally generated failure line — used when a request never reaches the engine. */
export function errorEntry(
  tool: string,
  tag: string | null,
  message: string,
): LogEntry {
  return makeEntry(tool, tag, message, "error");
}

/** A locally generated note, e.g. the outcome of a connectivity probe. */
export function infoEntry(
  tool: string,
  tag: string | null,
  message: string,
): LogEntry {
  return makeEntry(tool, tag, message, "info");
}

/** A recoverable problem — a retried attempt, a temporary failure. */
export function warnEntry(
  tool: string,
  tag: string | null,
  message: string,
): LogEntry {
  return makeEntry(tool, tag, message, "warn");
}
