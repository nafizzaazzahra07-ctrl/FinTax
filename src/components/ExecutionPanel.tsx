import { useRef, useState, type KeyboardEvent } from "react";
import { ArrowDownUp, Calculator, ShieldCheck } from "lucide-react";
import { cx } from "../lib/cx";
import { Panel } from "./ui/Panel";
import { IncomeAllocationTab } from "./tabs/IncomeAllocationTab";
import { ExpenseGuardrailTab } from "./tabs/ExpenseGuardrailTab";
import { TaxEstimatorTab } from "./tabs/TaxEstimatorTab";

const TABS = [
  { id: "income", label: "Income Allocation", icon: ArrowDownUp },
  { id: "expense", label: "Expense Guardrail", icon: ShieldCheck },
  { id: "tax", label: "Global Tax Estimator", icon: Calculator },
] as const;

type TabId = (typeof TABS)[number]["id"];

export function ExecutionPanel() {
  const [active, setActive] = useState<TabId>("income");
  const tabRefs = useRef<Record<TabId, HTMLButtonElement | null>>({
    income: null,
    expense: null,
    tax: null,
  });

  const focusTab = (id: TabId) => {
    setActive(id);
    tabRefs.current[id]?.focus();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") nextIndex = (index + 1) % TABS.length;
    else if (event.key === "ArrowLeft")
      nextIndex = (index - 1 + TABS.length) % TABS.length;
    else if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = TABS.length - 1;

    if (nextIndex === null) return;
    event.preventDefault();
    focusTab(TABS[nextIndex].id);
  };

  return (
    <Panel className="overflow-hidden">
      <div
        role="tablist"
        aria-label="Execution tools"
        className="flex flex-wrap gap-1 border-b border-border/60 bg-surface-2/40 p-2"
      >
        {TABS.map((tab, index) => {
          const selected = active === tab.id;
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              ref={(el) => {
                tabRefs.current[tab.id] = el;
              }}
              type="button"
              role="tab"
              id={`tab-${tab.id}`}
              aria-selected={selected}
              aria-controls={`panel-${tab.id}`}
              tabIndex={selected ? 0 : -1}
              onClick={() => setActive(tab.id)}
              onKeyDown={(event) => handleKeyDown(event, index)}
              className={cx(
                "flex cursor-pointer items-center gap-2 rounded-md px-3.5 py-2 text-xs font-semibold transition-colors duration-150",
                selected
                  ? "bg-accent/12 text-accent ring-1 ring-inset ring-accent/30"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              {tab.label}
            </button>
          );
        })}
      </div>

      <div
        id="panel-income"
        role="tabpanel"
        aria-labelledby="tab-income"
        hidden={active !== "income"}
        className="p-5"
      >
        <IncomeAllocationTab />
      </div>
      <div
        id="panel-expense"
        role="tabpanel"
        aria-labelledby="tab-expense"
        hidden={active !== "expense"}
        className="p-5"
      >
        <ExpenseGuardrailTab />
      </div>
      <div
        id="panel-tax"
        role="tabpanel"
        aria-labelledby="tab-tax"
        hidden={active !== "tax"}
        className="p-5"
      >
        <TaxEstimatorTab />
      </div>
    </Panel>
  );
}
