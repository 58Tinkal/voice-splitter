import { describe, expect, it } from "vitest";

import { inAppBrowserName } from "./mic";

const CHROME_MAC =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const SAFARI_IPHONE =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";

describe("inAppBrowserName", () => {
  it("returns null for normal browsers", () => {
    expect(inAppBrowserName(CHROME_MAC)).toBeNull();
    expect(inAppBrowserName(SAFARI_IPHONE)).toBeNull();
    expect(inAppBrowserName("")).toBeNull();
  });

  it("detects in-app browsers that commonly block the microphone", () => {
    expect(
      inAppBrowserName(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 349.0.0.0",
      ),
    ).toBe("Instagram");
    expect(
      inAppBrowserName(
        "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Mobile Safari/537.36 [FBAN/FB4A;FBAV/460.0.0.0]",
      ),
    ).toBe("Facebook");
    expect(
      inAppBrowserName(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) WhatsApp/2.25.1 Mobile",
      ),
    ).toBe("WhatsApp");
    expect(
      inAppBrowserName(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) LinkedInApp/9.30",
      ),
    ).toBe("LinkedIn");
  });
});
