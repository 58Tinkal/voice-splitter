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
