import { formatPaise } from "../lib/money";
import { formatDateTime } from "../lib/format";
import type { VoiceExpenseResponse } from "../types";
import { CheckIcon, ReceiptIcon, XIcon } from "./Icons";

interface LatestSplitCardProps {
  result: VoiceExpenseResponse;
  replayed: boolean;
  onDismiss: () => void;
}

export function LatestSplitCard({ result, replayed, onDismiss }: LatestSplitCardProps) {
  const { expense } = result;

  return (
    <section className="card relative overflow-hidden p-5 sm:p-6 animate-fade-in">
      <div className="pointer-events-none absolute -left-10 -top-12 h-36 w-36 rounded-full bg-sea-300/20 blur-2xl" />
      <div className="relative">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="badge bg-sea-100 text-sea-800">
                <CheckIcon className="h-3 w-3" />
                {replayed ? "Replayed · already saved" : "Latest split"}
              </span>
              <span className="badge bg-paper-deep text-ink/60">v{expense.version}</span>
              {expense.is_correction ? (
                <span className="badge bg-sun-soft text-amber-800">Correction</span>
              ) : null}
            </div>
            <h2 className="mt-2.5 flex items-center gap-2 text-xl font-bold tracking-tight text-ink">
              <ReceiptIcon className="h-5 w-5 shrink-0 text-sea-700" />
              <span className="truncate">{expense.merchant ?? "Shared bill"}</span>
            </h2>
            <p className="mt-1 text-sm text-ink/55">
              {expense.payer_name} paid{" "}
              <span className="font-semibold text-ink">{formatPaise(expense.total_paise)}</span>
              {" "}· {formatDateTime(expense.created_at)}
            </p>
          </div>
          <button
            type="button"
            onClick={onDismiss}
            className="rounded-full p-2 text-ink/40 transition hover:bg-paper hover:text-ink"
            aria-label="Dismiss latest split"
          >
            <XIcon className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-2.5">
          {expense.items.map((item, index) => (
            <div
              key={`${item.name}-${index}`}
              className="rounded-2xl border border-ink/5 bg-white/70 p-3"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-ink">{item.name}</p>
                  <p className="mt-0.5 text-xs text-ink/45">paid by {item.payer_name}</p>
                </div>
                <p className="shrink-0 text-sm font-bold tabular-nums text-ink">
                  {formatPaise(item.amount_paise)}
                </p>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {Object.entries(item.shares).map(([name, sharePaise]) => (
                  <span
                    key={name}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium ${
                      sharePaise === 0
                        ? "border-ink/5 bg-paper/40 text-ink/35"
                        : "border-sea-100 bg-sea-50 text-sea-900"
                    }`}
                  >
                    <span>{name}</span>
                    <span className="font-bold tabular-nums">{formatPaise(sharePaise)}</span>
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>

        <details className="group mt-4 rounded-2xl border border-ink/5 bg-paper/45 px-3.5 py-2.5">
          <summary className="cursor-pointer list-none text-xs font-bold uppercase tracking-wide text-ink/50 transition hover:text-ink/75">
            Heard transcript
          </summary>
          <p className="mt-2 text-sm leading-relaxed text-ink/65">{expense.transcript}</p>
        </details>
      </div>
    </section>
  );
}
