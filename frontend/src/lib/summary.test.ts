import { describe, expect, it } from "vitest";

import type { GroupState } from "../types";
import { buildWhatsAppSummary } from "./summary";

const group: GroupState = {
  id: "group-1",
  name: "Goa Trip",
  members: [
    { id: "m-rahul", name: "Rahul", upi_id: "rahul@upi", user_id: null },
    { id: "m-priya", name: "Priya", upi_id: "priya@upi", user_id: null },
    { id: "m-aman", name: "Aman", upi_id: "aman@upi", user_id: null },
  ],
  balances: [
    { member_id: "m-rahul", name: "Rahul", upi_id: "rahul@upi", balance_paise: 75_000 },
    { member_id: "m-priya", name: "Priya", upi_id: "priya@upi", balance_paise: -45_000 },
    { member_id: "m-aman", name: "Aman", upi_id: "aman@upi", balance_paise: -30_000 },
  ],
  settlements: [
    {
      from_member_id: "m-aman",
      from_name: "Aman",
      to_member_id: "m-rahul",
      to_name: "Rahul",
      to_upi_id: "rahul@upi",
      amount_paise: 30_000,
      amount_rupees: "300.00",
      upi_link: "upi://pay?pa=rahul@upi&am=300.00&cu=INR",
    },
    {
      from_member_id: "m-priya",
      from_name: "Priya",
      to_member_id: "m-rahul",
      to_name: "Rahul",
      to_upi_id: "rahul@upi",
      amount_paise: 45_000,
      amount_rupees: "450.00",
      upi_link: "upi://pay?pa=rahul@upi&am=450.00&cu=INR",
    },
  ],
  payments: [],
  expenses: [],
};

describe("buildWhatsAppSummary", () => {
  it("copies backend balances, settlements and UPI links exactly", () => {
    const summary = buildWhatsAppSummary(group);
    expect(summary).toBe(
      [
        "*Goa Trip* — Voice Splitter summary",
        "",
        "*Balances*",
        "• Rahul: +₹750.00",
        "• Priya: -₹450.00",
        "• Aman: -₹300.00",
        "",
        "*Settle up*",
        "• Aman → Rahul: ₹300.00",
        "  upi://pay?pa=rahul@upi&am=300.00&cu=INR",
        "• Priya → Rahul: ₹450.00",
        "  upi://pay?pa=rahul@upi&am=450.00&cu=INR",
        "",
        "_Splits calculated in integer paise by Voice Splitter._",
      ].join("\n"),
    );
  });

  it("handles a new group with no bills", () => {    const empty: GroupState = {
      ...group,
      balances: group.members.map((member) => ({
        member_id: member.id,
        name: member.name,
        upi_id: member.upi_id,
        balance_paise: 0,
      })),
      settlements: [],
    };
    const summary = buildWhatsAppSummary(empty);
    expect(summary).toContain("• Rahul: ₹0.00");
    expect(summary).toContain("All settled up — no payments needed.");
    expect(summary).not.toContain("upi://");
  });

  it("appends the group invite URL when provided", () => {
    const summary = buildWhatsAppSummary(group, "https://example.com/?group=group-1");
    expect(summary).toContain("Join the group: https://example.com/?group=group-1");
  });
});
