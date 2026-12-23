import { describe, expect, it } from "vitest";

import { formatPaise, formatSignedPaise } from "./money";

describe("formatPaise", () => {
  it("formats integer paise with exact two-digit paise", () => {
    expect(formatPaise(0)).toBe("₹0.00");
    expect(formatPaise(1)).toBe("₹0.01");
    expect(formatPaise(99)).toBe("₹0.99");
    expect(formatPaise(100)).toBe("₹1.00");
    expect(formatPaise(150)).toBe("₹1.50");
    expect(formatPaise(30_000)).toBe("₹300.00");
    expect(formatPaise(30_001)).toBe("₹300.01");
    expect(formatPaise(120_000)).toBe("₹1200.00");
  });

  it("handles negative paise and large integer amounts without float division", () => {
    expect(formatPaise(-45_000)).toBe("-₹450.00");
    expect(formatPaise(-1)).toBe("-₹0.01");
    expect(formatPaise(9_007_199_254_740_991)).toBe("₹90071992547409.91");
  });

  it("rejects fractional paise at the display boundary", () => {
    expect(() => formatPaise(12.5)).toThrow(RangeError);
    expect(() => formatPaise(0.01)).toThrow(RangeError);
    expect(() => formatPaise(Number.NaN)).toThrow(RangeError);
  });
});

describe("formatSignedPaise", () => {
  it("shows credits with a plus, debts with a minus, and zero plainly", () => {
    expect(formatSignedPaise(75_000)).toBe("+₹750.00");
    expect(formatSignedPaise(-45_000)).toBe("-₹450.00");
    expect(formatSignedPaise(0)).toBe("₹0.00");
    expect(formatSignedPaise(1)).toBe("+₹0.01");
  });
});
