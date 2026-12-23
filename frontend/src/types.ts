/**
 * API payload types.
 *
 * Every monetary field is an integer number of paise (as returned by the
 * FastAPI backend). The frontend never performs split arithmetic; it only
 * formats backend values for display.
 */

export type ToastTone = "success" | "error" | "info";

export interface ToastState {
  id: number;
  message: string;
  tone: ToastTone;
}

export interface Member {
  id: string;
  name: string;
  upi_id: string | null;
}

export interface GroupOut {
  id: string;
  name: string;
  members: Member[];
  created_at: string;
}

export interface Balance {
  member_id: string;
  name: string;
  upi_id: string | null;
  balance_paise: number;
}

export interface Settlement {
  from_member_id: string;
  from_name: string;
  to_member_id: string;
  to_name: string;
  to_upi_id: string | null;
  amount_paise: number;
  amount_rupees: string;
  upi_link: string | null;
}

export interface ItemSplit {
  name: string;
  amount_paise: number;
  payer_id: string;
  payer_name: string;
  shares: Record<string, number>;
}

export interface ExpenseDetail {
  id: string;
  group_id: string;
  merchant: string | null;
  total_paise: number;
  payer_id: string;
  payer_name: string;
  version: number;
  is_correction: boolean;
  corrects_expense_id: string | null;
  superseded_expense_id: string | null;
  transcript: string;
  items: ItemSplit[];
  shares: Record<string, number>;
  balances: Record<string, number>;
  created_at: string;
}

export interface VoiceExpenseResponse {
  expense: ExpenseDetail;
  balances: Balance[];
  settlements: Settlement[];
}

export interface ExpenseSummary {
  id: string;
  merchant: string | null;
  total_paise: number;
  payer_name: string;
  version: number;
  is_correction: boolean;
  corrects_expense_id: string | null;
  superseded_by_id: string | null;
  is_active: boolean;
  created_at: string;
}

export interface GroupState {
  id: string;
  name: string;
  members: Member[];
  balances: Balance[];
  settlements: Settlement[];
  expenses: ExpenseSummary[];
}

export interface AuditLog {
  id: number;
  group_id: string;
  expense_id: string | null;
  target_expense_id: string | null;
  action: string;
  transcript: string | null;
  source: string | null;
  old_values: Record<string, unknown> | null;
  new_values: Record<string, unknown> | null;
  created_at: string;
}

export interface GroupCreatePayload {
  name: string;
  members: Array<{
    name: string;
    upi_id: string | null;
  }>;
}
