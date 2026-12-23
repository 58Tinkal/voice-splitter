import { afterEach, describe, expect, it, vi } from "vitest";

import type { GroupState, ParsedExpensePayload, User, VoiceExpenseResponse } from "../types";
import { api, ApiError, requestJson } from "./client";

const user: User = {
  id: "user-1",
  email: "tester@example.com",
  name: "Tester",
  created_at: "2026-12-23T10:00:00Z",
};

function mockFetch(body: unknown, status = 200) {
  const fetchMock = vi.fn(async () =>
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api client auth and ownership endpoints", () => {
  it("logs in with a JSON body and same-origin cookies", async () => {
    const fetchMock = mockFetch(user);

    const result = await api.login({ email: "tester@example.com", password: "password123" });

    expect(result).toEqual(user);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/auth/login");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("same-origin");
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
    expect(init.body).toBe(
      JSON.stringify({ email: "tester@example.com", password: "password123" }),
    );
  });

  it("sends signup, logout, and session checks to the auth routes", async () => {
    const fetchMock = mockFetch(user);
    await api.signup({
      name: "Tester",
      email: "tester@example.com",
      password: "password123",
    });
    await api.me();
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ status: "ok" }), { status: 200 }),
    );
    await api.logout();

    const calls = fetchMock.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(calls[0][0]).toBe("/api/auth/signup");
    expect(calls[0][1].method).toBe("POST");
    expect(calls[0][1].body).toBe(
      JSON.stringify({
        name: "Tester",
        email: "tester@example.com",
        password: "password123",
      }),
    );
    expect(calls[1][0]).toBe("/api/auth/me");
    expect(calls[1][1].credentials).toBe("same-origin");
    expect(calls[2][0]).toBe("/api/auth/logout");
    expect(calls[2][1].method).toBe("POST");
  });

  it("searches registered member suggestions with an encoded query", async () => {
    const suggestion = {
      key: "user:user-2",
      kind: "user",
      user_id: "user-2",
      name: "Priya Verma",
      email_hint: "p***@example.com",
      upi_id: null,
    };
    const fetchMock = mockFetch([suggestion]);

    const result = await api.searchMemberSuggestions("Priya V");

    expect(result).toEqual([suggestion]);
    const [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/member-suggestions?q=Priya%20V");
    expect(init.credentials).toBe("same-origin");
  });

  it("lists the signed-in user's groups and joins an invite", async () => {
    const group = {
      id: "group-1",
      name: "Goa Trip",
      members: [
        {
          id: "member-1",
          name: "Priya Verma",
          upi_id: null,
          user_id: "user-2",
        },
      ],
      created_at: "2026-12-23T10:00:00Z",
    };
    const fetchMock = mockFetch([group]);

    const result = await api.listGroups();

    expect(result).toEqual([group]);
    let [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups");
    expect(init.credentials).toBe("same-origin");

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify(group), { status: 200 }),
    );
    const joined = await api.joinGroup("group-1");
    expect(joined).toEqual(group);
    [path, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/join");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("same-origin");
  });

  it("updates an expense with the expected version and deletes by id", async () => {
    const updateResponse: VoiceExpenseResponse = {
      expense: {
        id: "expense-1",
        group_id: "group-1",
        merchant: null,
        total_paise: 70_000,
        payer_id: "m-1",
        payer_name: "Priya",
        version: 2,
        is_correction: true,
        corrects_expense_id: "expense-1",
        superseded_expense_id: null,
        transcript: "Priya paid 700.",
        items: [],
        shares: { Priya: 70_000 },
        balances: { Priya: 0 },
        created_by_user_id: "user-1",
        created_at: "2026-12-23T10:00:00Z",
      },
      balances: [],
      settlements: [],
    };
    const fetchMock = mockFetch(updateResponse);
    await api.updateExpense("group-1", "expense-1", {
      transcript: "Priya paid 700.",
      expected_version: 1,
    });

    let [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/expenses/expense-1");
    expect(init.method).toBe("PATCH");
    expect(init.credentials).toBe("same-origin");
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
    expect(init.body).toBe(
      JSON.stringify({ transcript: "Priya paid 700.", expected_version: 1 }),
    );

    const groupState: GroupState = {
      id: "group-1",
      name: "Trip",
      members: [],
      balances: [],
      settlements: [],
      payments: [],
      expenses: [],
    };
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify(groupState), { status: 200 }),
    );
    const deleted = await api.deleteExpense("group-1", "expense-1");
    expect(deleted).toEqual(groupState);
    [path, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/expenses/expense-1");
    expect(init.method).toBe("DELETE");
    expect(init.credentials).toBe("same-origin");
  });

  it("records a completed payment and undoes it using integer paise", async () => {
    const groupState: GroupState = {
      id: "group-1",
      name: "Trip",
      members: [],
      balances: [],
      settlements: [],
      payments: [
        {
          id: "payment-1",
          group_id: "group-1",
          from_member_id: "m-aman",
          from_name: "Aman",
          to_member_id: "m-rahul",
          to_name: "Rahul",
          amount_paise: 30_000,
          amount_rupees: "300.00",
          method: "upi",
          created_by_user_id: "user-1",
          created_by_name: "Tester",
          created_at: "2026-12-23T10:00:00Z",
        },
      ],
      expenses: [],
    };
    const fetchMock = mockFetch(groupState, 201);

    const recorded = await api.recordPayment("group-1", {
      from_member_id: "m-aman",
      to_member_id: "m-rahul",
      amount_paise: 30_000,
      method: "upi",
    });

    expect(recorded).toEqual(groupState);
    let [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/payments");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("same-origin");
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
    expect(init.body).toBe(
      JSON.stringify({
        from_member_id: "m-aman",
        to_member_id: "m-rahul",
        amount_paise: 30_000,
        method: "upi",
      }),
    );

    const afterUndo = { ...groupState, payments: [] };
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify(afterUndo), { status: 200 }),
    );
    const undone = await api.undoPayment("group-1", "payment-1");
    expect(undone).toEqual(afterUndo);
    [path, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/payments/payment-1");
    expect(init.method).toBe("DELETE");
    expect(init.credentials).toBe("same-origin");
  });

  it("adds, edits, and clears a member's UPI ID with a PATCH body", async () => {
    const groupState: GroupState = {
      id: "group-1",
      name: "Trip",
      members: [],
      balances: [],
      settlements: [],
      payments: [],
      expenses: [],
    };
    const fetchMock = mockFetch(groupState);

    await api.updateMember("group-1", "member-1", { upi_id: "rahul@upi" });
    let [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/members/member-1");
    expect(init.method).toBe("PATCH");
    expect(init.credentials).toBe("same-origin");
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
    expect(init.body).toBe(JSON.stringify({ upi_id: "rahul@upi" }));

    await api.updateMember("group-1", "member-1", { upi_id: null });
    [path, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/members/member-1");
    expect(init.method).toBe("PATCH");
    expect(init.body).toBe(JSON.stringify({ upi_id: null }));
  });

  it("keeps the transcript from a failed voice submission", async () => {
    mockFetch(
      { detail: "unknown member 'Rahu' in participants", transcript: "Rahul paid 10." },
      422,
    );

    const failure = requestJson("/api/voice-expense", { method: "POST" });

    await expect(failure).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      message: "unknown member 'Rahu' in participants",
      transcript: "Rahul paid 10.",
    });
    await expect(failure).rejects.toBeInstanceOf(ApiError);
  });

  it("confirms clarification patches, sends answers, and transcribes audio", async () => {
    const patch = {
      payer_name: "Rahul",
      merchant: null,
      total_paise: 100_000,
      participants: ["Rahul", "Priya", "Aman"],
      exclusions: [],
      items: [],
      is_correction: false,
      target_expense_id: null,
    } as ParsedExpensePayload;

    const fetchMock = mockFetch({ expense: {}, balances: [], settlements: [] }, 201);
    await api.confirmExpense(
      "group-1",
      { transcript: "We spent 1000.", parsed: patch },
      "key-1",
    );
    let [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/expenses");
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["Idempotency-Key"]).toBe("key-1");
    expect(init.body).toBe(
      JSON.stringify({ transcript: "We spent 1000.", parsed: patch }),
    );

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ resolved: patch }), { status: 200 }),
    );
    const clarified = await api.clarifyExpense("group-1", {
      transcript: "We spent 1000.",
      parsed: patch,
      answer: "shoes are 200 total",
    });
    expect(clarified.resolved).toEqual(patch);
    [path, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1/clarify");
    expect(init.method).toBe("POST");

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ transcript: "Nitin ko include karo" }), {
        status: 200,
      }),
    );
    const text = await api.transcribeAnswer(
      "group-1",
      new Blob(["audio"]),
      "answer.webm",
    );
    expect(text).toBe("Nitin ko include karo");
    [path, init] = fetchMock.mock.calls[2] as unknown as [string, RequestInit];
    expect(path).toBe("/api/transcribe");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).get("group_id")).toBe("group-1");
  });

  it("polls group state with an ETag and treats 304 as unchanged", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 304 }));
    vi.stubGlobal("fetch", fetchMock);

    const unchanged = await api.pollGroup("group-1", '"abc"');
    expect(unchanged).toEqual({ notModified: true, etag: '"abc"' });
    const [path, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/groups/group-1");
    expect((init.headers as Record<string, string>)["If-None-Match"]).toBe('"abc"');

    const groupState: GroupState = {
      id: "group-1",
      name: "Trip",
      members: [],
      balances: [],
      settlements: [],
      payments: [],
      expenses: [],
    };
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify(groupState), {
        status: 200,
        headers: { ETag: '"def"' },
      }),
    );
    const changed = await api.pollGroup("group-1", '"abc"');
    expect(changed).toEqual({
      notModified: false,
      state: groupState,
      etag: '"def"',
    });
  });
});
