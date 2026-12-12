import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  BASE_URL,
  DEFAULT_RETRY_ATTEMPTS,
  HEALTH_PATH,
  RETRY_BACKOFF,
  callTool,
  checkHealth,
  errorLogMessage,
} from "../lib/api";
import {
  entriesFromResponse,
  errorEntry,
  infoEntry,
  warnEntry,
  type LogEntry,
} from "../lib/log";
import type { CountryCode, WalletStatus } from "../lib/types";

export interface CountryMeta {
  code: CountryCode;
  name: string;
  currency: string;
}

export const COUNTRIES: CountryMeta[] = [
  { code: "ID", name: "Indonesia", currency: "IDR" },
  { code: "US", name: "United States", currency: "USD" },
  { code: "SG", name: "Singapore", currency: "SGD" },
];

export function countryMeta(code: CountryCode): CountryMeta {
  return COUNTRIES.find((c) => c.code === code) ?? COUNTRIES[0];
}

/**
 * Connectivity of the execution engine.
 *
 * - `connecting` — a probe is in flight.
 * - `online`     — `GET /health` answered and the ledger status loaded.
 * - `degraded`   — the engine answered `/health`, but the ledger tool failed
 *                  even after every retry, so balances are unavailable.
 * - `offline`    — the engine could not be reached at all.
 */
export type EngineState = "connecting" | "online" | "degraded" | "offline";

export interface EngineHealth {
  status: string;
  tools: string[];
}

const MAX_LOG = 600;

const HEALTH_URL = `${BASE_URL}${HEALTH_PATH}`;

function messageOf(err: unknown): string {
  if (err instanceof Error && err.message) return err.message;
  return "The execution engine could not be reached.";
}

interface LedgerContextValue {
  country: CountryCode;
  setCountry: (code: CountryCode) => void;
  status: WalletStatus | null;
  loading: boolean;
  error: string | null;
  /** Drives the header status badge. */
  connection: EngineState;
  health: EngineHealth | null;
  log: LogEntry[];
  clearLog: () => void;
  refresh: () => Promise<void>;
  runTool: <T>(tool: string, args: Record<string, unknown>) => Promise<T>;
}

const LedgerContext = createContext<LedgerContextValue | null>(null);

function cap(entries: LogEntry[]): LogEntry[] {
  return entries.length > MAX_LOG ? entries.slice(-MAX_LOG) : entries;
}

export function LedgerProvider({ children }: { children: ReactNode }) {
  const [country, setCountryState] = useState<CountryCode>("ID");
  const [status, setStatus] = useState<WalletStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [connection, setConnection] = useState<EngineState>("connecting");
  const [health, setHealth] = useState<EngineHealth | null>(null);
  const [log, setLog] = useState<LogEntry[]>([]);

  const pushLog = useCallback((entry: LogEntry) => {
    setLog((prev) => cap([...prev, entry]));
  }, []);

  const appendEntries = useCallback((tool: string, result: unknown) => {
    const entries = entriesFromResponse(tool, result);
    if (!entries.length) return;
    setLog((prev) => cap([...prev, ...entries]));
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    setConnection("connecting");

    try {
      // 1 · Connectivity probe. This is what the status badge reports.
      try {
        const probe = await checkHealth();
        const tools = Array.isArray(probe.tools) ? probe.tools : [];
        setHealth({ status: probe.status, tools });
        setConnection("online");
        pushLog(
          infoEntry(
            "GET /health",
            null,
            `GET ${HEALTH_URL} → HTTP 200 · status=${probe.status}${
              tools.length ? ` · ${tools.length} tools exposed` : ""
            }`,
          ),
        );
      } catch (err) {
        setHealth(null);
        setConnection("offline");
        setError(messageOf(err));
        pushLog(errorEntry("GET /health", null, errorLogMessage(err)));
        return;
      }

      // 2 · Ledger status for the selected jurisdiction. Balances are the whole
      //     point of the dashboard, so a transient failure is retried with
      //     exponential backoff before we give up.
      let failedAttempts = 0;
      try {
        const result = await callTool<WalletStatus>(
          "get_wallet_and_tax_status",
          { country_code: country },
          {
            ...RETRY_BACKOFF,
            onRetry: (info) => {
              failedAttempts = info.failedAttempt;
              pushLog(
                warnEntry(
                  "get_wallet_and_tax_status",
                  country,
                  `Attempt ${info.failedAttempt}/${info.totalAttempts} failed — ${info.reason}.\n` +
                    `Retrying in ${info.delayMs} ms…`,
                ),
              );
            },
          },
        );
        setStatus(result);
        setConnection("online");
        if (failedAttempts > 0) {
          pushLog(
            infoEntry(
              "get_wallet_and_tax_status",
              country,
              `Recovered on attempt ${failedAttempts + 1} of ${DEFAULT_RETRY_ATTEMPTS} — ledger balances loaded.`,
            ),
          );
        }
        appendEntries("get_wallet_and_tax_status", result);
      } catch (err) {
        setConnection("degraded");
        setError(messageOf(err));
        pushLog(
          errorEntry(
            "get_wallet_and_tax_status",
            country,
            `${errorLogMessage(err)}\n` +
              `All ${DEFAULT_RETRY_ATTEMPTS} attempts failed — ledger balances are unavailable. Use refresh to try again.`,
          ),
        );
      }
    } finally {
      setLoading(false);
    }
  }, [country, appendEntries, pushLog]);

  const runTool = useCallback(
    async <T,>(tool: string, args: Record<string, unknown>): Promise<T> => {
      try {
        const result = await callTool<T>(tool, args);
        appendEntries(tool, result);
        return result;
      } catch (err) {
        pushLog(errorEntry(tool, country, errorLogMessage(err)));
        throw new Error(messageOf(err));
      }
    },
    [appendEntries, country, pushLog],
  );

  const setCountry = useCallback((code: CountryCode) => {
    setCountryState(code);
  }, []);

  const clearLog = useCallback(() => setLog([]), []);

  const loadedRef = useRef<CountryCode | null>(null);
  useEffect(() => {
    if (loadedRef.current === country) return;
    loadedRef.current = country;
    void refresh();
  }, [country, refresh]);

  const value = useMemo<LedgerContextValue>(
    () => ({
      country,
      setCountry,
      status,
      loading,
      error,
      connection,
      health,
      log,
      clearLog,
      refresh,
      runTool,
    }),
    [
      country,
      setCountry,
      status,
      loading,
      error,
      connection,
      health,
      log,
      clearLog,
      refresh,
      runTool,
    ],
  );

  return (
    <LedgerContext.Provider value={value}>{children}</LedgerContext.Provider>
  );
}

export function useLedger(): LedgerContextValue {
  const ctx = useContext(LedgerContext);
  if (!ctx) throw new Error("useLedger must be used inside <LedgerProvider>.");
  return ctx;
}
