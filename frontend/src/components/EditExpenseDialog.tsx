import { useEffect, useState, type FormEvent } from "react";

import { getErrorMessage } from "../api/client";
import { formatPaise } from "../lib/money";
import type { ExpenseSummary } from "../types";
import { AlertIcon, PencilIcon, XIcon } from "./Icons";

interface EditExpenseDialogProps {
  expense: ExpenseSummary;
  onSave: (transcript: string) => Promise<void>;
  onClose: () => void;
}

export function EditExpenseDialog({ expense, onSave, onClose }: EditExpenseDialogProps) {
  const [transcript, setTranscript] = useState(expense.transcript);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !saving) {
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
  }, [onClose, saving]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = transcript.trim();
    if (!cleaned) {
      setError("Describe the bill before saving.");
      return;
    }
    if (cleaned.length > 4000) {
      setError("Keep the description under 4000 characters.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onSave(cleaned);
    } catch (caught) {
      setError(getErrorMessage(caught));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="edit-expense-title"
    >
      <button
        type="button"
        aria-label="Close edit bill dialog"
        onClick={() => {
          if (!saving) {
            onClose();
          }
        }}
        className="absolute inset-0 bg-ink/45 backdrop-blur-sm animate-fade-in"
      />
      <form
        onSubmit={handleSubmit}
        className="card relative w-full max-w-lg animate-fade-in p-5 sm:p-6"
        noValidate
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-sea-100 text-sea-800">
              <PencilIcon className="h-5 w-5" />
            </span>
            <div className="min-w-0">
              <p className="eyebrow">Edit bill · v{expense.version}</p>
              <h2 id="edit-expense-title" className="mt-0.5 truncate text-xl font-bold tracking-tight text-ink">
                {expense.merchant ?? "Shared bill"}
              </h2>
              <p className="mt-0.5 text-xs text-ink/50">
                {expense.payer_name} paid {formatPaise(expense.total_paise)}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl text-ink/50 transition hover:bg-paper hover:text-ink disabled:opacity-50"
            aria-label="Close edit bill"
          >
            <XIcon className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-5">
          <label
            htmlFor="edit-expense-transcript"
            className="mb-1.5 block text-sm font-semibold text-ink/80"
          >
            Describe the corrected bill
          </label>
          <textarea
            id="edit-expense-transcript"
            value={transcript}
            onChange={(event) => setTranscript(event.target.value)}
            rows={6}
            maxLength={4000}
            disabled={saving}
            className="field resize-y leading-relaxed"
          />
          <p className="mt-1.5 text-xs leading-relaxed text-ink/45">
            The backend re-extracts names and item amounts, then recalculates shares and
            balances deterministically in integer paise. The previous version stays in
            history.
          </p>
        </div>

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
            disabled={saving}
            className="btn-secondary justify-center"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving || !transcript.trim()}
            className="btn-primary justify-center"
          >
            {saving ? (
              <>
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                Saving new version…
              </>
            ) : (
              <>
                <PencilIcon className="h-4 w-4" />
                Save changes
              </>
            )}
          </button>
        </div>
      </form>
    </div>
  );
}
