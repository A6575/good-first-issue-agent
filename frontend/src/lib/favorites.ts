/**
 * Local-only saved issues store backed by `localStorage` ($0/month, no login).
 */

import type { Recommendation } from "./api";

export type FavoriteStatus = "saved" | "working";

export type FavoriteEntry = Recommendation & {
  saved_at: string;
  status: FavoriteStatus;
  why_es?: string;
};

const STORAGE_KEY = "gfi-favorites";

function canUseStorage(): boolean {
  try {
    return typeof localStorage !== "undefined";
  } catch {
    return false;
  }
}

export function loadFavorites(): FavoriteEntry[] {
  if (!canUseStorage()) return [];
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is FavoriteEntry =>
        typeof item === "object" &&
        item !== null &&
        typeof (item as FavoriteEntry).issue_id === "number" &&
        typeof (item as FavoriteEntry).url === "string" &&
        typeof (item as FavoriteEntry).title === "string",
    );
  } catch {
    return [];
  }
}

function persist(entries: FavoriteEntry[]): void {
  if (!canUseStorage()) return;
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(entries));
  } catch {
    /* quota exceeded or blocked storage: fail silently */
  }
}

export function getFavoriteStatus(issueId: number): FavoriteStatus | null {
  const found = loadFavorites().find((entry) => entry.issue_id === issueId);
  return found ? found.status : null;
}

export function upsertFavorite(
  item: Recommendation & { why_es?: string },
  status: FavoriteStatus = "saved",
): FavoriteEntry[] {
  const entries = loadFavorites().filter((entry) => entry.issue_id !== item.issue_id);
  const next: FavoriteEntry[] = [
    {
      ...item,
      status,
      saved_at: new Date().toISOString(),
    },
    ...entries,
  ];
  persist(next);
  return next;
}

export function removeFavorite(issueId: number): FavoriteEntry[] {
  const next = loadFavorites().filter((entry) => entry.issue_id !== issueId);
  persist(next);
  return next;
}

/** Cycle: none -> saved -> working -> removed. */
export function cycleFavorite(item: Recommendation & { why_es?: string }): {
  status: FavoriteStatus | null;
  entries: FavoriteEntry[];
} {
  const current = getFavoriteStatus(item.issue_id);
  if (current === null) {
    return { status: "saved", entries: upsertFavorite(item, "saved") };
  }
  if (current === "saved") {
    return { status: "working", entries: upsertFavorite(item, "working") };
  }
  return { status: null, entries: removeFavorite(item.issue_id) };
}
