import { useEffect, useState, type FormEvent } from "react";

import { api, ApiError, getErrorMessage } from "../api/client";
import { useRecorder } from "../hooks/useRecorder";
import { createIdempotencyKey } from "../lib/idempotency";
import type {
  Clarification,
  ParsedExpensePayload,
  VoiceExpenseResponse,
} from "../types";import { AlertIcon, CheckIcon, MicIcon, StopIcon, XIcon } from "./Icons";

interface ClarifyDialogProps {
  groupId: string;
  transcript: string;
  parsed: ParsedExpensePayload;
  clarifications: Clarification[];
  onSaved: (result: VoiceExpenseResponse) => void;
  onEditTranscript: (transcript: string) => void;
  onClose: () => void;
}

export function ClarifyDialog({
  groupId,
  transcript,
  parsed: initialParsed,
  clarifications: initialClarifications,
  onSaved,
  onEditTranscript,
  onClose,
}: ClarifyDialogProps) {
  const [parsed, setParsed] = useState(initialParsed);
  const [clarifications, setClarifications] = useState(initialClarifications);
  const [index, setIndex] = useState(0);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const current = clarifications[index] ?? clarifications[0];

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) {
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
  }, [busy, onClose]);

  const handleFailure = (caught: unknown) => {
    if (caught instanceof ApiError && caught.clarifications?.length && caught.parsed) {
      setParsed(caught.parsed);
      setClarifications(caught.clarifications);
      setIndex(0);
    }
    setError(getErrorMessage(caught));
  };

  const savePatch = async (patch: ParsedExpensePayload) => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.confirmExpense(
        groupId,
        { transcript, parsed: patch },
        createIdempotencyKey(),
      );
      onSaved(result);
    } catch (caught) {
      handleFailure(caught);
    } finally {
      setBusy(false);
    }
  };

  const transcribeAnswer = async (blob: Blob, filename: string) => {
    setBusy(true);
    setError(null);
    try {
      const text = await api.transcribeAnswer(groupId, blob, filename);
      setAnswer((previous) => (previous ? `${previous} ${text}` : text));
    } catch (caught) {
      setError(getErrorMessage(caught));
    } finally {
      setBusy(false);
    }
  };

  const recorder = useRecorder({
    disabled: busy,
    onRecordingReady: (blob, filename) => {
      void transcribeAnswer(blob, filename);
    },
    onError: (message) => setError(message),
  });

  const handleAnswer = async (event?: FormEvent<HTMLFormElement>) => {
    event?.preventDefault();
    const value = answer.trim();
    if (!value || busy) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const resolved = await api.clarifyExpense(groupId, {
        transcript,
        parsed,
        answer: value,
      });
      setParsed(resolved.resolved);
      const result = await api.confirmExpense(
        groupId,
        { transcript, parsed: resolved.resolved },
        createIdempotencyKey(),
      );
      onSaved(result);
    } catch (caught) {
      handleFailure(caught);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="clarify-title"
    >
      <button
        type="button"
        aria-label="Close clarification dialog"
        onClick={() => {
          if (!busy) {
            onClose();
          }
        }}
        className="absolute inset-0 bg-ink/45 backdrop-blur-sm animate-fade-in"
      />
      <div className="card relative w-full max-w-lg animate-fade-in p-5 sm:p-6">
        <div className="flex items-start justify-between gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-sun-soft text-amber-800">
            <AlertIcon className="h-5 w-5" />
          </span>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl text-ink/50 transition hover:bg-paper hover:text-ink disabled:opacity-50"
            aria-label="Close clarification"
          >
            <XIcon className="h-4 w-4" />
          </button>
        </div>

        <h2 id="clarify-title" className="mt-3 text-xl font-bold tracking-tight text-ink">
          Quick check
        </h2>
        <p className="mt-1.5 text-sm leading-relaxed text-ink/70">
          {current?.question ?? "This bill needs one more detail."}
        </p>

        <div className="mt-4 space-y-2">
          {current?.options.map((option) => (
            <button
              key={option.id}
              type="button"
              disabled={busy}
              onClick={() => void savePatch(option.patch)}
              className="flex w-full items-start gap-2.5 rounded-2xl border border-sea-900/10 bg-sea-50/70 px-3.5 py-3 text-left text-sm font-semibold text-sea-900 transition hover:border-sea-400 hover:bg-sea-50 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <CheckIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <span className="min-w-0">{option.label}</span>
            </button>
          ))}
        </div>

        <form onSubmit={handleAnswer} className="mt-4 rounded-2xl border border-ink/10 bg-white/70 p-3">
          <label
            htmlFor="clarify-answer"
            className="block text-xs font-bold uppercase tracking-[0.14em] text-ink/45"
          >
            Or answer in your own words
          </label>
          <div className="mt-2 flex items-end gap-2">
            <textarea
              id="clarify-answer"
              value={answer}
              onChange={(event) => setAnswer(event.target.value)}
              onKeyDown={(event) => {
                if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
                  event.preventDefault();
                  void handleAnswer();
                }
              }}
              rows={2}
              disabled={busy}
              placeholder="e.g. Nitin should share the court, shoes were 200 total"
              className="field min-h-[2.75rem] flex-1 resize-y leading-relaxed"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                if (recorder.state === "recording") {
                  recorder.stop();
                } else {
                  void recorder.start();
                }
              }}
              className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl text-white transition disabled:cursor-not-allowed disabled:opacity-50 ${
                recorder.state === "recording"
                  ? "bg-rose-600 hover:bg-rose-700"
                  : "bg-sea-700 hover:bg-sea-800"
              }`}
              aria-label={
                recorder.state === "recording"
                  ? "Stop recording the answer"
                  : "Record the answer"
              }
              title={recorder.state === "recording" ? "Stop and transcribe" : "Speak the answer"}
            >
              {recorder.state === "recording" ? (
                <StopIcon className="h-5 w-5" />
              ) : (
                <MicIcon className="h-5 w-5" />
              )}
            </button>
          </div>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] text-ink/40">
              {recorder.state === "recording"
                ? "Recording… tap stop to transcribe."
                : recorder.state === "requesting"
                  ? "Waiting for microphone…"
                  : "Type or speak — both work."}
            </span>
            <button
              type="submit"
              disabled={busy || !answer.trim()}
              className="btn-primary px-4 py-2 text-xs"
            >
              Send answer
            </button>
          </div>
        </form>

        {error ? (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="min-w-0">{error}</span>
          </div>
        ) : null}

        <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => onEditTranscript(transcript)}
            disabled={busy}
            className="text-xs font-bold text-sea-700 underline decoration-sea-300 underline-offset-4 transition hover:text-sea-900 disabled:opacity-50"
          >
            Edit the transcript instead
          </button>
          <button type="button" onClick={onClose} disabled={busy} className="btn-secondary px-4 py-2 text-xs">
            Skip for now
          </button>
        </div>
      </div>
    </div>
  );
}
