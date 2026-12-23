/**
 * Browser microphone helpers.
 *
 * The browser alone decides whether a page may use the microphone: code can
 * never grant the permission. These helpers only detect situations where the
 * page cannot even ask (in-app browsers) so the UI can guide the user instead.
 */

const IN_APP_BROWSERS: Array<{ name: string; pattern: RegExp }> = [
  { name: "Instagram", pattern: /Instagram/i },
  { name: "Facebook", pattern: /(FBAN|FBAV|FB_IAB)/i },
  { name: "WhatsApp", pattern: /WhatsApp/i },
  { name: "LinkedIn", pattern: /LinkedIn/i },
  { name: "Snapchat", pattern: /Snapchat/i },
  { name: "X / Twitter", pattern: /\bTwitter\b/i },
];

/** Name of the in-app browser wrapping the page, or null for a normal browser. */
export function inAppBrowserName(userAgent: string): string | null {
  for (const browser of IN_APP_BROWSERS) {
    if (browser.pattern.test(userAgent)) {
      return browser.name;
    }
  }
  return null;
}
