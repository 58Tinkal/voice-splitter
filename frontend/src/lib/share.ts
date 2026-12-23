import { copyText } from "./clipboard";

export type ShareOutcome = "shared" | "copied" | "whatsapp";

interface ShareDependencies {
  share?: ((data: ShareData) => Promise<void>) | null;
  copy?: (value: string) => Promise<boolean>;
  open?: (url: string) => void;
}

/**
 * Share text with the native sheet when the browser supports it, otherwise
 * copy it, otherwise open WhatsApp with the text prefilled.
 */
export async function shareSummary(
  text: string,
  title: string,
  dependencies: ShareDependencies = {},
): Promise<ShareOutcome> {
  const share =
    dependencies.share ??
    (typeof navigator !== "undefined" && typeof navigator.share === "function"
      ? navigator.share.bind(navigator)
      : null);
  if (share) {
    try {
      await share({ title, text });
      return "shared";
    } catch (caught) {
      if ((caught as { name?: string } | null)?.name === "AbortError") {
        // The user closed the native sheet: nothing more to do.
        return "shared";
      }
      // Any other failure falls back to clipboard/WhatsApp.
    }
  }

  const copy = dependencies.copy ?? copyText;
  if (await copy(text)) {
    return "copied";
  }

  const open =
    dependencies.open ??
    ((url: string) => {
      window.open(url, "_blank", "noopener,noreferrer");
    });
  open(`https://wa.me/?text=${encodeURIComponent(text)}`);
  return "whatsapp";
}
