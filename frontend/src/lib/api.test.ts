import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, API_URL, BASE_PATH, checkHealth, fetchSnapshot, recommend } from "./api";

function jsonResponse(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api module", () => {
  it("keeps the configured base path with one trailing slash", () => {
    expect(BASE_PATH.endsWith("/")).toBe(true);
    expect(API_URL.endsWith("/")).toBe(false);
  });

  it("sends the payload as JSON and returns the body", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, { recommendations: [] }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await recommend({ skills: "python", limit: 3, locale: "en" });

    expect(result.recommendations).toEqual([]);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${API_URL}/api/recommend`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toMatchObject({ skills: "python", locale: "en" });
  });

  it("throws an ApiError with the status and Retry-After", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(429, { detail: "límite diario" }, { "Retry-After": "120" }),
      ),
    );

    const error = await recommend({ skills: "python" }).catch((err: unknown) => err);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(429);
    expect((error as ApiError).retryAfter).toBe(120);
    expect((error as ApiError).message).toBe("límite diario");
  });

  it("returns null for a missing snapshot", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("not found", { status: 404 })));

    await expect(fetchSnapshot()).resolves.toBeNull();
  });

  it("reports a healthy API only when the status is ok", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response("{}", { status: 200 }))
      .mockResolvedValueOnce(new Response("", { status: 503 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(checkHealth()).resolves.toBe(true);
    await expect(checkHealth()).resolves.toBe(false);
  });
});
