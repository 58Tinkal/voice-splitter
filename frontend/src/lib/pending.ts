import type { VoiceAttempt } from "../api/voice";

const PENDING_KEY_PREFIX = "voice-splitter:pending-attempt:v1:";

interface StoredPendingAttempt {
  groupId: string;
  transcript: string;
  idempotencyKey: string;
}

function getStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function isStoredPendingAttempt(
  value: unknown,
  groupId: string,
): value is StoredPendingAttempt {
  if (!value || typeof value !== "object") {
    return false;
  }
  const record = value as Record<string, unknown>;
  return (
    record.groupId === groupId &&
    typeof record.transcript === "string" &&
    record.transcript.trim().length > 0 &&
    typeof record.idempotencyKey === "string" &&
    record.idempotencyKey.length > 0
  );
}

/**
 * Persist an unconfirmed submission so a reload can retry it with the same
 * idempotency key. Audio blobs cannot be serialized, so only transcript
 * attempts survive a reload; audio is retried in memory.
 */
export function savePendingAttempt(attempt: VoiceAttempt): void {
  if (attempt.kind !== "transcript") {
    return;
  }
  try {
    getStorage()?.setItem(
      PENDING_KEY_PREFIX + attempt.groupId,
      JSON.stringify({
        groupId: attempt.groupId,
        transcript: attempt.transcript,
        idempotencyKey: attempt.idempotencyKey,
      } satisfies StoredPendingAttempt),
    );
  } catch {
    // Storage can be full or disabled; the in-memory attempt still works.
  }
}

export function loadPendingAttempt(groupId: string): VoiceAttempt | null {
  try {
    const raw = getStorage()?.getItem(PENDING_KEY_PREFIX + groupId);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isStoredPendingAttempt(parsed, groupId)) {
      return null;
    }
    return {
      kind: "transcript",
      groupId,
      transcript: parsed.transcript,
      idempotencyKey: parsed.idempotencyKey,
    };
  } catch {
    return null;
  }
}

export function clearPendingAttempt(groupId: string): void {
  try {
    getStorage()?.removeItem(PENDING_KEY_PREFIX + groupId);
  } catch {
    // Ignore storage failures; the in-memory attempt still works.
  }
}
