import { LedgerProvider, useLedger } from "./state/LedgerContext";
import { ENGINE_ORIGIN } from "./lib/api";
import { Header } from "./components/Header";
import { KpiSection } from "./components/KpiSection";
import { ExecutionPanel } from "./components/ExecutionPanel";
import { AuditLogPanel } from "./components/AuditLogPanel";

function Footer() {
  const { status, health, connection } = useLedger();
  let host = ENGINE_ORIGIN;
  try {
    host = new URL(ENGINE_ORIGIN).host;
  } catch {
    /* keep raw value */
  }

  const tools = health?.tools.length ?? 0;

  return (
    <footer className="mt-10 border-t border-border/50 px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto flex w-full max-w-[1520px] flex-col gap-2 text-[11px] text-muted-foreground">
        <p>
          {status?.disclaimer ??
            "Estimate only, not tax advice. Verify every figure with a licensed professional."}
        </p>
        <p className="font-mono text-muted-foreground/60">
          Engine · {host}
          {import.meta.env.DEV ? " · same-origin /engine proxy" : ""}
          {tools ? ` · ${tools} tools` : ""}
          {connection === "offline" ? " · unreachable" : ""}
          {connection === "degraded" ? " · health ok, ledger tool failing" : ""}
        </p>
      </div>
    </footer>
  );
}

function Shell() {
  return (
    <div className="app-shell-bg min-h-screen">
      <div className="relative z-10">
        <Header />
        <main className="mx-auto w-full max-w-[1520px] px-4 pb-10 pt-6 sm:px-6 lg:px-8">
          <KpiSection />
          <div className="mt-6 grid gap-6 xl:grid-cols-12">
            <div className="xl:col-span-8 2xl:col-span-9">
              <ExecutionPanel />
            </div>
            <div className="xl:col-span-4 2xl:col-span-3">
              <AuditLogPanel />
            </div>
          </div>
        </main>
        <Footer />
      </div>
    </div>
  );
}

export default function App() {
  return (
    <LedgerProvider>
      <Shell />
    </LedgerProvider>
  );
}
