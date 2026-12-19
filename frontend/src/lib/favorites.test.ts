import { beforeEach, describe, expect, it } from "vitest";
import { starRangeBounds, type Recommendation } from "./api";
import {
  cycleFavorite,
  getFavoriteStatus,
  loadFavorites,
  removeFavorite,
  upsertFavorite,
} from "./favorites";

const sample: Recommendation = {
  issue_id: 42,
  title: "Add unit test",
  url: "https://github.com/org/repo/issues/42",
  repo_full_name: "org/repo",
  language: "Python",
  comments_count: 1,
  labels: ["good first issue"],
  why: "Good match",
  from_cache: false,
  stargazers_count: 1200,
};

function makeMemoryStorage(): Storage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    clear() {
      map.clear();
    },
    getItem(key: string) {
      return map.get(key) ?? null;
    },
    key(index: number) {
      return Array.from(map.keys())[index] ?? null;
    },
    removeItem(key: string) {
      map.delete(key);
    },
    setItem(key: string, value: string) {
      map.set(key, value);
    },
  };
}

describe("favorites store", () => {
  beforeEach(() => {
    Object.defineProperty(globalThis, "localStorage", {
      value: makeMemoryStorage(),
      configurable: true,
    });
  });

  it("cycles none -> saved -> working -> removed", () => {
    expect(getFavoriteStatus(42)).toBeNull();

    expect(cycleFavorite(sample).status).toBe("saved");
    expect(getFavoriteStatus(42)).toBe("saved");

    expect(cycleFavorite(sample).status).toBe("working");
    expect(getFavoriteStatus(42)).toBe("working");

    expect(cycleFavorite(sample).status).toBeNull();
    expect(loadFavorites()).toEqual([]);
  });

  it("handles corrupted JSON gracefully", () => {
    localStorage.setItem("gfi-favorites", "{not-json");
    expect(loadFavorites()).toEqual([]);
  });

  it("updates and removes favorites", () => {
    upsertFavorite(sample, "saved");
    expect(loadFavorites()).toHaveLength(1);
    removeFavorite(42);
    expect(loadFavorites()).toHaveLength(0);
  });
});

describe("starRangeBounds", () => {
  it("maps ranges to GitHub star bounds", () => {
    expect(starRangeBounds("")).toEqual({});
    expect(starRangeBounds("small")).toEqual({ max_stars: 500 });
    expect(starRangeBounds("medium")).toEqual({ min_stars: 500, max_stars: 5000 });
    expect(starRangeBounds("large")).toEqual({ min_stars: 5000 });
  });
});
