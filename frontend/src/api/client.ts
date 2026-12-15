// Thin fetch wrapper for the course API.
// - Same-origin requests only (the dev server proxies /api), cookies sent automatically.
// - Unsafe methods carry the CSRF token from the csrf_token cookie (signed double-submit).
// - Errors become ApiError with a user-presentable message; raw server text is never rendered as HTML.

export class ApiError extends Error {
  status: number;
  fieldErrors: Record<string, string>;
  retryAfter?: number;

  constructor(status: number, message: string, fieldErrors: Record<string, string> = {}, retryAfter?: number) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
    this.retryAfter = retryAfter;
  }
}

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
let csrfPromise: Promise<string> | null = null;

function readCookie(name: string): string | null {
  for (const part of document.cookie.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return decodeURIComponent(v.join("="));
  }
  return null;
}

async function csrfToken(): Promise<string> {
  const existing = readCookie("csrf_token");
  if (existing) return existing;
  csrfPromise ??= fetch("/api/auth/csrf", { credentials: "same-origin" })
    .then((r) => r.json())
    .then((d: { csrf_token: string }) => d.csrf_token)
    .finally(() => {
      csrfPromise = null;
    });
  return csrfPromise;
}

function messageFor(status: number, detail: unknown): { message: string; fields: Record<string, string> } {
  const fields: Record<string, string> = {};
  if (Array.isArray(detail)) {
    for (const e of detail as { loc?: unknown[]; msg?: string }[]) {
      const loc = (e.loc ?? []).filter((x) => x !== "body");
      const key = String(loc[loc.length - 1] ?? "form");
      fields[key] = (e.msg ?? "Invalid value").replace(/^Value error, /, "");
    }
    return { message: "Please check the highlighted fields.", fields };
  }
  if (typeof detail === "string") return { message: detail, fields };
  const generic: Record<number, string> = {
    401: "Please sign in to continue.",
    403: "You are not allowed to do that.",
    404: "Not found.",
    413: "That request is too large.",
    429: "Too many requests - please wait a moment.",
  };
  return { message: generic[status] ?? "Something went wrong. Please try again.", fields };
}

export async function api<T>(path: string, options: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (UNSAFE.has(method)) headers["X-CSRF-Token"] = await csrfToken();

  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers,
      credentials: "same-origin",
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      signal: options.signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError(0, "Cannot reach the server. Is the API running?");
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const { message, fields } = messageFor(res.status, (data as { detail?: unknown }).detail);
    const retry = Number(res.headers.get("Retry-After")) || undefined;
    throw new ApiError(res.status, message, fields, retry);
  }
  return data as T;
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

// Course links come from the catalogue; only Coursera course URLs are ever rendered as links.
export function safeCourseUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "https:" && u.hostname === "www.coursera.org" && u.pathname.startsWith("/learn/")
      ? u.toString()
      : null;
  } catch {
    return null;
  }
}
