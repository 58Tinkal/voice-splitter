import type {
  AuditLog,
  AuthPayload,
  Clarification,
  ClarifyPayload,
  ClarifyResponse,
  ExpenseConfirmPayload,
  ExpenseUpdatePayload,
  GroupCreatePayload,
  GroupOut,
  GroupState,
  MemberSuggestion,
  MemberUpdatePayload,
  MyBalances,
  ParsedExpensePayload,
  PaymentCreatePayload,
  SignupPayload,
  User,
  VoiceExpenseResponse,
} from "../types";

export type FetchLike = typeof fetch;

export class ApiError extends Error {
  readonly status: number;
  /** Transcript returned with a failed voice submission, if the server sent one. */
  readonly transcript?: string;
  /** Ready-made clarification questions returned with a failed submission. */
  readonly clarifications?: Clarification[];
  /** The parsed bill the questions refer to. */
  readonly parsed?: ParsedExpensePayload;

  constructor(
    message: string,
    status: number,
    transcript?: string,
    clarifications?: Clarification[],
    parsed?: ParsedExpensePayload,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.transcript = transcript;
    this.clarifications = clarifications;
    this.parsed = parsed;
  }
}

export class NetworkError extends Error {
  constructor(message = "Could not reach the server. Check your connection and try again.") {
    super(message);
    this.name = "NetworkError";
  }
}

function describeValidationItem(item: unknown): string | null {
  if (typeof item === "string") {
    return item;
  }
  if (!item || typeof item !== "object") {
    return null;
  }
  const record = item as Record<string, unknown>;
  const msg = typeof record.msg === "string" ? record.msg : null;
  if (!msg) {
    return null;
  }
  const location = Array.isArray(record.loc)
    ? record.loc.filter((part) => part !== "body").join(".")
    : "";
  return location ? `${location}: ${msg}` : msg;
}

function detailFromPayload(payload: unknown, fallback: string): string {
  if (typeof payload === "string" && payload.trim()) {
    return payload.trim();
  }
  if (!payload || typeof payload !== "object") {
    return fallback;
  }
  const detail = (payload as Record<string, unknown>).detail;
  if (typeof detail === "string" && detail.trim()) {
    return detail.trim();
  }
  if (Array.isArray(detail)) {
    const parts = detail
      .map(describeValidationItem)
      .filter((part): part is string => Boolean(part));
    if (parts.length > 0) {
      return parts.join("; ");
    }
  }
  return fallback;
}

export function getErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return "Something went wrong. Please try again.";
}

export async function requestJson<T>(
  path: string,
  init?: RequestInit,
  fetcher: FetchLike = fetch,
): Promise<{ data: T; response: Response }> {
  let response: Response;
  try {
    response = await fetcher(path, {
      ...init,
      credentials: init?.credentials ?? "same-origin",
    });
  } catch {
    throw new NetworkError();
  }

  let payload: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    if (
      response.status === 401 &&
      typeof window !== "undefined" &&
      !path.startsWith("/api/auth/")
    ) {
      window.dispatchEvent(new Event("voice-splitter:unauthorized"));
    }
    const record = payload && typeof payload === "object" ? (payload as Record<string, unknown>) : null;
    throw new ApiError(
      detailFromPayload(payload, `Request failed with status ${response.status}`),
      response.status,
      typeof record?.transcript === "string" ? record.transcript : undefined,
      Array.isArray(record?.clarifications)
        ? (record.clarifications as Clarification[])
        : undefined,
      record?.parsed && typeof record.parsed === "object"
        ? (record.parsed as ParsedExpensePayload)
        : undefined,
    );
  }

  return { data: payload as T, response };
}

