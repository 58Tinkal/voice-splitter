export interface SavedGroup {
  id: string;
  name: string;
  lastOpenedAt: number;
}

const SAVED_GROUPS_KEY = "voice-splitter:saved-groups:v1";
const ACTIVE_GROUP_KEY = "voice-splitter:active-group:v1";

function getStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function isSavedGroup(value: unknown): value is SavedGroup {
  if (!value || typeof value !== "object") {
    return false;
  }
  const record = value as Record<string, unknown>;
  return (
    typeof record.id === "string" &&
    typeof record.name === "string" &&
    typeof record.lastOpenedAt === "number"
  );
}

export function loadSavedGroups(): SavedGroup[] {
  const storage = getStorage();
  if (!storage) {
    return [];
  }
  try {
    const raw = storage.getItem(SAVED_GROUPS_KEY);
    if (!raw) {
      return [];
    }
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter(isSavedGroup);
  } catch {
    return [];
  }
}

export function saveSavedGroups(groups: SavedGroup[]): void {
  try {
    getStorage()?.setItem(SAVED_GROUPS_KEY, JSON.stringify(groups));
  } catch {
    // Storage can be full or disabled (private mode); the app still works in memory.
  }
}

export function mergeSavedGroup(groups: SavedGroup[], entry: SavedGroup): SavedGroup[] {
  const rest = groups.filter((group) => group.id !== entry.id);
  return [entry, ...rest];
}

export function loadActiveGroupId(): string | null {
  try {
    const value = getStorage()?.getItem(ACTIVE_GROUP_KEY);
    return value && value.trim() ? value : null;
  } catch {
    return null;
  }
}

export function saveActiveGroupId(groupId: string | null): void {
  try {
    const storage = getStorage();
    if (!storage) {
      return;
    }
    if (groupId) {
      storage.setItem(ACTIVE_GROUP_KEY, groupId);
    } else {
      storage.removeItem(ACTIVE_GROUP_KEY);
    }
  } catch {
    // Ignore storage failures; active group is a convenience cache.
  }
}
