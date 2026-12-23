/**
 * Display-only money formatting.
 *
 * Inputs are integer paise. We use BigInt division/modulo (never fractional
 * rupee numbers) so formatting cannot introduce floating-point error.
 */

export function formatPaise(paise: number): string {
  if (!Number.isInteger(paise)) {
    throw new RangeError("paise must be an integer");
  }
  const value = BigInt(paise);
  const negative = value < 0n;
  const absolute = negative ? -value : value;
  const rupees = absolute / 100n;
  const remainder = absolute % 100n;
  const formatted = `₹${rupees.toString()}.${remainder.toString().padStart(2, "0")}`;
  return negative ? `-${formatted}` : formatted;
}

export function formatSignedPaise(paise: number): string {
  if (!Number.isInteger(paise)) {
    throw new RangeError("paise must be an integer");
  }
  // Positive balances are credits ("gets back"); negative ones include their sign.
  if (paise > 0) {
    return `+${formatPaise(paise)}`;
  }
  return formatPaise(paise);
}

/**
 * Parse a rupee amount typed by the user into integer paise.
 *
 * Uses string/BigInt arithmetic only (never floats) and rejects anything that
 * is not a plain non-negative amount with at most two decimal places.
 */
export function parseRupeesToPaise(input: string): number | null {
  const cleaned = input.trim().replace(/[₹,\s]/g, "");
  if (!/^\d+(\.\d{0,2})?$/.test(cleaned)) {
    return null;
  }
  const [whole, fraction = ""] = cleaned.split(".");
  try {
    const paise = BigInt(whole) * 100n + BigInt((fraction + "00").slice(0, 2));
    if (paise > BigInt(Number.MAX_SAFE_INTEGER)) {
      return null;
    }
    return Number(paise);
  } catch {
    return null;
  }
}
