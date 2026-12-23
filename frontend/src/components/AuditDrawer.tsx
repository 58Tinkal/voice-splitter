import { useEffect, useState } from "react";

import { api, getErrorMessage } from "../api/client";
import { formatDateTime, shortId } from "../lib/format";
import { formatPaise } from "../lib/money";
import type { AuditLog, GroupState } from "../types";
import {
  AlertIcon,
  CheckIcon,
  HistoryIcon,
  PlusIcon,
  RefreshIcon,
  TrashIcon,
  XIcon,
} from "./Icons";

interface AuditDrawerProps {
  open: boolean;
  group: GroupState;
  onClose: () => void;
}

interface AuditSnapshot {
  id?: string;
  merchant?: string | null;
  total_paise?: number;
  payer_name?: string | null;
  version?: number;
  is_correction?: boolean;
  is_active?: boolean;
  corrects_expense_id?: string | null;
  superseded_by_id?: string | null;
  deleted_at?: string | null;
  shares?: Record<string, number>;
  from_name?: string;
  to_name?: string;
  amount_paise?: number;
  method?: string;
  upi_ref?: string | null;
  note?: string | null;
}

function snapshotOf(value: Record<string, unknown> | null): AuditSnapshot | null {
  if (!value) {
    return null;
  }
  return value as AuditSnapshot;
}

function snapshotTotal(snapshot: AuditSnapshot | null): string {
  if (!snapshot || typeof snapshot.total_paise !== "number") {
    return "—";
  }
  return formatPaise(snapshot.total_paise);
}

function actionLabel(action: string): string {
  if (action === "expense_created") {
    return "Expense created";
  }
  if (action === "expense_corrected") {
    return "Expense corrected";
  }
  if (action === "expense_edited") {
    return "Expense edited";
  }
  if (action === "expense_deleted") {
    return "Expense deleted";
  }
  if (action === "payment_recorded") {
    return "Payment marked complete";
  }
  if (action === "payment_undone") {
    return "Payment undone";
  }
  return action.replace(/_/g, " ");
}

function ShareChips({
  shares,
  memberNames,
}: {
  shares?: Record<string, number>;
  memberNames: Map<string, string>;
}) {
  if (!shares) {
    return null;
  }
  const entries = Object.entries(shares).filter(
    ([, amount]) => typeof amount === "number",
  );
  if (entries.length === 0) {
    return null;
  }
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5">
      {entries.map(([memberId, amount]) => (
        <span
          key={memberId}
          className="inline-flex items-center gap-1.5 rounded-full border border-ink/5 bg-white/75 px-2.5 py-1 text-[11px] font-medium text-ink/70"
        >
          <span>{memberNames.get(memberId) ?? shortId(memberId)}</span>
          <span className="font-bold tabular-nums text-ink">{formatPaise(amount)}</span>
        </span>
      ))}
    </div>
  );
}

