import { useState } from "react";

import { getErrorMessage } from "../api/client";
import { copyText } from "../lib/clipboard";
import { formatDateTime, initials } from "../lib/format";
import { formatPaise, formatSignedPaise } from "../lib/money";
import { shareSummary } from "../lib/share";
import { buildWhatsAppSummary } from "../lib/summary";
import type {
  GroupState,
  Settlement,
  SettlementPayment,
  ToastTone,
} from "../types";
import {
  ArrowUpRightIcon,
  CheckIcon,
  CopyIcon,
  DownloadIcon,
  RefreshIcon,
  ShareIcon,
  UsersIcon,
} from "./Icons";
import { CategoryBreakdown } from "./CategoryBreakdown";

interface BalancesPanelProps {
  group: GroupState;
  inviteUrl: string;
  refreshing: boolean;
  onRefresh: () => void;
  onMarkPaid: (settlement: Settlement) => void;
  onUndoPayment: (payment: SettlementPayment) => Promise<void>;
  onEditUpi: (memberId: string) => void;
  onToast: (message: string, tone?: ToastTone) => void;
}

function balanceLabel(paise: number): string {
  if (paise > 0) {
    return "gets back";
  }
  if (paise < 0) {
    return "owes";
  }
  return "settled";
}

export function BalancesPanel({
  group,
  inviteUrl,
  refreshing,
  onRefresh,
  onMarkPaid,
  onUndoPayment,
  onEditUpi,
  onToast,
}: BalancesPanelProps) {
  const [copied, setCopied] = useState(false);
  const [undoingId, setUndoingId] = useState<string | null>(null);

  const handleShare = async () => {
    const outcome = await shareSummary(
      buildWhatsAppSummary(group, inviteUrl),
      `${group.name} — Voice Splitter`,
    );
    if (outcome === "shared") {
      onToast("Summary shared.", "success");
    } else if (outcome === "copied") {
      onToast("Summary copied to clipboard.", "success");
    } else {
      onToast("Opening WhatsApp with the summary…", "info");
    }
  };

  const handleCopy = async () => {
    const copiedOk = await copyText(buildWhatsAppSummary(group));
    if (copiedOk) {
      setCopied(true);
      onToast("WhatsApp summary copied to clipboard.", "success");
      window.setTimeout(() => setCopied(false), 2200);
    } else {
      onToast("Couldn't access the clipboard. Please copy manually.", "error");
    }
  };

  const handleUndoPayment = async (payment: SettlementPayment) => {
    setUndoingId(payment.id);
    try {
      await onUndoPayment(payment);
    } catch (caught) {
      onToast(getErrorMessage(caught), "error");
    } finally {
      setUndoingId(null);
    }
  };

  return (
    <section className="card overflow-hidden">
      <div className="border-b border-ink/5 p-5 sm:p-6">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="eyebrow">Live ledger</p>
            <h2 className="mt-1 flex items-center gap-2 text-xl font-bold tracking-tight text-ink">
              <UsersIcon className="h-5 w-5 text-sea-700" />
              Balances &amp; settlements
            </h2>
            <p className="mt-1 text-sm text-ink/55">
              Every number below comes straight from the backend&apos;s deterministic splitter.
            </p>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={refreshing}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl border border-ink/10 bg-white/75 text-ink/55 transition hover:border-sea-500/30 hover:text-sea-700 disabled:cursor-not-allowed disabled:opacity-60"
            aria-label="Refresh group balances"
            title="Refresh"
          >
            <RefreshIcon className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      <div className="space-y-5 p-5 sm:p-6">
        <div>
          <div className="mb-2.5 flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-[0.14em] text-ink/45">
              Member balances
            </h3>
            {refreshing ? (
              <span className="text-[11px] font-medium text-sea-700">Syncing…</span>
            ) : null}
          </div>

          <ul className="space-y-2">
            {group.balances.map((member) => {
              const positive = member.balance_paise > 0;
              const negative = member.balance_paise < 0;
              return (
                <li
                  key={member.member_id}
                  className="flex items-center justify-between gap-3 rounded-2xl border border-ink/5 bg-white/65 px-3 py-2.5"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span
                      className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                        positive
                          ? "bg-sea-100 text-sea-800"
                          : negative
                            ? "bg-rose-50 text-rose-700"
                            : "bg-paper-deep text-ink/50"
                      }`}
                    >
                      {initials(member.name)}
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-ink">{member.name}</p>
                      <p className="flex items-center gap-1.5 text-xs text-ink/45">
                        <span className="truncate">{member.upi_id ?? "No UPI ID"}</span>
                        <button
                          type="button"
                          onClick={() => onEditUpi(member.member_id)}
                          className="shrink-0 font-bold text-sea-700 underline-offset-2 transition hover:text-sea-900 hover:underline"
                        >
                          {member.upi_id ? "Edit" : "Add"}
                        </button>
                      </p>
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <p
                      className={`text-sm font-bold tabular-nums ${
                        positive
                          ? "text-sea-700"
                          : negative
                            ? "text-rose-700"
                            : "text-ink/45"
                      }`}
                    >
                      {formatSignedPaise(member.balance_paise)}
                    </p>
                    <p className="text-[10px] font-bold uppercase tracking-wide text-ink/40">
                      {balanceLabel(member.balance_paise)}
                    </p>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>

        <CategoryBreakdown totals={group.category_totals ?? []} />

        <div>
          <h3 className="mb-2.5 text-xs font-bold uppercase tracking-[0.14em] text-ink/45">
            Settle up
          </h3>
          {group.settlements.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-sea-300/70 bg-sea-50/60 px-4 py-5 text-center">
              <p className="text-sm font-semibold text-sea-900">
                {group.expenses.length === 0 ? "No bills yet" : "All settled up"}
              </p>
              <p className="mt-1 text-xs leading-relaxed text-ink/50">
                {group.expenses.length === 0
                  ? "Speak or type your first bill to see who owes whom."
                  : "No transfers are needed right now."}
              </p>
            </div>
          ) : (
            <ul className="space-y-2.5">
              {group.settlements.map((settlement) => {
                const key = `${settlement.from_member_id}-${settlement.to_member_id}-${settlement.amount_paise}`;
                return (
                  <li
                    key={key}
                    className="rounded-2xl border border-sea-900/10 bg-gradient-to-br from-sea-50 to-white p-3.5"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-ink">
                          <span>{settlement.from_name}</span>
                          <span className="mx-1.5 font-normal text-ink/40">pays</span>
                          <span>{settlement.to_name}</span>
                        </p>
                        <p className="mt-1 text-xl font-bold tabular-nums tracking-tight text-sea-900">
                          {formatPaise(settlement.amount_paise)}
                        </p>
                        {settlement.to_upi_id ? (
                          <p className="mt-0.5 truncate text-xs text-ink/45">
                            to {settlement.to_upi_id}
                          </p>
                        ) : (
                          <p className="mt-0.5 text-xs font-medium text-amber-700">
                            {settlement.to_name} hasn&apos;t added a UPI ID ·{" "}
                            <button
                              type="button"
                              onClick={() => onEditUpi(settlement.to_member_id)}
                              className="font-bold underline underline-offset-2 transition hover:text-amber-900"
                            >
                              Add UPI
                            </button>
                          </p>
                        )}
                      </div>
                      <div className="flex shrink-0 flex-col items-stretch gap-1.5">
                        {settlement.upi_link ? (
                          <a
                            href={settlement.upi_link}
                            className="inline-flex items-center justify-center gap-1.5 rounded-2xl bg-sea-700 px-3.5 py-2.5 text-xs font-bold text-white shadow-[0_10px_20px_-12px_rgba(12,86,73,0.9)] transition hover:bg-sea-800 active:scale-[0.98]"
                          >
                            Pay via UPI
                            <ArrowUpRightIcon className="h-3.5 w-3.5" />
                          </a>
                        ) : null}
                        <button
                          type="button"
                          onClick={() => onMarkPaid(settlement)}
                          className="inline-flex items-center justify-center gap-1.5 rounded-2xl border border-sea-700/20 bg-white px-3 py-2 text-xs font-bold text-sea-800 transition hover:bg-sea-50 active:scale-[0.98]"
                        >
                          <CheckIcon className="h-3.5 w-3.5" />
                          Mark as paid
                        </button>
                      </div>
                    </div>
                    <p className="mt-2 text-[11px] leading-relaxed text-ink/40">
                      Paid via the UPI link or somewhere else? Mark it as paid and the
                      remaining transfers are simplified automatically.
                    </p>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {group.payments.length > 0 ? (
          <div>
            <h3 className="mb-2.5 text-xs font-bold uppercase tracking-[0.14em] text-ink/45">
              Completed payments
            </h3>
            <ul className="space-y-2">
              {group.payments.map((payment) => (
                <li
                  key={payment.id}
                  className="rounded-2xl border border-sea-900/10 bg-white/75 px-3 py-2.5"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-start gap-2">
                      <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-sea-100 text-sea-700">
                        <CheckIcon className="h-3 w-3" />
                      </span>
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-ink">
                          {payment.from_name}
                          <span className="mx-1 font-normal text-ink/40">paid</span>
                          {payment.to_name}
                        </p>
                        <p className="mt-0.5 text-xs leading-relaxed text-ink/50">
                          <span className="font-bold tabular-nums text-sea-900">
                            {formatPaise(payment.amount_paise)}
                          </span>
                          {" · "}
                          {payment.method === "upi" ? "UPI" : "Paid elsewhere"}
                          {payment.upi_ref ? (
                            <span className="ml-1.5 inline-flex items-center rounded-full bg-sea-50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-sea-800">
                              UTR {payment.upi_ref}
                            </span>
                          ) : null}
                          {payment.note ? ` · ${payment.note}` : ""}
                          {payment.created_by_name
                            ? ` · marked by ${payment.created_by_name}`
                            : ""}
                          {" · "}
                          {formatDateTime(payment.created_at)}
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleUndoPayment(payment)}
                      disabled={undoingId !== null}
                      className="shrink-0 rounded-lg px-1.5 py-1 text-[11px] font-bold text-ink/45 underline-offset-2 transition hover:text-sea-700 hover:underline disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {undoingId === payment.id ? "Undoing…" : "Undo"}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <button type="button" onClick={handleCopy} className="btn-secondary w-full">
          {copied ? (
            <>
              <CheckIcon className="h-4 w-4 text-sea-700" />
              Copied!
            </>
          ) : (
            <>
              <CopyIcon className="h-4 w-4" />
              Copy WhatsApp Summary
            </>
          )}
        </button>

        <button type="button" onClick={() => void handleShare()} className="btn-primary w-full">
          <ShareIcon className="h-4 w-4" />
          Share balances
        </button>

        <a
          href={`/api/groups/${encodeURIComponent(group.id)}/export.csv`}
          download
          className="btn-secondary w-full"
        >
          <DownloadIcon className="h-4 w-4" />
          Download CSV statement
        </a>
      </div>
    </section>
  );
}
