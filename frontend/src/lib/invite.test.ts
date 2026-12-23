import { describe, expect, it } from "vitest";

import { buildInviteUrl, parseInviteGroupId, stripInviteFromUrl } from "./invite";

describe("invite link helpers", () => {
  it("parses valid group invite ids and ignores malformed params", () => {
    expect(parseInviteGroupId("?group=123e4567-e89b-12d3-a456-426614174000")).toBe(
      "123e4567-e89b-12d3-a456-426614174000",
    );
    expect(parseInviteGroupId("?foo=1&group=group_1")).toBe("group_1");
    expect(parseInviteGroupId("")).toBeNull();
    expect(parseInviteGroupId("?group=")).toBeNull();
    expect(parseInviteGroupId("?group=bad%20id")).toBeNull();
    expect(parseInviteGroupId("?group=%3Cscript%3E")).toBeNull();
    expect(parseInviteGroupId(`?group=${"x".repeat(101)}`)).toBeNull();
  });

  it("builds an invite URL on the current path without unrelated params or hash", () => {
    expect(
      buildInviteUrl("group-1", "https://split.example.com/app?foo=1#section"),
    ).toBe("https://split.example.com/app?group=group-1");
  });

  it("removes only the group invite param and preserves the rest of the URL", () => {
    expect(stripInviteFromUrl("https://split.example.com/?foo=1&group=abc&bar=2#x")).toBe(
      "/?foo=1&bar=2#x",
    );
    expect(stripInviteFromUrl("https://split.example.com/?group=abc")).toBe("/");
    expect(stripInviteFromUrl("https://split.example.com/app?group=abc")).toBe("/app");
  });
});
