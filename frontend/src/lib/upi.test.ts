import { describe, expect, it } from "vitest";

import { buildUpiUri } from "./upi";

describe("buildUpiUri", () => {
  it("encodes the payee and the exact paise amount", () => {
    expect(buildUpiUri("rahul@upi", 30_000)).toBe(
      "upi://pay?pa=rahul@upi&am=300.00&cu=INR",
    );
    expect(buildUpiUri("rahul.k@okhdfc", 1)).toBe(
      "upi://pay?pa=rahul.k@okhdfc&am=0.01&cu=INR",
    );
    expect(buildUpiUri("rahul@upi", 99_999_999)).toBe(
      "upi://pay?pa=rahul@upi&am=999999.99&cu=INR",
    );
  });

  it("returns null for missing payees or invalid amounts", () => {
    expect(buildUpiUri("  ", 100)).toBeNull();
    expect(buildUpiUri("rahul@upi", 0)).toBeNull();
    expect(buildUpiUri("rahul@upi", -100)).toBeNull();
    expect(buildUpiUri("rahul@upi", 100.5)).toBeNull();
  });
});
