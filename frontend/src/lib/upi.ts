import { formatPaise } from "./money";

/**
 * Build a UPI deep link for an amount the user is about to pay.
 *
 * Display-only: the amount is an integer number of paise formatted with
 * integer arithmetic. No split math happens here.
 */
export function buildUpiUri(upiId: string, amountPaise: number): string | null {
  const cleaned = upiId.trim();
  if (!cleaned || !Number.isInteger(amountPaise) || amountPaise <= 0) {
    return null;
  }
  const amount = formatPaise(amountPaise).replace("₹", "");
  const payee = encodeURIComponent(cleaned).replace("%40", "@");
  return `upi://pay?pa=${payee}&am=${amount}&cu=INR`;
}