function AuditEntry({
  entry,
  memberNames,
}: {
  entry: AuditLog;
  memberNames: Map<string, string>;
}) {
  const oldSnapshot = snapshotOf(entry.old_values);
  const newSnapshot = snapshotOf(entry.new_values);
  const isCorrection =
    entry.action === "expense_corrected" || entry.action === "expense_edited";
  const isDeletion = entry.action === "expense_deleted";
  const isPayment =
    entry.action === "payment_recorded" || entry.action === "payment_undone";
  const paymentSnapshot = isPayment ? (newSnapshot ?? oldSnapshot) : null;
  const version = newSnapshot?.version ?? oldSnapshot?.version;
  const sourceLabel = isPayment
    ? "Settlement"
    : entry.source === "audio"
      ? "Voice"
      : entry.source === "text"
        ? "Transcript"
        : "Unknown";

  return (
    <article className="rounded-3xl border border-ink/10 bg-white/75 p-4 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-2.5">
          <span
            className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-2xl ${
              isDeletion
                ? "bg-rose-50 text-rose-700"
                : isCorrection || entry.action === "payment_undone"
                  ? "bg-sun-soft text-amber-800"
                  : "bg-sea-100 text-sea-800"
            }`}
          >
            {isDeletion ? (
              <TrashIcon className="h-4 w-4" />
            ) : isCorrection || entry.action === "payment_undone" ? (
              <HistoryIcon className="h-4 w-4" />
            ) : isPayment ? (
              <CheckIcon className="h-4 w-4" />
            ) : (
              <PlusIcon className="h-4 w-4" />
            )}
          </span>
          <div className="min-w-0">
            <p className="text-sm font-bold text-ink">{actionLabel(entry.action)}</p>
            <p className="mt-0.5 text-xs text-ink/45">
              {formatDateTime(entry.created_at)} · {sourceLabel}
            </p>
          </div>
        </div>
        {typeof version === "number" ? (
          <span className="badge shrink-0 bg-paper-deep text-ink/60">v{version}</span>
        ) : null}
      </div>

      {isPayment && paymentSnapshot ? (
        <div
          className={`mt-3 rounded-2xl border p-3 ${
            entry.action === "payment_undone"
              ? "border-rose-200/70 bg-rose-50/60"
              : "border-sea-900/5 bg-sea-50/70"
          }`}
        >
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span
              className={
                entry.action === "payment_undone"
                  ? "font-semibold text-ink/45 line-through decoration-ink/25"
                  : "font-bold text-sea-900"
              }
            >
              {typeof paymentSnapshot.amount_paise === "number"
                ? formatPaise(paymentSnapshot.amount_paise)
                : "—"}
            </span>
            <span className="text-ink/50">
              {paymentSnapshot.from_name} → {paymentSnapshot.to_name}
            </span>
            <span className="rounded-full bg-white/80 px-2 py-0.5 text-[11px] font-semibold text-ink/60">
              {paymentSnapshot.method === "upi" ? "UPI" : "Paid elsewhere"}
            </span>
            {paymentSnapshot.upi_ref ? (
              <span className="rounded-full bg-white/80 px-2 py-0.5 font-mono text-[11px] font-semibold text-sea-800">
                UTR {paymentSnapshot.upi_ref}
              </span>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-ink/50">
            {entry.action === "payment_undone"
              ? "Removed from completed payments · balances restored"
              : "Marked complete · remaining transfers re-simplified"}
          </p>
        </div>
      ) : isCorrection && oldSnapshot && newSnapshot ? (
        <div className="mt-3 rounded-2xl border border-sea-900/5 bg-sea-50/70 p-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-semibold text-ink/45 line-through decoration-ink/25">
              {snapshotTotal(oldSnapshot)}
            </span>
            <span className="text-ink/30">→</span>
            <span className="font-bold text-sea-900">{snapshotTotal(newSnapshot)}</span>
          </div>
          <p className="mt-1 text-xs text-ink/50">
            v{oldSnapshot.version ?? "?"} superseded by v{newSnapshot.version ?? "?"}
            {oldSnapshot.is_active === false ? " · old bill marked inactive" : ""}
          </p>
        </div>
      ) : isDeletion && oldSnapshot ? (
        <div className="mt-3 rounded-2xl border border-rose-200/70 bg-rose-50/60 p-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-semibold text-ink/45 line-through decoration-ink/25">
              {snapshotTotal(oldSnapshot)}
            </span>
            <span className="text-xs font-semibold text-rose-700">
              removed from balances
            </span>
          </div>
          <p className="mt-1 text-xs text-ink/50">
            v{oldSnapshot.version ?? "?"} deleted by its creator · kept in audit history
          </p>
        </div>
      ) : newSnapshot ? (
        <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <span className="font-bold text-ink">{snapshotTotal(newSnapshot)}</span>
          {newSnapshot.payer_name ? (
            <span className="text-ink/50">paid by {newSnapshot.payer_name}</span>
          ) : null}
          {newSnapshot.merchant ? (
            <span className="rounded-full bg-paper px-2 py-0.5 text-xs font-medium text-ink/60">
              {newSnapshot.merchant}
            </span>
          ) : null}
        </div>
      ) : null}

      {entry.transcript ? (
        <blockquote className="mt-3 border-l-2 border-sea-300 pl-3 text-sm italic leading-relaxed text-ink/65">
          {entry.transcript}
        </blockquote>
      ) : null}

      {newSnapshot?.shares ? (
        <div className="mt-3">
          <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink/40">
            {isCorrection ? "New shares" : "Shares"}
          </p>
          <ShareChips shares={newSnapshot.shares} memberNames={memberNames} />
        </div>
      ) : null}

      <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 font-mono text-[11px] text-ink/35">
        {entry.expense_id ? <span>expense #{shortId(entry.expense_id)}</span> : null}
        {entry.target_expense_id ? (
          <span>corrects #{shortId(entry.target_expense_id)}</span>
        ) : null}
      </div>
    </article>
  );
}

export function AuditDrawer({ open, group, onClose }: AuditDrawerProps) {
  const [entries, setEntries] = useState<AuditLog[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    // Never show entries from a previously selected group.
    setEntries([]);
    setError(null);
  }, [group.id]);

  useEffect(() => {
    if (!open) {
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getAudit(group.id)
      .then((rows) => {
        if (!active) {
          return;
        }
        setEntries(rows);
      })
      .catch((caught) => {
        if (!active) {
          return;
        }
        setError(getErrorMessage(caught));
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [open, group.id, reloadToken]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  const memberNames = new Map(group.members.map((member) => [member.id, member.name]));

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-labelledby="audit-title"
    >
      <button
        type="button"
        aria-label="Close correction history"
        onClick={onClose}
        className="absolute inset-0 bg-ink/45 backdrop-blur-sm animate-fade-in"
      />
      <aside className="relative flex h-full w-full max-w-md flex-col border-l border-white/60 bg-[#faf7f0] shadow-2xl animate-drawer-in sm:max-w-lg">
        <div className="flex items-start justify-between gap-3 border-b border-ink/10 px-4 py-4 sm:px-5">
          <div className="min-w-0">
            <p className="eyebrow">Corrections &amp; audit</p>
            <h2 id="audit-title" className="mt-1 text-xl font-bold tracking-tight text-ink">
              History drawer
            </h2>
            <p className="mt-0.5 truncate text-xs text-ink/50">{group.name}</p>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              onClick={() => setReloadToken((token) => token + 1)}
              disabled={loading}
              className="flex h-9 w-9 items-center justify-center rounded-2xl text-ink/55 transition hover:bg-white hover:text-sea-700 disabled:cursor-not-allowed disabled:opacity-50"
              aria-label="Refresh history"
            >
              <RefreshIcon className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="flex h-9 w-9 items-center justify-center rounded-2xl text-ink/55 transition hover:bg-white hover:text-ink"
              aria-label="Close history"
            >
              <XIcon className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4 sm:p-5">
          {error ? (
            <div
              role="alert"
              className="mb-3 flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
            >
              <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="min-w-0 flex-1">
                <p>{error}</p>
                <button
                  type="button"
                  onClick={() => setReloadToken((token) => token + 1)}
                  className="mt-2 text-xs font-bold underline underline-offset-4"
                >
                  Try again
                </button>
              </div>
            </div>
          ) : null}

          {loading && entries.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 text-center">
              <span className="h-8 w-8 animate-spin rounded-full border-2 border-sea-600/20 border-t-sea-600" />
              <p className="mt-3 text-sm text-ink/50">Loading history…</p>
            </div>
          ) : entries.length === 0 && !error ? (
            <div className="flex flex-col items-center justify-center rounded-3xl border border-dashed border-ink/10 bg-white/40 px-4 py-12 text-center">
              <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-sea-50 text-sea-700">
                <HistoryIcon className="h-5 w-5" />
              </span>
              <p className="mt-3 text-sm font-semibold text-ink">No history yet</p>
              <p className="mt-1 max-w-xs text-xs leading-relaxed text-ink/50">
                Every bill you add and every correction you make is recorded here with
                before-and-after snapshots.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {entries.map((entry) => (
                <AuditEntry key={entry.id} entry={entry} memberNames={memberNames} />
              ))}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
