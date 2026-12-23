import { useEffect, useState, type FormEvent } from "react";

import { getErrorMessage } from "../api/client";
import type { Member } from "../types";
import { AlertIcon, CheckIcon, XIcon } from "./Icons";

interface EditUpiDialogProps {
  member: Member;
  onSave: (upiId: string | null) => Promise<void>;
  onClose: () => void;
}

export function EditUpiDialog({ member, onSave, onClose }: EditUpiDialogProps) {
  const [upiId, setUpiId] = useState(member.upi_id ?? "");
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
    const cleaned = upiId.trim();
    setSaving(true);
    setError(null);
    try {
      await onSave(cleaned ? cleaned : null);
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
      aria-labelledby="edit-upi-title"
    >
      <button
        type="button"
        aria-label="Close UPI dialog"
        onClick={() => {
          if (!saving) {
            onClose();
          }
        }}
        className="absolute inset-0 bg-ink/45 backdrop-blur-sm animate-fade-in"
      />
      <form
        onSubmit={handleSubmit}
        className="card relative w-full max-w-md animate-fade-in p-5 sm:p-6"
        noValidate
      >
        <div className="flex items-start justify-between gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-sea-100 text-sea-800">
            <CheckIcon className="h-5 w-5" />
          </span>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl text-ink/50 transition hover:bg-paper hover:text-ink disabled:opacity-50"
            aria-label="Close UPI dialog"
          >
            <XIcon className="h-4 w-4" />
          </button>
        </div>

        <h2 id="edit-upi-title" className="mt-3 text-xl font-bold tracking-tight text-ink">
          {member.upi_id ? "Edit UPI ID" : "Add a UPI ID"}
        </h2>
        <p className="mt-1 text-sm leading-relaxed text-ink/60">
          For <span className="font-semibold text-ink">{member.name}</span>. Settlements
          paid to them get a working “Pay via UPI” link, and everyone in the group can
          update it.
        </p>

        <label htmlFor="member-upi" className="mt-4 block text-xs font-bold uppercase tracking-[0.14em] text-ink/45">
          UPI ID
        </label>
        <input
          id="member-upi"
          value={upiId}
          onChange={(event) => setUpiId(event.target.value)}
          disabled={saving}
          maxLength={120}
          placeholder="name@bank, e.g. rahul@okhdfc"
          autoFocus
          className="field mt-2"
        />
        <p className="mt-1.5 text-[11px] leading-relaxed text-ink/40">
          Leave it empty and save to remove the UPI ID.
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
            disabled={saving}
            className="btn-secondary justify-center"
          >
            Cancel
          </button>
          <button type="submit" disabled={saving} className="btn-primary justify-center">
            {saving ? (
              <>
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                Saving…
              </>
            ) : (
              <>
                <CheckIcon className="h-4 w-4" />
                Save UPI ID
              </>
            )}
          </button>
        </div>
      </form>
    </div>
  );
}
