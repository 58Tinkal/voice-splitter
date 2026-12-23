import { useEffect } from "react";

import type { ToastState } from "../types";
import { AlertIcon, CheckIcon, XIcon } from "./Icons";

interface ToastProps {
  toast: ToastState | null;
  onDismiss: () => void;
}

const TONE_CLASSES: Record<ToastState["tone"], string> = {
  success: "border-sea-200 bg-sea-900 text-white",
  error: "border-rose-200 bg-rose-900 text-white",
  info: "border-white/20 bg-ink text-white",
};

export function Toast({ toast, onDismiss }: ToastProps) {
  useEffect(() => {
    if (!toast) {
      return;
    }
    const timer = window.setTimeout(onDismiss, 4200);
    return () => window.clearTimeout(timer);
  }, [toast, onDismiss]);

  if (!toast) {
    return null;
  }

  return (
    <div
      className="pointer-events-none fixed inset-x-0 bottom-4 z-[70] flex justify-center px-4"
      aria-live="polite"
      role="status"
    >
      <div
        className={`pointer-events-auto flex max-w-md items-center gap-3 rounded-2xl border px-4 py-3 text-sm font-medium shadow-soft animate-fade-in ${TONE_CLASSES[toast.tone]}`}
      >
        {toast.tone === "error" ? (
          <AlertIcon className="h-4 w-4 shrink-0" />
        ) : (
          <CheckIcon className="h-4 w-4 shrink-0 text-sun" />
        )}
        <span className="min-w-0">{toast.message}</span>
        <button
          type="button"
          onClick={onDismiss}
          className="ml-1 rounded-full p-1 text-white/70 transition hover:bg-white/15 hover:text-white"
          aria-label="Dismiss notification"
        >
          <XIcon className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}
