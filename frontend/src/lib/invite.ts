const GROUP_ID_PATTERN = /^[A-Za-z0-9_-]{1,100}$/;

export function parseInviteGroupId(search: string): string | null {
  const raw = new URLSearchParams(search).get("group");
  const value = raw?.trim();
  if (!value || !GROUP_ID_PATTERN.test(value)) {
    return null;
  }
  return value;
}

export function buildInviteUrl(groupId: string, currentHref: string): string {
  const url = new URL(currentHref);
  url.search = "";
  url.hash = "";
  url.searchParams.set("group", groupId);
  return url.toString();
}

export function stripInviteFromUrl(href: string): string {
  const url = new URL(href);
  url.searchParams.delete("group");
  const search = url.searchParams.toString();
  return `${url.pathname}${search ? `?${search}` : ""}${url.hash}`;
}

export function readInviteGroupId(): string | null {
  if (typeof window === "undefined") {
    return null;
  }
  return parseInviteGroupId(window.location.search);
}

export function hasRawInviteParam(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  return new URLSearchParams(window.location.search).has("group");
}

export function clearInviteFromUrl(): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    const next = stripInviteFromUrl(window.location.href);
    if (next !== current) {
      window.history.replaceState(window.history.state, "", next);
    }
  } catch {
    // URL cleanup is cosmetic; joining/opening the group must still succeed.
  }
}

export async function copyTextToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to the legacy copy path when permissions block the API.
    }
  }
  if (typeof document === "undefined") {
    return false;
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.top = "0";
  textarea.style.left = "-9999px";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  try {
    textarea.focus();
    textarea.select();
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    document.body.removeChild(textarea);
  }
}
