// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { CategoryBreakdown } from "./CategoryBreakdown";

afterEach(cleanup);

describe("CategoryBreakdown", () => {
  it("lists backend category totals with exact paise", () => {
    render(
      <CategoryBreakdown
        totals={[
          { category: "Food & Dining", total_paise: 120_000 },
          { category: "Travel & Cab", total_paise: 10_000 },
        ]}
      />,
    );

    expect(screen.getByText("Food & Dining")).not.toBeNull();
    expect(screen.getByText("₹1200.00")).not.toBeNull();
    expect(screen.getByText("Travel & Cab")).not.toBeNull();
    expect(screen.getByText("₹100.00")).not.toBeNull();
    // The header total is the sum of the backend-provided rows.
    expect(screen.getByText("₹1300.00")).not.toBeNull();
  });

  it("renders nothing when there are no expenses", () => {
    const { container } = render(<CategoryBreakdown totals={[]} />);
    expect(container.innerHTML).toBe("");
  });
});
