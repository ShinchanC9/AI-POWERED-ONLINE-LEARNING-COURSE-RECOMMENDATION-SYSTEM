import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { anon, mockFetch, renderAt } from "./helpers";

const card = (slug: string, title: string) => ({
  slug, title, provider: "Uni", difficulty: "Beginner", rating: 4.7, url: `https://www.coursera.org/learn/${slug}`,
  domain: "Data Science", category: "Data Analysis", n_reviews: 120, share_positive: 0.9,
});
const recs = {
  items: [
    { course: card("py-data", "Python for Data"), score: 0.8, components: { relevance: 0.9, quality: 0.8, sentiment: 0.9, level: 1 },
      reasons: ["Covers python and pandas"], matched_skills: ["python"] },
    { course: card("sql-basics", "SQL Basics"), score: 0.6, components: { relevance: 0.6, quality: 0.7, sentiment: 0.8, level: 1 },
      reasons: ["Introduces databases"], matched_skills: [] },
  ],
  meta: { retrieval: "hybrid", retrieval_version: "v1", sentiment_source: "model", explanation_source: "template", latency_ms: 60 },
};

describe("recommendations page", () => {
  it("shows ranked results first, then swaps in validated AI explanations", async () => {
    let releaseExplain!: () => void;
    const gate = new Promise<void>((r) => { releaseExplain = r; });
    document.cookie = "csrf_token=t; path=/";
    const fetch = mockFetch({
      "GET /api/auth/session": anon,
      "POST /api/recommendations": recs,
      "POST /api/recommendations/explain": async () => {
        await gate;
        return {
          summary: null,
          items: [
            { slug: "py-data", explanation: "A good fit: it teaches python with pandas.", source: "llm" },
            { slug: "sql-basics", explanation: "Introduces databases.", source: "template" },
          ],
          meta: { explanation_source: "mixed", model: "qwen3.5:4b", latency_ms: 4000, cached: false, validation: { rejected: ["sql-basics"], codes: [] } },
        };
      },
    });
    renderAt("/recommend?q=python%20data");

    expect(await screen.findByText("Covers python and pandas")).toBeInTheDocument();
    expect(screen.getByText(/Writing AI explanations/)).toBeInTheDocument();
    releaseExplain();

    expect(await screen.findByText("A good fit: it teaches python with pandas.")).toBeInTheDocument();
    expect(screen.queryByText("Covers python and pandas")).not.toBeInTheDocument();
    const items = screen.getAllByRole("listitem").filter((li) => li.closest(".rec-list") === li.parentElement);
    expect(within(items[0]).getByText("AI-written")).toBeInTheDocument();
    expect(within(items[1]).getByText("Standard")).toBeInTheDocument();

    const explainCall = fetch.mock.calls.find(([u]) => u === "/api/recommendations/explain")!;
    expect(JSON.parse(String((explainCall[1] as RequestInit).body))).toEqual({ query: "python data", slugs: ["py-data", "sql-basics"] });
  });

  it("keeps the standard reasons when the AI step fails", async () => {
    document.cookie = "csrf_token=t; path=/";
    mockFetch({
      "GET /api/auth/session": anon,
      "POST /api/recommendations": recs,
      "POST /api/recommendations/explain": () => new Response("{}", { status: 503 }),
    });
    renderAt("/recommend?q=python%20data");
    await screen.findByText(/AI explanations unavailable/);
    expect(screen.getByText("Covers python and pandas")).toBeInTheDocument();
  });
});

describe("course page", () => {
  it("renders review text as plain text, never as markup", async () => {
    const evil = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=2</script>Great course';
    mockFetch({
      "GET /api/auth/session": anon,
      "GET /api/courses/py-data": {
        ...card("py-data", "Python for Data"), description: "Learn <b>things</b>", difficulty_rank: 1, rating_status: "rated",
        is_active: true, has_encoding_loss: false, domain_slug: "data-science", category_slug: "data-analysis", skills: ["python"],
        reviews: { n_reviews: 1, avg_stars: 5, stars: { "5": 1 } }, saved: false,
      },
      "GET /api/courses/py-data/similar": { items: [], meta: recs.meta },
      "GET /api/courses/py-data/reviews": { items: [{ id: "r1", text: evil, rating: 5, language: "en", star_sentiment: "positive", model_sentiment: "positive", confidence: 0.98 }], total: 1, page: 1, page_size: 8 },
    });
    const { container } = renderAt("/courses/py-data");
    await screen.findByText(evil);
    await waitFor(() => expect(container.querySelector(".review")).not.toBeNull());
    expect(container.querySelector(".review img, .review script")).toBeNull();
    expect(container.querySelector(".description b")).toBeNull();
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined();
  });

  it("links out only to Coursera course pages", async () => {
    mockFetch({
      "GET /api/auth/session": anon,
      "GET /api/courses/bad": {
        ...card("bad", "Bad link"), url: "javascript:alert(1)", description: "", difficulty_rank: null, rating_status: "unrated",
        is_active: true, has_encoding_loss: false, domain_slug: null, category_slug: null, skills: [],
        reviews: { n_reviews: 0 }, saved: false,
      },
      "GET /api/courses/bad/similar": { items: [], meta: recs.meta },
      "GET /api/courses/bad/reviews": { items: [], total: 0, page: 1, page_size: 8 },
    });
    const { container } = renderAt("/courses/bad");
    await screen.findByRole("heading", { name: "Bad link" });
    expect(container.querySelector('a[href^="javascript"]')).toBeNull();
  });
});
