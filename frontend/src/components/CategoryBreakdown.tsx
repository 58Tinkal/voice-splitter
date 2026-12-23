import { formatPaise } from "../lib/money";
import type { CategoryTotal } from "../types";

interface CategoryBreakdownProps {
  totals: CategoryTotal[];
}

const BAR_COLORS: Record<string, string> = {
  "Food & Dining": "bg-amber-400",
  "Travel & Cab": "bg-sky-400",
  "Rent & Utilities": "bg-violet-400",
  Groceries: "bg-emerald-400",
  Entertainment: "bg-rose-400",
  Shopping: "bg-fuchsia-400",
  Other: "bg-ink/30",
};

export function CategoryBreakdown({ totals }: CategoryBreakdownProps) {
  if (totals.length === 0) {
    return null;
  }
  const max = Math.max(...totals.map((row) => row.total_paise), 1);
  const total = totals.reduce((sum, row) => sum + row.total_paise, 0);

  return (
    <div>
      <div className="mb-2.5 flex items-baseline justify-between gap-2">
        <h3 className="text-xs font-bold uppercase tracking-[0.14em] text-ink/45">
          Spend by category
        </h3>
        <span className="text-xs font-semibold tabular-nums text-ink/50">
          {formatPaise(total)}
        </span>
      </div>
      <ul className="space-y-2.5">
        {totals.map((row) => (
          <li key={row.category}>
            <div className="flex items-center justify-between gap-2 text-sm">
              <span className="truncate font-semibold text-ink/75">{row.category}</span>
              <span className="shrink-0 font-bold tabular-nums text-ink">
                {formatPaise(row.total_paise)}
              </span>
            </div>
            <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-paper-deep/60">
              <div
                className={`h-full rounded-full ${BAR_COLORS[row.category] ?? "bg-ink/30"}`}
                style={{ width: `${Math.round((row.total_paise / max) * 100)}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
