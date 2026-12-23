// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { MyBalances } from "../types";
import { NetAcrossGroups } from "./NetAcrossGroups";

const summary: MyBalances = {
  groups: [
    { group_id: "g1", group_name: "Trip", member_name: "Tinkal", net_paise: 20_000 },
  ],
  total_owed_to_me_paise: 50_000,
  total_i_owe_paise: 30_000,
  net_paise: 20_000,
  pairwise_suggestions: [{ user_id: "u2", name: "Bob", net_paise: 20_000 }],
};

afterEach(cleanup);

describe("NetAcrossGroups", () => {
  it("shows the overall net position and pairwise netting", () => {
    render(<NetAcrossGroups summary={summary} loading={false} onRefresh={() => {}} />);

    expect(screen.getByText("+₹200.00")).not.toBeNull();
    expect(screen.getByText("₹500.00")).not.toBeNull();
    expect(screen.getByText("₹300.00")).not.toBeNull();
    expect(screen.getByText("Bob")).not.toBeNull();
    expect(screen.getByText(/owes you ₹200.00/)).not.toBeNull();
    expect(screen.getByText(/1 group with an open balance/)).not.toBeNull();
  });

  it("refreshes on demand and renders nothing without data", () => {
    const onRefresh = vi.fn();
    const { container, rerender } = render(
      <NetAcrossGroups summary={summary} loading={false} onRefresh={onRefresh} />,
    );
    fireEvent.click(screen.getByRole("button", { name: /refresh cross-group/i }));
    expect(onRefresh).toHaveBeenCalledTimes(1);

    rerender(<NetAcrossGroups summary={null} loading={false} onRefresh={onRefresh} />);
    expect(container.innerHTML).toBe("");
  });
});
