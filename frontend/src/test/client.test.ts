import { describe, expect, it, vi } from "vitest";
import { ApiError, api, qs, safeCourseUrl } from "../api/client";
import { safeNext } from "../pages/Auth";
import { mockFetch } from "./helpers";

describe("api client", () => {
  it("sends the CSRF cookie value as a header on unsafe requests only", async () => {
    document.cookie = "csrf_token=tok123; path=/";
    const fetch = mockFetch({ "POST /api/x": { ok: 1 }, "GET /api/y": { ok: 2 } });
    await api("/api/x", { method: "POST", body: { a: 1 } });
    await api("/api/y");
    const post = fetch.mock.calls[0][1] as RequestInit;
    expect((post.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
    expect(post.credentials).toBe("same-origin");
    expect(post.body).toBe('{"a":1}');
    const get = fetch.mock.calls[1][1] as RequestInit;
    expect((get.headers as Record<string, string>)["X-CSRF-Token"]).toBeUndefined();
  });

  it("fetches a CSRF token when the cookie is missing", async () => {
    const fetch = mockFetch({ "GET /api/auth/csrf": { csrf_token: "fresh" }, "DELETE /api/me/saved/a": new Response(null, { status: 204 }) });
    await expect(api("/api/me/saved/a", { method: "DELETE" })).resolves.toBeUndefined();
    expect(fetch.mock.calls[0][0]).toBe("/api/auth/csrf");
    expect(((fetch.mock.calls[1][1] as RequestInit).headers as Record<string, string>)["X-CSRF-Token"]).toBe("fresh");
  });

  it("turns validation errors into field errors", async () => {
    mockFetch({ "GET /api/z": () => new Response(JSON.stringify({ detail: [{ loc: ["body", "password"], msg: "Value error, Password is too short" }] }), { status: 422 }) });
    const err = (await api("/api/z").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.fieldErrors).toEqual({ password: "Password is too short" });
  });

  it("uses a generic message and Retry-After for rate limits", async () => {
    mockFetch({ "GET /api/z": () => new Response("{}", { status: 429, headers: { "Retry-After": "12" } }) });
    const err = (await api("/api/z").catch((e: unknown) => e)) as ApiError;
    expect(err.message).toMatch(/too many requests/i);
    expect(err.retryAfter).toBe(12);
  });

  it("reports network failures as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const err = (await api("/api/z").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
  });

  it("builds query strings without empty values", () => {
    expect(qs({ a: "x y", b: "", c: null, d: 0, e: undefined })).toBe("?a=x+y&d=0");
    expect(qs({})).toBe("");
  });
});

describe("safeCourseUrl", () => {
  it.each([
    ["https://www.coursera.org/learn/python", "https://www.coursera.org/learn/python"],
    ["http://www.coursera.org/learn/python", null],
    ["https://www.coursera.org.evil.com/learn/x", null],
    ["https://evil.com/?https://www.coursera.org/learn/x", null],
    ["javascript:alert(1)", null],
    ["https://www.coursera.org/browse", null],
    ["", null],
    [null, null],
  ])("%s -> %s", (input, expected) => {
    expect(safeCourseUrl(input)).toBe(expected);
  });
});

describe("safeNext", () => {
  it.each([
    ["/dashboard", "/dashboard"],
    ["/courses/x?y=1", "/courses/x?y=1"],
    ["//evil.com", "/dashboard"],
    ["/\\evil.com", "/dashboard"],
    ["https://evil.com", "/dashboard"],
    ["/a\nb", "/dashboard"],
    [null, "/dashboard"],
  ])("%s -> %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});
