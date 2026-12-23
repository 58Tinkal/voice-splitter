import { describe, expect, it } from "vitest";

import type { VoiceExpenseResponse } from "../types";
import { ApiError, NetworkError, type FetchLike } from "./client";
import {
  createVoiceAttempt,
  isRetryableVoiceError,
  submitVoiceAttempt,
} from "./voice";

const responseBody: VoiceExpenseResponse = {
  expense: {
    id: "expense-1",
    group_id: "group-1",
    merchant: null,
    total_paise: 120_000,
    payer_id: "m-rahul",
    payer_name: "Rahul",
    version: 1,
    is_correction: false,
    corrects_expense_id: null,
    superseded_expense_id: null,
    transcript: "Rahul ne 1200 rupees diye.",
    items: [],
    shares: { Rahul: 120_000 },
    balances: { Rahul: 0 },
    created_by_user_id: "user-1",
    created_at: "2026-12-23T10:00:00Z",
  },
  balances: [],
  settlements: [],
};

function recordingFetcher(calls: Array<{ input: RequestInfo | URL; init?: RequestInit }>) {
  const fetcher: FetchLike = async (input, init) => {
    calls.push({ input, init });
    return new Response(JSON.stringify(responseBody), {
      status: 201,
      headers: { "Content-Type": "application/json" },
    });
  };
  return fetcher;
}

describe("voice submission idempotency", () => {
  it("uses a fresh Idempotency-Key for each new attempt", () => {
    let counter = 0;
    const makeKey = () => `key-${++counter}`;
    const first = createVoiceAttempt(
      { kind: "transcript", groupId: "group-1", transcript: "Rahul paid 100." },
      makeKey,
    );
    const second = createVoiceAttempt(
      { kind: "transcript", groupId: "group-1", transcript: "Rahul paid 100." },
      makeKey,
    );
    expect(first.idempotencyKey).toBe("key-1");
    expect(second.idempotencyKey).toBe("key-2");
    expect(first.idempotencyKey).not.toBe(second.idempotencyKey);
  });

  it("reuses the same key and payload when retrying a failed transcript attempt", async () => {
    const calls: Array<{ input: RequestInfo | URL; init?: RequestInit }> = [];
    const attempt = createVoiceAttempt(
      { kind: "transcript", groupId: "group-1", transcript: "Rahul paid 100." },
      () => "fresh-key",
    );

    await submitVoiceAttempt(attempt, recordingFetcher(calls));
    await submitVoiceAttempt(attempt, recordingFetcher(calls));

    expect(calls).toHaveLength(2);
    for (const call of calls) {
      expect(call.input).toBe("/api/voice-expense");
      expect(call.init?.method).toBe("POST");
      const headers = call.init?.headers as Record<string, string>;
      expect(headers["Idempotency-Key"]).toBe("fresh-key");
      expect(headers["Content-Type"]).toBe("application/json");
      expect(call.init?.body).toBe(
        JSON.stringify({ group_id: "group-1", transcript: "Rahul paid 100." }),
      );
    }
  });

  it("sends audio as multipart and reports backend replay headers", async () => {
    const calls: Array<{ input: RequestInfo | URL; init?: RequestInit }> = [];
    const fetcher: FetchLike = async (input, init) => {
      calls.push({ input, init });
      return new Response(JSON.stringify(responseBody), {
        status: 201,
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Replayed": "true",
        },
      });
    };
    const audio = new Blob([new Uint8Array([1, 2, 3])], { type: "audio/webm" });
    const attempt = createVoiceAttempt(
      { kind: "audio", groupId: "group-1", audio, filename: "voice-bill.webm" },
      () => "audio-key",
    );

    const result = await submitVoiceAttempt(attempt, fetcher);
    expect(result.replayed).toBe(true);
    expect(result.data).toEqual(responseBody);
    expect(calls).toHaveLength(1);
    const headers = calls[0].init?.headers as Record<string, string>;
    expect(headers["Idempotency-Key"]).toBe("audio-key");
    expect(headers["Content-Type"]).toBeUndefined();
    expect(calls[0].init?.body).toBeInstanceOf(FormData);
    const form = calls[0].init?.body as FormData;
    expect(form.get("group_id")).toBe("group-1");
    const file = form.get("audio");
    expect(file).toBeInstanceOf(Blob);
    expect((file as File).name).toBe("voice-bill.webm");
  });

  it("marks network and 5xx failures as retryable and 4xx as non-retryable", async () => {
    const attempt = createVoiceAttempt(
      { kind: "transcript", groupId: "group-1", transcript: "Rahul paid 100." },
      () => "retry-class-key",
    );

    const networkFailure: FetchLike = async () => {
      throw new TypeError("Failed to fetch");
    };
    let caughtNetwork: unknown;
    try {
      await submitVoiceAttempt(attempt, networkFailure);
    } catch (caught) {
      caughtNetwork = caught;
    }
    expect(caughtNetwork).toBeInstanceOf(NetworkError);
    expect(isRetryableVoiceError(caughtNetwork)).toBe(true);

    const serverFailure: FetchLike = async () =>
      new Response(JSON.stringify({ detail: "provider unavailable" }), { status: 502 });
    let caughtServer: unknown;
    try {
      await submitVoiceAttempt(attempt, serverFailure);
    } catch (caught) {
      caughtServer = caught;
    }
    expect(caughtServer).toBeInstanceOf(ApiError);
    expect((caughtServer as ApiError).status).toBe(502);
    expect(isRetryableVoiceError(caughtServer)).toBe(true);

    const validationFailure: FetchLike = async () =>
      new Response(JSON.stringify({ detail: "total mismatch" }), { status: 422 });
    let caughtValidation: unknown;
    try {
      await submitVoiceAttempt(attempt, validationFailure);
    } catch (caught) {
      caughtValidation = caught;
    }
    expect(caughtValidation).toBeInstanceOf(ApiError);
    expect((caughtValidation as ApiError).message).toBe("total mismatch");
    expect(isRetryableVoiceError(caughtValidation)).toBe(false);

    const configFailure: FetchLike = async () =>
      new Response(JSON.stringify({ detail: "GROQ_API_KEY is not configured" }), {
        status: 503,
      });
    let caughtConfig: unknown;
    try {
      await submitVoiceAttempt(attempt, configFailure);
    } catch (caught) {
      caughtConfig = caught;
    }
    expect(caughtConfig).toBeInstanceOf(ApiError);
    expect((caughtConfig as ApiError).status).toBe(503);
    expect(isRetryableVoiceError(caughtConfig)).toBe(false);
  });
});
