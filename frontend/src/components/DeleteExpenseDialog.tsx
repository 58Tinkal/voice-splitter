import { useEffect, useState } from "react";

import { getErrorMessage } from "../api/client";
import { formatPaise } from "../lib/money";
import type { ExpenseSummary } from "../types";
import { AlertIcon, TrashIcon, XIcon } from "./Icons";

interface DeleteExpenseDialogProps {
  expense: ExpenseSummary;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}

export function DeleteExpenseDialog({
  expense,
  onConfirm,
  onClose,
}: DeleteExpenseDialogProps) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !deleting) {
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
  }, [deleting, onClose]);

  const handleDelete = async () => {
    setDeleting(true);
    setError(null);
    try {
      await onConfirm();
    } catch (caught) {
      setError(getErrorMessage(caught));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="delete-expense-title"
    >
      <button
        type="button"
        aria-label="Close delete bill dialog"
        onClick={() => {
          if (!deleting) {
            onClose();
          }
        }}
        className="absolute inset-0 bg-ink/45 backdrop-blur-sm animate-fade-in"
      />
      <section className="card relative w-full max-w-md animate-fade-in p-5 sm:p-6">
        <div className="flex items-start justify-between gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-rose-50 text-rose-700">
            <TrashIcon className="h-5 w-5" />
          </span>
          <button
            type="button"
            onClick={onClose}
            disabled={deleting}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl text-ink/50 transition hover:bg-paper hover:text-ink disabled:opacity-50"
            aria-label="Close delete bill"
          >
            <XIcon className="h-4 w-4" />
          </button>
        </div>

        <h2 id="delete-expense-title" className="mt-3 text-xl font-bold tracking-tight text-ink">
          Delete this bill?
        </h2>
        <p className="mt-2 text-sm leading-relaxed text-ink/60">
          <span className="font-semibold text-ink">
            {expense.merchant ?? "Shared bill"}
          </span>{" "}
          ({expense.payer_name} paid {formatPaise(expense.total_paise)}, v{expense.version})
          will stop counting toward balances and settlements. It stays in history for audit.
        </p>
        <p className="mt-2 text-xs leading-relaxed text-ink/45">
          Only the person who created this bill can delete it.
        </p>

        {error ? (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="min-w-0">{error}</span>
          </div>
        ) : null}

        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={onClose}
            disabled={deleting}
            className="btn-secondary justify-center"
          >
            Keep bill
          </button>
          <button
            type="button"
            onClick={() => void handleDelete()}
            disabled={deleting}
            className="inline-flex items-center justify-center gap-2 rounded-2xl bg-rose-700 px-4 py-2.5 text-sm font-semibold text-white shadow-[0_10px_24px_-12px_rgba(180,35,60,0.9)] transition hover:bg-rose-800 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {deleting ? (
              <>
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                Deleting…
              </>
            ) : (
              <>
                <TrashIcon className="h-4 w-4" />
                Delete bill
              </>
            )}
          </button>
        </div>
      </section>
    </div>
  );
}
