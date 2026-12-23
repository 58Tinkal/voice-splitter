import { formatPaise, formatSignedPaise } from "../lib/money";
import type { MyBalances } from "../types";
import { RefreshIcon } from "./Icons";

interface NetAcrossGroupsProps {
  summary: MyBalances | null;
  loading: boolean;
  onRefresh: () => void;
}

export function NetAcrossGroups({ summary, loading, onRefresh }: NetAcrossGroupsProps) {
  if (!summary) {
    return null;
  }
  const pairSuggestions = summary.pairwise_suggestions.slice(0, 3);

  return (
    <section className="rounded-3xl border border-white/70 bg-white/65 p-4 shadow-soft backdrop-blur-sm sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="eyebrow">Across all groups</p>
          <p
            className={`mt-1 text-2xl font-bold tracking-tight tabular-nums ${
              summary.net_paise > 0
                ? "text-sea-700"
                : summary.net_paise < 0
                  ? "text-rose-700"
                  : "text-ink/60"
            }`}
          >
            {formatSignedPaise(summary.net_paise)}
          </p>
          <p className="mt-0.5 text-xs text-ink/50">
            {summary.net_paise > 0
              ? "Net you should receive"
              : summary.net_paise < 0
                ? "Net you should pay"
                : "All square across groups"}
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl border border-ink/10 bg-white/75 text-ink/55 transition hover:border-sea-500/30 hover:text-sea-700 disabled:cursor-not-allowed disabled:opacity-60"
          aria-label="Refresh cross-group balances"
          title="Refresh"
        >
          <RefreshIcon className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
        </button>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2 text-center">
        <div className="rounded-2xl bg-sea-50/80 px-3 py-2">
          <p className="text-[10px] font-bold uppercase tracking-wide text-sea-700/70">
            To receive
          </p>
          <p className="text-sm font-bold tabular-nums text-sea-800">
            {formatPaise(summary.total_owed_to_me_paise)}
          </p>
        </div>
        <div className="rounded-2xl bg-rose-50/80 px-3 py-2">
          <p className="text-[10px] font-bold uppercase tracking-wide text-rose-700/70">
            To pay
          </p>
          <p className="text-sm font-bold tabular-nums text-rose-800">
            {formatPaise(summary.total_i_owe_paise)}
          </p>
        </div>
      </div>

      {pairSuggestions.length > 0 ? (
        <div className="mt-3">
          <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink/40">
            Netted across groups
          </p>
          <ul className="mt-1.5 space-y-1">
            {pairSuggestions.map((row) => (
              <li
                key={row.user_id}
                className="flex items-center justify-between gap-2 rounded-xl bg-paper/70 px-2.5 py-1.5 text-xs"
              >
                <span className="truncate font-semibold text-ink/75">{row.name}</span>
                <span
                  className={`shrink-0 font-bold tabular-nums ${
                    row.net_paise > 0 ? "text-sea-700" : "text-rose-700"
                  }`}
                >
                  {row.net_paise > 0
                    ? `owes you ${formatPaise(row.net_paise)}`
                    : `you owe ${formatPaise(-row.net_paise)}`}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {summary.groups.some((row) => row.net_paise !== 0) ? (
        <p className="mt-2.5 truncate text-[11px] text-ink/40">
          {summary.groups.filter((row) => row.net_paise !== 0).length} group
          {summary.groups.filter((row) => row.net_paise !== 0).length === 1 ? "" : "s"} with
          an open balance
        </p>
      ) : null}
    </section>
  );
}
