import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { admin, anon, learner, mockFetch, renderAt } from "./helpers";

describe("route guards", () => {
  it("sends signed-out visitors from the dashboard to sign in, keeping the destination", async () => {
    mockFetch({ "GET /api/auth/session": anon });
    const { router } = renderAt("/dashboard");
    await screen.findByRole("heading", { name: "Sign in" });
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search).toBe("?next=%2Fdashboard");
  });

  it("does not show the admin area to learners", async () => {
    const fetch = mockFetch({ "GET /api/auth/session": { authenticated: true, user: learner } });
    renderAt("/admin");
    await screen.findByRole("heading", { name: "Not allowed" });
    expect(fetch.mock.calls.some(([u]) => String(u).startsWith("/api/admin"))).toBe(false);
  });

  it("shows the admin area to administrators", async () => {
    mockFetch({
      "GET /api/auth/session": { authenticated: true, user: admin },
      "GET /api/admin/overview": {
        users: [{ role: "admin", is_active: true, n: 1 }, { role: "learner", is_active: true, n: 3 }],
        active_sessions: 2, saved_courses: 5, recommendations_7d: [], latest_run: null,
        recommender: { retrieval: "hybrid", sentiment_source: "model", courses: 3424, load_error: null },
        llm: { provider: "ollama", model: "qwen3.5:4b", available: false, prompt_version: "v" },
      },
    });
    renderAt("/admin");
    await screen.findByRole("heading", { name: "Administration" });
    await waitFor(() => expect(screen.getByText("3,424")).toBeInTheDocument());
    expect(screen.getByText(/standard explanations in use/)).toBeInTheDocument();
  });

  it("renders a not-found page for unknown paths", async () => {
    mockFetch({ "GET /api/auth/session": anon });
    renderAt("/nope");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
