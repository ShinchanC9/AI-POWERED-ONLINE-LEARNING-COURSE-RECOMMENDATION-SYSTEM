import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api/client";
import { LEVELS, type ExplainResponse, type Level, type RecommendationsResponse } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { CourseCard } from "../components/CourseCard";
import { SaveButton } from "../components/SaveButton";
import { ErrorBox, Loading, SourceBadge } from "../components/ui";

const COMPONENT_LABELS: Record<string, string> = {
  relevance: "Match with your request",
  quality: "Rating (adjusted for number of reviews)",
  sentiment: "Review sentiment",
  level: "Level fit",
};

type ExplainState = { status: "idle" | "loading" | "done" | "failed"; data?: ExplainResponse };

export function RecommendPage() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState(params.get("q") ?? "");
  const [level, setLevel] = useState<string>(params.get("level") ?? "");
  const [result, setResult] = useState<RecommendationsResponse | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [explain, setExplain] = useState<ExplainState>({ status: "idle" });
  const runId = useRef(0);

  // Default the level to the learner's saved preference.
  useEffect(() => {
    if (!params.get("level") && user?.preferred_level) setLevel(String(user.preferred_level));
  }, [user, params]);

  const run = async (q: string, lvl: string) => {
    const id = ++runId.current;
    setLoading(true);
    setError(null);
    setExplain({ status: "idle" });
    const body = { query: q, k: 8, ...(lvl ? { level: Number(lvl) as Level } : {}) };
    try {
      const rec = await api<RecommendationsResponse>("/api/recommendations", { method: "POST", body });
      if (id !== runId.current) return;
      setResult(rec);
      setLoading(false);
      if (rec.items.length === 0) return;
      // Second step: ask the local LLM to word the explanations. Results are already on screen.
      setExplain({ status: "loading" });
      try {
        const ex = await api<ExplainResponse>("/api/recommendations/explain", {
          method: "POST",
          body: { query: q, ...(lvl ? { level: Number(lvl) } : {}), slugs: rec.items.map((i) => i.course.slug) },
        });
        if (id === runId.current) setExplain({ status: "done", data: ex });
      } catch {
        if (id === runId.current) setExplain({ status: "failed" });
      }
    } catch (e) {
      if (id === runId.current) {
        setError(e);
        setResult(null);
        setLoading(false);
      }
    }
  };

  // Run automatically when arriving with ?q= (from the landing page or a shared link).
  useEffect(() => {
    const q = params.get("q");
    if (q && q.trim().length >= 3) void run(q, params.get("level") ?? (user?.preferred_level ? String(user.preferred_level) : ""));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (q.length < 3) return;
    setParams(level ? { q, level } : { q });
  };

  const explanations = new Map(explain.data?.items.map((i) => [i.slug, i]) ?? []);

  return (
    <div className="page">
      <h1>AI course recommendations</h1>
      <p className="muted">Describe what you want to learn. Results are ranked from course content, ratings, review sentiment and your level.</p>

      <form className="card recommend-form" onSubmit={submit}>
        <label htmlFor="rq">What do you want to learn?</label>
        <textarea id="rq" rows={2} maxLength={300} value={query} onChange={(e) => setQuery(e.target.value)}
          placeholder="e.g. I know some Excel and want to move into data analysis with Python" />
        <div className="form-row">
          <label htmlFor="rl">Your level</label>
          <select id="rl" value={level} onChange={(e) => setLevel(e.target.value)}>
            <option value="">Any level</option>
            {LEVELS.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
          </select>
          <span className="char-count muted">{query.length}/300</span>
          <button className="btn primary" type="submit" disabled={query.trim().length < 3 || loading}>
            {loading ? "Finding courses…" : "Recommend"}
          </button>
        </div>
      </form>

      <ErrorBox error={error} />
      {loading && <Loading label="Finding courses" />}

      {result && !loading && (
        <div className="results">
          {result.items.length === 0 ? (
            <p className="empty">No courses matched that request. Try different words or fewer details.</p>
          ) : (
            <>
              <div className="results-head">
                <span className="muted">
                  {result.items.length} courses · ranked in {result.meta.latency_ms} ms
                  {result.meta.retrieval === "fulltext_fallback" && " · basic keyword search (AI index unavailable)"}
                </span>
                <ExplainStatus state={explain} />
              </div>
              {explain.data?.summary && (
                <div className="ai-summary" aria-live="polite">
                  <SourceBadge source="llm" model={explain.data.meta.model} />
                  <p>{explain.data.summary}</p>
                </div>
              )}
              <ol className="rec-list">
                {result.items.map((r, i) => {
                  const ex = explanations.get(r.course.slug);
                  return (
                    <li key={r.course.slug}>
                      <CourseCard course={r.course} footer={<SaveButton slug={r.course.slug} />}>
                        <div className="why">
                          <div className="why-head">
                            <span className="rank">#{i + 1}</span>
                            <span>Why this course</span>
                            {ex && <SourceBadge source={ex.source} model={explain.data?.meta.model} />}
                          </div>
                          {ex ? <p>{ex.explanation}</p> : (
                            <ul className="reasons">{r.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
                          )}
                          {r.matched_skills.length > 0 && (
                            <div className="chips small">
                              {r.matched_skills.map((s) => <span key={s} className="chip static">{s}</span>)}
                            </div>
                          )}
                          <details>
                            <summary>Score breakdown</summary>
                            <dl className="breakdown">
                              {Object.entries(r.components).map(([k, v]) => (
                                <div key={k}>
                                  <dt>{COMPONENT_LABELS[k] ?? k}</dt>
                                  <dd>
                                    <span className="meter" aria-hidden="true"><span style={{ width: `${Math.round(v * 100)}%` }} /></span>
                                    {Math.round(v * 100)}%
                                  </dd>
                                </div>
                              ))}
                            </dl>
                            <p className="muted small-text">Overall score {r.score.toFixed(2)} = 70% match + 15% rating + 10% sentiment + 5% level.</p>
                          </details>
                        </div>
                      </CourseCard>
                    </li>
                  );
                })}
              </ol>
            </>
          )}
        </div>
      )}
    </div>
  );
}

function ExplainStatus({ state }: { state: ExplainState }) {
  if (state.status === "loading") {
    return <span className="explain-status" role="status"><span className="spinner small" aria-hidden="true" /> Writing AI explanations…</span>;
  }
  if (state.status === "failed") return <span className="explain-status muted">AI explanations unavailable - showing standard reasons</span>;
  if (state.status === "done" && state.data) {
    const m = state.data.meta;
    const label = m.explanation_source === "template" ? "AI model unavailable - showing standard reasons"
      : m.explanation_source === "mixed" ? "Some AI texts failed our fact checks and were replaced"
      : `AI explanations checked against course data${m.cached ? " (cached)" : ` · ${(m.latency_ms / 1000).toFixed(1)} s`}`;
    return <span className="explain-status muted">{label}</span>;
  }
  return null;
}
