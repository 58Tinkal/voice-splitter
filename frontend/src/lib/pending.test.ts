import { afterEach, describe, expect, it, vi } from "vitest";

import {
  clearPendingAttempt,
  loadPendingAttempt,
  savePendingAttempt,
} from "./pending";

function installStorage() {
  const values = new Map<string, string>();
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => {
        values.set(key, value);
      },
      removeItem: (key: string) => {
        values.delete(key);
      },
    },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("pending voice attempts", () => {
  it("round-trips transcript attempts with their idempotency key", () => {
    installStorage();

    savePendingAttempt({
      kind: "transcript",
      groupId: "g1",
      transcript: "Rahul paid 100.",
      idempotencyKey: "key-1",
    });

    expect(loadPendingAttempt("g1")).toEqual({
      kind: "transcript",
      groupId: "g1",
      transcript: "Rahul paid 100.",
      idempotencyKey: "key-1",
    });
    expect(loadPendingAttempt("g2")).toBeNull();

    clearPendingAttempt("g1");
    expect(loadPendingAttempt("g1")).toBeNull();
  });

  it("does not persist audio attempts (blobs cannot be serialized)", () => {
    installStorage();

    savePendingAttempt({
      kind: "audio",
      groupId: "g1",
      audio: new Blob(["audio"]),
      filename: "bill.webm",
      idempotencyKey: "key-2",
    });

    expect(loadPendingAttempt("g1")).toBeNull();
  });

  it("ignores corrupt or mismatched stored values", () => {
    installStorage();

    window.localStorage.setItem("voice-splitter:pending-attempt:v1:g1", "{not json");
    expect(loadPendingAttempt("g1")).toBeNull();

    window.localStorage.setItem(
      "voice-splitter:pending-attempt:v1:g1",
      JSON.stringify({ groupId: "other", transcript: "x", idempotencyKey: "k" }),
    );
    expect(loadPendingAttempt("g1")).toBeNull();
  });
});
