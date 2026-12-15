import { describe, expect, it } from "vitest";

import { detectLocale, msg } from "./i18n";

describe("i18n", () => {
  it("translates a plain key in both languages", () => {
    expect(msg("status.done", {}, "es")).toBe("listo.");
    expect(msg("status.done", {}, "en")).toBe("done.");
  });

  it("fills placeholders", () => {
    expect(msg("card.comments", { n: 3 }, "es")).toBe("3 comentarios");
    expect(msg("card.comments", { n: 3 }, "en")).toBe("3 comments");
  });

  it("falls back to Spanish for an unknown key", () => {
    expect(msg("no.such.key" as never, {}, "en")).toBe("no.such.key");
  });

  it("picks a known locale", () => {
    expect(["es", "en"]).toContain(detectLocale());
  });
});
