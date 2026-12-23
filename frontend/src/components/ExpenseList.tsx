import { formatDateTime, shortId } from "../lib/format";
import { formatPaise } from "../lib/money";
import type { ExpenseSummary } from "../types";
import { PencilIcon, ReceiptIcon, TrashIcon } from "./Icons";

interface ExpenseListProps {
  expenses: ExpenseSummary[];
  currentUserId: string;
  onEdit: (expense: ExpenseSummary) => void;
  onDelete: (expense: ExpenseSummary) => void;
}

function ExpenseCard({
  expense,
  byId,
  currentUserId,
  onEdit,
  onDelete,
}: {
  expense: ExpenseSummary;
  byId: Map<string, ExpenseSummary>;
  currentUserId: string;
  onEdit: (expense: ExpenseSummary) => void;
  onDelete: (expense: ExpenseSummary) => void;
}) {
  const corrected = expense.corrects_expense_id
    ? byId.get(expense.corrects_expense_id)
    : undefined;
  const replacement = expense.superseded_by_id
    ? byId.get(expense.superseded_by_id)
    : undefined;
  const active = expense.is_active;
  const deleted = expense.deleted_at !== null;
  const canModify = active && !deleted && expense.created_by_user_id === currentUserId;

  return (
    <article
      className={`rounded-3xl border p-4 transition sm:p-5 ${
        active
          ? "border-white/80 bg-white/80 shadow-card backdrop-blur-sm"
          : deleted
            ? "border-rose-100 bg-rose-50/35 backdrop-blur-sm"
            : "border-ink/5 bg-white/40 backdrop-blur-sm"
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`badge ${
                active
                  ? "bg-sea-100 text-sea-800"
                  : deleted
                    ? "bg-rose-100 text-rose-700"
                    : "bg-paper-deep text-ink/45"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  active ? "bg-sea-500" : deleted ? "bg-rose-400" : "bg-ink/25"
                }`}
              />
              {active ? "Active" : deleted ? "Deleted" : "Superseded"}
            </span>
            {expense.is_correction ? (
              <span className="badge bg-sun-soft text-amber-800">Correction</span>
            ) : null}
            <span className="badge bg-paper/80 text-ink/50">v{expense.version}</span>
          </div>
          <h3
            className={`mt-2.5 truncate text-base font-bold ${
              active ? "text-ink" : "text-ink/55"
            }`}
          >
            {expense.merchant ?? "Shared bill"}
          </h3>
          <p className="mt-1 text-sm text-ink/50">
            {expense.payer_name} paid · {formatDateTime(expense.created_at)}
          </p>
        </div>
        <p
          className={`shrink-0 text-right font-bold tabular-nums ${
            active
              ? "text-xl text-ink"
              : "text-base text-ink/40 line-through decoration-ink/25"
          }`}
        >
          {formatPaise(expense.total_paise)}
        </p>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink/45">
        {expense.corrects_expense_id ? (
          <span>
            Corrects {corrected ? `v${corrected.version}` : `#${shortId(expense.corrects_expense_id)}`}
          </span>
        ) : null}
        {deleted ? (
          <span>Deleted · removed from balances and kept for audit history</span>
        ) : !active ? (
          <span>
            Replaced{replacement ? ` by v${replacement.version}` : " and kept for audit history"}
          </span>
        ) : null}
        <span className="font-mono text-[11px] text-ink/35">#{shortId(expense.id)}</span>
      </div>

      {canModify ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-ink/5 pt-3">
          <button
            type="button"
            onClick={() => onEdit(expense)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-ink/10 bg-white/85 px-2.5 py-1.5 text-xs font-semibold text-ink/65 transition hover:border-sea-600/30 hover:text-sea-800 active:scale-[0.98]"
            aria-label={`Edit ${expense.merchant ?? "shared bill"}`}
          >
            <PencilIcon className="h-3.5 w-3.5" />
            Edit bill
          </button>
          <button
            type="button"
            onClick={() => onDelete(expense)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200/70 bg-white/85 px-2.5 py-1.5 text-xs font-semibold text-rose-700 transition hover:border-rose-300 hover:bg-rose-50 active:scale-[0.98]"
            aria-label={`Delete ${expense.merchant ?? "shared bill"}`}
          >
            <TrashIcon className="h-3.5 w-3.5" />
            Delete
          </button>
          <span className="text-[11px] font-medium text-ink/35">
            Only you can change this bill
          </span>
        </div>
      ) : null}
    </article>
  );
}

export function ExpenseList({
  expenses,
  currentUserId,
  onEdit,
  onDelete,
}: ExpenseListProps) {
  if (expenses.length === 0) {
    return (
      <section className="card p-8 text-center">
        <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-sea-50 text-sea-700">
          <ReceiptIcon className="h-6 w-6" />
        </span>
        <h2 className="mt-3 text-lg font-bold text-ink">No bills yet</h2>
        <p className="mx-auto mt-1 max-w-sm text-sm leading-relaxed text-ink/55">
          Hold the mic and describe your first bill. Items, shares and settlements will
          appear here as soon as it&apos;s saved.
        </p>
      </section>
    );
  }

  const byId = new Map(expenses.map((expense) => [expense.id, expense]));
  const active = expenses.filter((expense) => expense.is_active).slice().reverse();
  const inactive = expenses.filter((expense) => !expense.is_active).slice().reverse();

  return (
    <div className="space-y-5">
      <section>
        <div className="mb-2.5 flex items-center justify-between px-1">
          <h2 className="flex items-center gap-2 text-lg font-bold tracking-tight text-ink">
            Active bills
            <span className="rounded-full bg-sea-100 px-2 py-0.5 text-xs font-bold text-sea-800">
              {active.length}
            </span>
          </h2>
        </div>
        {active.length === 0 ? (
          <p className="rounded-2xl border border-dashed border-ink/10 bg-white/40 px-4 py-4 text-sm text-ink/50">
            No active bills right now. Newest corrections will show up here.
          </p>
        ) : (
          <div className="space-y-3">
            {active.map((expense) => (
              <ExpenseCard
                key={expense.id}
                expense={expense}
                byId={byId}
                currentUserId={currentUserId}
                onEdit={onEdit}
                onDelete={onDelete}
              />
            ))}
          </div>
        )}
      </section>

      {inactive.length > 0 ? (
        <section>
          <div className="mb-2.5 flex items-center justify-between px-1">
            <h2 className="flex items-center gap-2 text-lg font-bold tracking-tight text-ink/70">
              History
              <span className="rounded-full bg-paper-deep px-2 py-0.5 text-xs font-bold text-ink/50">
                {inactive.length}
              </span>
            </h2>
            <p className="text-xs text-ink/40">Superseded and deleted bills stay for audit</p>
          </div>
          <div className="space-y-3">
            {inactive.map((expense) => (
              <ExpenseCard
                key={expense.id}
                expense={expense}
                byId={byId}
                currentUserId={currentUserId}
                onEdit={onEdit}
                onDelete={onDelete}
              />
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}
