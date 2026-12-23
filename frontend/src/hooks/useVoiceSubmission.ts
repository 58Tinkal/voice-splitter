import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, getErrorMessage } from "../api/client";
import {
  createVoiceAttempt,
  isRetryableVoiceError,
  submitVoiceAttempt,
  type VoiceAttempt,
  type VoiceAttemptInput,
  type VoiceExpenseSubmission,
} from "../api/voice";
import {
  clearPendingAttempt,
  loadPendingAttempt,
  savePendingAttempt,
} from "../lib/pending";
import type { Clarification, ParsedExpensePayload } from "../types";

interface UseVoiceSubmissionOptions {
  groupId: string;
  onSuccess: (submission: VoiceExpenseSubmission, attempt: VoiceAttempt) => void;
}

export interface PendingClarification {
  transcript: string;
  parsed: ParsedExpensePayload;
  clarifications: Clarification[];
}

export function useVoiceSubmission({ groupId, onSuccess }: UseVoiceSubmissionOptions) {
  const [sending, setSending] = useState(false);
  const [pendingAttempt, setPendingAttempt] = useState<VoiceAttempt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorTranscript, setErrorTranscript] = useState<string | null>(null);
  const [clarification, setClarification] = useState<PendingClarification | null>(
    null,
  );
  const inFlightRef = useRef(false);
  const groupIdRef = useRef(groupId);
  const onSuccessRef = useRef(onSuccess);

  useEffect(() => {
    onSuccessRef.current = onSuccess;
  }, [onSuccess]);

  useEffect(() => {
    groupIdRef.current = groupId;
    if (inFlightRef.current) {
      return;
    }
    // Restore an unconfirmed transcript attempt after a reload.
    const stored = loadPendingAttempt(groupId);
    setPendingAttempt(stored);
    setError(
      stored
        ? "A previous submission wasn't confirmed. Retry it with the same idempotency key."
        : null,
    );
    setErrorTranscript(null);
    setClarification(null);
  }, [groupId]);

  const send = useCallback(async (attempt: VoiceAttempt) => {
    if (inFlightRef.current) {
      return;
    }
    inFlightRef.current = true;
    setSending(true);
    setError(null);
    setErrorTranscript(null);
    setClarification(null);
    try {
      const submission = await submitVoiceAttempt(attempt);
      clearPendingAttempt(attempt.groupId);
      if (groupIdRef.current === attempt.groupId) {
        setPendingAttempt(null);
        setError(null);
        onSuccessRef.current(submission, attempt);
      }
    } catch (caught) {
      if (groupIdRef.current === attempt.groupId) {
        if (isRetryableVoiceError(caught)) {
          savePendingAttempt(attempt);
          setPendingAttempt(attempt);
          setError(
            `${getErrorMessage(caught)} Your ${attempt.kind === "audio" ? "recording" : "transcript"} is still here — retry with the same idempotency key.`,
          );
        } else {
          clearPendingAttempt(attempt.groupId);
          setPendingAttempt(null);
          setError(getErrorMessage(caught));
          setErrorTranscript(caught instanceof ApiError ? caught.transcript ?? null : null);
          if (
            caught instanceof ApiError &&
            caught.clarifications?.length &&
            caught.parsed
          ) {
            setClarification({
              transcript: caught.transcript ?? "",
              parsed: caught.parsed,
              clarifications: caught.clarifications,
            });
          }
        }
      }
    } finally {
      inFlightRef.current = false;
      setSending(false);
    }
  }, []);

  useEffect(() => {
    // Coming back online retries the queued attempt automatically. The stored
    // idempotency key makes a duplicate submission impossible.
    const handleOnline = () => {
      if (pendingAttempt && !inFlightRef.current) {
        void send(pendingAttempt);
      }
    };
    window.addEventListener("online", handleOnline);
    return () => {
      window.removeEventListener("online", handleOnline);
    };
  }, [pendingAttempt, send]);

  const submit = useCallback(
    (input: VoiceAttemptInput) => {
      if (inFlightRef.current || pendingAttempt) {
        return;
      }
      const attempt = createVoiceAttempt(input);
      void send(attempt);
    },
    [pendingAttempt, send],
  );

  const retry = useCallback(() => {
    if (inFlightRef.current || !pendingAttempt) {
      return;
    }
    // Reuse the exact same attempt object (same key + payload) on retry.
    void send(pendingAttempt);
  }, [pendingAttempt, send]);

  const discard = useCallback(() => {
    if (inFlightRef.current) {
      return;
    }
    if (pendingAttempt) {
      clearPendingAttempt(pendingAttempt.groupId);
    }
    setPendingAttempt(null);
    setError(null);
    setErrorTranscript(null);
    setClarification(null);
  }, [pendingAttempt]);

  const clearError = useCallback(() => {
    setError(null);
    setErrorTranscript(null);
    setClarification(null);
  }, []);

  return {
    sending,
    pendingAttempt,
    error,
    errorTranscript,
    clarification,
    submit,
    retry,
    discard,
    clearError,
  };
}
