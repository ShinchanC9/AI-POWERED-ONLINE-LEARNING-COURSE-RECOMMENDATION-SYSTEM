import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { vi } from "vitest";
import { routes } from "../App";
import { AuthProvider } from "../auth/AuthContext";

type Handler = (init: RequestInit & { url: string }) => unknown;

/** Route fetch calls by "METHOD path" (query string ignored unless the key has one). Unmatched calls 404. */
export function mockFetch(handlers: Record<string, Handler | object>) {
  const fn = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    const method = (init.method ?? "GET").toUpperCase();
    const path = url.split("?")[0];
    const h = handlers[`${method} ${url}`] ?? handlers[`${method} ${path}`];
    if (h === undefined) return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    const out = typeof h === "function" ? await (h as Handler)({ ...init, url }) : h;
    if (out instanceof Response) return out;
    return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

export const anon = { authenticated: false, user: null };
export const learner = { id: 2, email: "ana@example.org", display_name: "Ana", role: "learner", preferred_level: null, interests: [] };
export const admin = { ...learner, id: 1, email: "root@example.org", display_name: "Root", role: "admin" };

export function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const utils = render(<AuthProvider><RouterProvider router={router} /></AuthProvider>);
  return { router, ...utils };
}