export const api = {
  async signup(payload: SignupPayload): Promise<User> {
    const { data } = await requestJson<User>("/api/auth/signup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return data;
  },

  async login(payload: AuthPayload): Promise<User> {
    const { data } = await requestJson<User>("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return data;
  },

  async logout(): Promise<void> {
    await requestJson<{ status: string }>("/api/auth/logout", { method: "POST" });
  },

  async me(): Promise<User> {
    const { data } = await requestJson<User>("/api/auth/me");
    return data;
  },

  async myBalances(): Promise<MyBalances> {
    const { data } = await requestJson<MyBalances>("/api/me/balances");
    return data;
  },

  async listGroups(): Promise<GroupOut[]> {
    const { data } = await requestJson<GroupOut[]>("/api/groups");
    return data;
  },

  async searchMemberSuggestions(query: string): Promise<MemberSuggestion[]> {
    const { data } = await requestJson<MemberSuggestion[]>(
      `/api/member-suggestions?q=${encodeURIComponent(query)}`,
    );
    return data;
  },

  async createGroup(payload: GroupCreatePayload): Promise<GroupOut> {
    const { data } = await requestJson<GroupOut>("/api/groups", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return data;
  },

  async joinGroup(groupId: string): Promise<GroupOut> {
    const { data } = await requestJson<GroupOut>(
      `/api/groups/${encodeURIComponent(groupId)}/join`,
      { method: "POST" },
    );
    return data;
  },

  async getGroup(groupId: string): Promise<GroupState> {
    const { data } = await requestJson<GroupState>(
      `/api/groups/${encodeURIComponent(groupId)}`,
    );
    return data;
  },

  async pollGroup(
    groupId: string,
    etag: string | null,
  ): Promise<{ notModified: boolean; state?: GroupState; etag: string | null }> {
    try {
      const { data, response } = await requestJson<GroupState>(
        `/api/groups/${encodeURIComponent(groupId)}`,
        etag ? { headers: { "If-None-Match": etag } } : undefined,
      );
      return { notModified: false, state: data, etag: response.headers.get("ETag") };
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 304) {
        return { notModified: true, etag };
      }
      throw caught;
    }
  },

  async updateMember(
    groupId: string,
    memberId: string,
    payload: MemberUpdatePayload,
  ): Promise<GroupState> {
    const { data } = await requestJson<GroupState>(
      `/api/groups/${encodeURIComponent(groupId)}/members/${encodeURIComponent(memberId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async getAudit(groupId: string): Promise<AuditLog[]> {
    const { data } = await requestJson<AuditLog[]>(
      `/api/groups/${encodeURIComponent(groupId)}/audit`,
    );
    return data;
  },

  async updateExpense(
    groupId: string,
    expenseId: string,
    payload: ExpenseUpdatePayload,
  ): Promise<VoiceExpenseResponse> {
    const { data } = await requestJson<VoiceExpenseResponse>(
      `/api/groups/${encodeURIComponent(groupId)}/expenses/${encodeURIComponent(expenseId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async deleteExpense(groupId: string, expenseId: string): Promise<GroupState> {
    const { data } = await requestJson<GroupState>(
      `/api/groups/${encodeURIComponent(groupId)}/expenses/${encodeURIComponent(expenseId)}`,
      { method: "DELETE" },
    );
    return data;
  },

  async recordPayment(groupId: string, payload: PaymentCreatePayload): Promise<GroupState> {
    const { data } = await requestJson<GroupState>(
      `/api/groups/${encodeURIComponent(groupId)}/payments`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async undoPayment(groupId: string, paymentId: string): Promise<GroupState> {
    const { data } = await requestJson<GroupState>(
      `/api/groups/${encodeURIComponent(groupId)}/payments/${encodeURIComponent(paymentId)}`,
      { method: "DELETE" },
    );
    return data;
  },

  async confirmExpense(
    groupId: string,
    payload: ExpenseConfirmPayload,
    idempotencyKey: string,
  ): Promise<VoiceExpenseResponse> {
    const { data } = await requestJson<VoiceExpenseResponse>(
      `/api/groups/${encodeURIComponent(groupId)}/expenses`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async clarifyExpense(groupId: string, payload: ClarifyPayload): Promise<ClarifyResponse> {
    const { data } = await requestJson<ClarifyResponse>(
      `/api/groups/${encodeURIComponent(groupId)}/clarify`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async transcribeAnswer(groupId: string, audio: Blob, filename: string): Promise<string> {
    const form = new FormData();
    form.append("group_id", groupId);
    form.append("audio", audio, filename);
    const { data } = await requestJson<{ transcript: string }>("/api/transcribe", {
      method: "POST",
      body: form,
    });
    return data.transcript;
  },
};
