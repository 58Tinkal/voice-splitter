import { useEffect, useState, type FormEvent } from "react";
import { QRCodeSVG } from "qrcode.react";

import { getErrorMessage } from "../api/client";
import { formatPaise, parseRupeesToPaise } from "../lib/money";
import { buildUpiUri } from "../lib/upi";
import type { PaymentMethod, Settlement } from "../types";
import { AlertIcon, CheckIcon, XIcon } from "./Icons";

export interface PaymentConfirmation {
  method: PaymentMethod;
  amountPaise: number;
  upiRef: string | null;
  note: string | null;
}

interface MarkPaidDialogProps {
  settlement: Settlement;
  onConfirm: (input: PaymentConfirmation) => Promise<void>;
  onClose: () => void;
}

const METHODS: Array<{
  value: PaymentMethod;
  label: string;
  description: string;
}> = [
  {
    value: "upi",
    label: "Paid via UPI",
    description: "Through Pay via UPI or another UPI app.",
  },
  {
    value: "external",
    label: "Paid elsewhere",
    description: "Cash, bank transfer, or another method.",
  },
];

function rupeesInput(paise: number): string {
  return formatPaise(paise).replace("₹", "");
}

export function MarkPaidDialog({ settlement, onConfirm, onClose }: MarkPaidDialogProps) {
  const [method, setMethod] = useState<PaymentMethod>(
    settlement.to_upi_id ? "upi" : "external",
  );
  const [amountText, setAmountText] = useState(rupeesInput(settlement.amount_paise));
  const [upiRef, setUpiRef] = useState("");
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !submitting) {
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
  }, [onClose, submitting]);

  const amountPaise = parseRupeesToPaise(amountText);
  const amountValid =
    amountPaise !== null && amountPaise > 0 && amountPaise <= settlement.amount_paise;
  const upiUri =
    settlement.to_upi_id && amountValid
      ? buildUpiUri(settlement.to_upi_id, amountPaise)
      : null;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (amountPaise === null || amountPaise <= 0) {
      setError("Enter the amount paid in rupees, like 350 or 350.50.");
      return;
    }
    if (amountPaise > settlement.amount_paise) {
      setError(
        `The amount cannot exceed the suggested ${formatPaise(settlement.amount_paise)}.`,
      );
      return;
    }
    const reference = upiRef.trim();
    if (reference && !/^\d{12}$/.test(reference)) {
      setError("The UTR / UPI reference must be exactly 12 digits.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await onConfirm({
        method,
        amountPaise,
        upiRef: reference || null,
        note: note.trim() || null,
      });
    } catch (caught) {
      setError(getErrorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="mark-paid-title"
    >
      <button
        type="button"
        aria-label="Close mark payment dialog"
        onClick={() => {
          if (!submitting) {
            onClose();
          }
        }}
        className="absolute inset-0 bg-ink/45 backdrop-blur-sm animate-fade-in"
      />
      <form
        onSubmit={handleSubmit}
        className="card relative max-h-[92dvh] w-full max-w-md animate-fade-in overflow-y-auto p-5 sm:p-6"
        noValidate
      >
        <div className="flex items-start justify-between gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-sea-100 text-sea-800">
            <CheckIcon className="h-5 w-5" />
          </span>
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl text-ink/50 transition hover:bg-paper hover:text-ink disabled:opacity-50"
            aria-label="Close mark payment"
          >
            <XIcon className="h-4 w-4" />
          </button>
        </div>

        <h2 id="mark-paid-title" className="mt-3 text-xl font-bold tracking-tight text-ink">
          Mark payment complete?
        </h2>
        <div className="mt-2 rounded-2xl border border-sea-900/5 bg-sea-50/70 px-3.5 py-3">
          <p className="text-sm font-semibold text-ink">
            {settlement.from_name}
            <span className="mx-1.5 font-normal text-ink/40">pays</span>
            {settlement.to_name}
          </p>
          <p className="mt-0.5 text-xs text-ink/45">
            Suggested {formatPaise(settlement.amount_paise)}
            {settlement.to_upi_id ? ` · to ${settlement.to_upi_id}` : ""}
          </p>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
          <div>
            <label
              htmlFor="payment-amount"
              className="block text-xs font-bold uppercase tracking-[0.14em] text-ink/45"
            >
              Amount paid (₹)
            </label>
            <input
              id="payment-amount"
              value={amountText}
              onChange={(event) => setAmountText(event.target.value)}
              disabled={submitting}
              inputMode="decimal"
              className="field mt-2"
            />
            <p className="mt-1 text-[11px] text-ink/40">
              Lower it for a partial payment; the rest stays in Settle up.
            </p>
          </div>
          {upiUri ? (
            <div className="flex flex-col items-center rounded-2xl border border-ink/10 bg-white p-2">
              <QRCodeSVG
                value={upiUri}
                size={112}
                level="M"
                title="Scan with any UPI app"
              />
              <span className="mt-1 text-[10px] font-semibold uppercase tracking-wide text-ink/40">
                Scan to pay
              </span>
            </div>
          ) : null}
        </div>

        {upiUri ? (
          <a
            href={upiUri}
            className="mt-2 inline-flex items-center gap-1.5 text-xs font-bold text-sea-700 underline decoration-sea-300 underline-offset-4 transition hover:text-sea-900"
          >
            Open in your UPI app
          </a>
        ) : null}

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div>
            <label
              htmlFor="payment-utr"
              className="block text-xs font-bold uppercase tracking-[0.14em] text-ink/45"
            >
              UTR / UPI ref (optional)
            </label>
            <input
              id="payment-utr"
              value={upiRef}
              onChange={(event) => setUpiRef(event.target.value)}
              disabled={submitting}
              inputMode="numeric"
              maxLength={12}
              placeholder="12-digit reference"
              className="field mt-2"
            />
          </div>
          <div>
            <label
              htmlFor="payment-note"
              className="block text-xs font-bold uppercase tracking-[0.14em] text-ink/45"
            >
              Note (optional)
            </label>
            <input
              id="payment-note"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              disabled={submitting}
              maxLength={200}
              placeholder="e.g. GPay"
              className="field mt-2"
            />
          </div>
        </div>

        <fieldset className="mt-4" disabled={submitting}>
          <legend className="mb-2 text-xs font-bold uppercase tracking-[0.14em] text-ink/45">
            How was it paid?
          </legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {METHODS.map((option) => {
              const selected = method === option.value;
              return (
                <label
                  key={option.value}
                  className={`flex cursor-pointer items-start gap-2.5 rounded-2xl border p-3 transition ${
                    selected
                      ? "border-sea-500 bg-sea-50 ring-4 ring-sea-500/10"
                      : "border-ink/10 bg-white/70 hover:border-sea-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="payment-method"
                    value={option.value}
                    checked={selected}
                    onChange={() => setMethod(option.value)}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-sea-700"
                  />
                  <span className="min-w-0">
                    <span className="block text-sm font-semibold text-ink">{option.label}</span>
                    <span className="mt-0.5 block text-[11px] leading-relaxed text-ink/50">
                      {option.description}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>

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
            disabled={submitting}
            className="btn-secondary justify-center"
          >
            Cancel
          </button>
          <button type="submit" disabled={submitting} className="btn-primary justify-center">
            {submitting ? (
              <>
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                Marking paid…
              </>
            ) : (
              <>
                <CheckIcon className="h-4 w-4" />
                Mark as paid
              </>
            )}
          </button>
        </div>
      </form>
    </div>
  );
}
