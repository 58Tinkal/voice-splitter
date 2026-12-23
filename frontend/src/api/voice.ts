import { createIdempotencyKey } from "../lib/idempotency";
import type { VoiceExpenseResponse } from "../types";
import { ApiError, NetworkError, requestJson, type FetchLike } from "./client";

export type VoiceAttemptInput =
  | {
      kind: "audio";
      groupId: string;
      audio: Blob;
      filename: string;
    }
  | {
      kind: "transcript";
      groupId: string;
      transcript: string;
    };

export type VoiceAttempt = VoiceAttemptInput & {
  idempotencyKey: string;
};

export interface VoiceExpenseSubmission {
  data: VoiceExpenseResponse;
  replayed: boolean;
}

/**
 * Start a new logical attempt with a brand-new idempotency key.
 *
 * Keep the returned object around if the network fails: resending that same
 * object via `submitVoiceAttempt` reuses its key and payload so the backend
 * can replay safely instead of creating a duplicate expense.
 */
export function createVoiceAttempt(
  input: VoiceAttemptInput,
  makeKey: () => string = createIdempotencyKey,
): VoiceAttempt {
  if (input.kind === "audio") {
    return { ...input, idempotencyKey: makeKey() };
  }
  return { ...input, idempotencyKey: makeKey() };
}

export async function submitVoiceAttempt(
  attempt: VoiceAttempt,
  fetcher: FetchLike = fetch,
): Promise<VoiceExpenseSubmission> {
  const headers: Record<string, string> = {
    "Idempotency-Key": attempt.idempotencyKey,
  };

  let body: BodyInit;
  if (attempt.kind === "audio") {
    const form = new FormData();
    form.append("group_id", attempt.groupId);
    form.append("audio", attempt.audio, attempt.filename);
    body = form;
  } else {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify({
      group_id: attempt.groupId,
      transcript: attempt.transcript,
    });
  }

  const { data, response } = await requestJson<VoiceExpenseResponse>(
    "/api/voice-expense",
    { method: "POST", headers, body },
    fetcher,
  );
  return {
    data,
    replayed: response.headers.get("Idempotency-Replayed") === "true",
  };
}

export function isRetryableVoiceError(error: unknown): boolean {
  if (error instanceof NetworkError) {
    return true;
  }
  if (error instanceof ApiError) {
    // 503 here is a missing provider key/configuration, not a transient failure.
    return error.status >= 500 && error.status !== 503;
  }
  return false;
}
