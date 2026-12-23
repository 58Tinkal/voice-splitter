// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Settlement } from "../types";
import { MarkPaidDialog } from "./MarkPaidDialog";

const settlement: Settlement = {
  from_member_id: "m-aman",
  from_name: "Aman",
  to_member_id: "m-rahul",
  to_name: "Rahul",
  to_upi_id: "rahul@upi",
  amount_paise: 30_000,
  amount_rupees: "300.00",
  upi_link: "upi://pay?pa=rahul@upi&am=300.00&cu=INR",
};

afterEach(cleanup);

describe("MarkPaidDialog", () => {
  it("renders a scannable UPI QR and deep link for the suggested amount", () => {
    const { container } = render(
      <MarkPaidDialog settlement={settlement} onConfirm={async () => {}} onClose={() => {}} />,
    );

    const qr = container.querySelector("svg");
    expect(qr).not.toBeNull();
    const link = screen.getByRole("link", { name: /open in your upi app/i });
    expect(link.getAttribute("href")).toBe("upi://pay?pa=rahul@upi&am=300.00&cu=INR");
  });

  it("supports a partial amount with an optional UTR and note", async () => {
    const onConfirm = vi.fn(async () => {});
    render(
      <MarkPaidDialog settlement={settlement} onConfirm={onConfirm} onClose={() => {}} />,
    );

    fireEvent.change(screen.getByLabelText(/amount paid/i), {
      target: { value: "100.50" },
    });
    fireEvent.change(screen.getByLabelText(/utr/i), {
      target: { value: "123456789012" },
    });
    fireEvent.change(screen.getByLabelText(/note/i), { target: { value: "GPay" } });
    fireEvent.click(screen.getByRole("button", { name: /mark as paid/i }));

    await vi.waitFor(() => expect(onConfirm).toHaveBeenCalledTimes(1));
    expect(onConfirm).toHaveBeenCalledWith({
      method: "upi",
      amountPaise: 10_050,
      upiRef: "123456789012",
      note: "GPay",
    });
  });

  it("rejects an amount over the suggestion and a malformed UTR", async () => {
    const onConfirm = vi.fn(async () => {});
    render(
      <MarkPaidDialog settlement={settlement} onConfirm={onConfirm} onClose={() => {}} />,
    );

    fireEvent.change(screen.getByLabelText(/amount paid/i), {
      target: { value: "301" },
    });
    fireEvent.click(screen.getByRole("button", { name: /mark as paid/i }));
    expect(await screen.findByText(/cannot exceed/i)).not.toBeNull();

    fireEvent.change(screen.getByLabelText(/amount paid/i), {
      target: { value: "100" },
    });
    fireEvent.change(screen.getByLabelText(/utr/i), { target: { value: "123" } });
    fireEvent.click(screen.getByRole("button", { name: /mark as paid/i }));
    expect(await screen.findByText(/12 digits/i)).not.toBeNull();
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
