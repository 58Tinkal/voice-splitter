import { useCallback, useEffect, useRef, useState } from "react";

import { getErrorMessage } from "../api/client";
import {
  createVoiceAttempt,
  isRetryableVoiceError,
  submitVoiceAttempt,
  type VoiceAttempt,
  type VoiceAttemptInput,
  type VoiceExpenseSubmission,
} from "../api/voice";

interface UseVoiceSubmissionOptions {
  groupId: string;
  onSuccess: (submission: VoiceExpenseSubmission, attempt: VoiceAttempt) => void;
}

export function useVoiceSubmission({ groupId, onSuccess }: UseVoiceSubmissionOptions) {
  const [sending, setSending] = useState(false);
  const [pendingAttempt, setPendingAttempt] = useState<VoiceAttempt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inFlightRef = useRef(false);
  const groupIdRef = useRef(groupId);
  const onSuccessRef = useRef(onSuccess);

  useEffect(() => {
    onSuccessRef.current = onSuccess;
  }, [onSuccess]);

  useEffect(() => {
    groupIdRef.current = groupId;
    if (!inFlightRef.current) {
      setPendingAttempt(null);
      setError(null);
    }
  }, [groupId]);

  const send = useCallback(async (attempt: VoiceAttempt) => {
    if (inFlightRef.current) {
      return;
    }
    inFlightRef.current = true;
    setSending(true);
    setError(null);
    try {
      const submission = await submitVoiceAttempt(attempt);
      if (groupIdRef.current === attempt.groupId) {
        setPendingAttempt(null);
        setError(null);
        onSuccessRef.current(submission, attempt);
      }
    } catch (caught) {
      if (groupIdRef.current === attempt.groupId) {
        if (isRetryableVoiceError(caught)) {
          setPendingAttempt(attempt);
          setError(
            `${getErrorMessage(caught)} Your ${attempt.kind === "audio" ? "recording" : "transcript"} is still here — retry with the same idempotency key.`,
          );
        } else {
          setPendingAttempt(null);
          setError(getErrorMessage(caught));
        }
      }
    } finally {
      inFlightRef.current = false;
      setSending(false);
    }
  }, []);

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
    setPendingAttempt(null);
    setError(null);
  }, []);

  const clearError = useCallback(() => setError(null), []);

  return { sending, pendingAttempt, error, submit, retry, discard, clearError };
}
