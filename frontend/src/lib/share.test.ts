import { describe, expect, it, vi } from "vitest";

import { shareSummary } from "./share";

describe("shareSummary", () => {
  it("uses the native share sheet when available", async () => {
    const share = vi.fn(async () => undefined);

    const outcome = await shareSummary("hello", "Trip", { share });

    expect(outcome).toBe("shared");
    expect(share).toHaveBeenCalledWith({ title: "Trip", text: "hello" });
  });

  it("treats a dismissed share sheet as done", async () => {
    const share = vi.fn(async () => {
      throw new DOMException("cancelled", "AbortError");
    });

    const outcome = await shareSummary("hello", "Trip", {
      share,
      copy: vi.fn(async () => true),
    });

    expect(outcome).toBe("shared");
  });

  it("falls back to the clipboard when sharing fails", async () => {
    const share = vi.fn(async () => {
      throw new Error("not supported");
    });
    const copy = vi.fn(async () => true);

    const outcome = await shareSummary("hello", "Trip", { share, copy });

    expect(outcome).toBe("copied");
    expect(copy).toHaveBeenCalledWith("hello");
  });

  it("opens WhatsApp when sharing and copying are unavailable", async () => {
    const open = vi.fn();

    const outcome = await shareSummary("₹100 & more", "Trip", {
      share: null,
      copy: vi.fn(async () => false),
      open,
    });

    expect(outcome).toBe("whatsapp");
    expect(open).toHaveBeenCalledWith(
      `https://wa.me/?text=${encodeURIComponent("₹100 & more")}`,
    );
  });
});
