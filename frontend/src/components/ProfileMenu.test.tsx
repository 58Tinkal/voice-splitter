// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { User } from "../types";
import { ProfileMenu } from "./ProfileMenu";

const user: User = {
  id: "user-1",
  email: "tinkal@example.com",
  name: "Tinkal Kumar",
  created_at: "2026-12-23T10:00:00Z",
};

afterEach(cleanup);

describe("ProfileMenu", () => {
  it("shows the logged-in user's initials and first name", () => {
    render(<ProfileMenu user={user} onLogout={() => {}} />);

    const button = screen.getByRole("button", { name: "Account menu for Tinkal Kumar" });
    expect(button.textContent).toContain("TK");
    expect(button.textContent).toContain("Tinkal");
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("falls back to the email local part when the name is absent", () => {
    render(<ProfileMenu user={{ ...user, name: "" }} onLogout={() => {}} />);

    const button = screen.getByRole("button", { name: "Account menu for tinkal" });
    expect(button.textContent).toContain("TI");
    expect(button.textContent).toContain("tinkal");
  });

  it("opens the popover with the full identity and signs out", () => {
    const onLogout = vi.fn();
    render(<ProfileMenu user={user} linkedMemberName="Rahul" onLogout={onLogout} />);

    fireEvent.click(screen.getByRole("button", { name: "Account menu for Tinkal Kumar" }));

    expect(screen.getByText("Tinkal Kumar")).not.toBeNull();
    expect(screen.getByText("tinkal@example.com")).not.toBeNull();
    expect(screen.getByText("Signed in")).not.toBeNull();
    expect(screen.getByText("Member: Rahul")).not.toBeNull();

    fireEvent.click(screen.getByRole("menuitem", { name: /sign out/i }));
    expect(onLogout).toHaveBeenCalledTimes(1);
  });

  it("closes on Escape and on an outside click", () => {
    render(<ProfileMenu user={user} onLogout={() => {}} />);
    const button = screen.getByRole("button", { name: "Account menu for Tinkal Kumar" });

    fireEvent.click(button);
    expect(screen.queryByText("tinkal@example.com")).not.toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText("tinkal@example.com")).toBeNull();

    fireEvent.click(button);
    expect(screen.queryByText("tinkal@example.com")).not.toBeNull();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByText("tinkal@example.com")).toBeNull();
  });
});
