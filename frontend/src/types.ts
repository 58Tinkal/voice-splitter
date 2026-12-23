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

export interface User {
  id: string;
  email: string;
  name: string;
  created_at: string;
}

export interface AuthPayload {
  email: string;
  password: string;
}

export interface SignupPayload extends AuthPayload {
  name: string;
}

export interface Member {
  id: string;
  name: string;
  upi_id: string | null;
  user_id: string | null;
  aliases?: string[];
}

export interface MemberSuggestion {
  key: string;
  kind: "user" | "contact";
  user_id: string | null;
  name: string;
  email_hint: string | null;
  upi_id: string | null;
}

export interface MemberUpdatePayload {
  upi_id: string | null;
}

export interface ParsedItemPayload {
  name: string;
  amount_paise: number;
  excluded: string[];
  payer_override: string | null;
  participants: string[] | null;
}

export interface ParsedExpensePayload {
  payer_name: string;
  merchant: string | null;
  total_paise: number | null;
  participants: string[];
  exclusions: string[];
  items: ParsedItemPayload[];
  is_correction: boolean;
  target_expense_id: string | null;
}

export interface ClarificationOption {
  id: string;
  label: string;
  patch: ParsedExpensePayload;
}

export interface Clarification {
  code: string;
  question: string;
  options: ClarificationOption[];
}

export interface ExpenseConfirmPayload {
  transcript: string;
  parsed: ParsedExpensePayload;
}

export interface ClarifyPayload {
  transcript: string;
  parsed: ParsedExpensePayload;
  answer: string;
}

export interface ClarifyResponse {
  resolved: ParsedExpensePayload;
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

export type PaymentMethod = "upi" | "external";

export interface SettlementPayment {
  id: string;
  group_id: string;
  from_member_id: string;
  from_name: string;
  to_member_id: string;
  to_name: string;
  amount_paise: number;
  amount_rupees: string;
  method: PaymentMethod;
  upi_ref?: string | null;
  note?: string | null;
  created_by_user_id: string | null;
  created_by_name: string | null;
  created_at: string;
}

export interface PaymentCreatePayload {
  from_member_id: string;
  to_member_id: string;
  amount_paise: number;
  method: PaymentMethod;
  upi_ref?: string | null;
  note?: string | null;
}

export interface CategoryTotal {
  category: string;
  total_paise: number;
}

export interface GroupNet {
  group_id: string;
  group_name: string;
  member_name: string | null;
  net_paise: number;
}

export interface PairwiseNet {
  user_id: string;
  name: string;
  net_paise: number;
}

export interface MyBalances {
  groups: GroupNet[];
  total_owed_to_me_paise: number;
  total_i_owe_paise: number;
  net_paise: number;
  pairwise_suggestions: PairwiseNet[];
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
  tax_paise?: number;
  fee_paise?: number;
  discount_paise?: number;
  payer_id: string;
  payer_name: string;
  payers?: { member_id: string; name: string; amount_paise: number }[];
  version: number;
  is_correction: boolean;
  corrects_expense_id: string | null;
  superseded_expense_id: string | null;
  transcript: string;
  items: ItemSplit[];
  shares: Record<string, number>;
  balances: Record<string, number>;
  created_by_user_id: string | null;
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
  transcript: string;
  category?: string;
  created_by_user_id: string | null;
  deleted_at: string | null;
  created_at: string;
}

export interface GroupState {
  id: string;
  name: string;
  members: Member[];
  balances: Balance[];
  settlements: Settlement[];
  payments: SettlementPayment[];
  category_totals?: CategoryTotal[];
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
    user_id: string | null;
  }>;
}

export interface ExpenseUpdatePayload {
  transcript: string;
  expected_version: number;
}
