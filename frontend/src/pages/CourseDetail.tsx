import { ViewTransition, useState } from "react";
import { Link, useParams } from "react-router";
import { api, qs, safeCourseUrl } from "../api/client";
import type { CourseDetail, Page, RecommendationsResponse, Review, ReviewInsights, Sentiment } from "../api/types";
import { ASPECT_LABELS, BarList, ChartFrame, DataTable, SegmentedBar, ShareRows } from "../components/charts";
import { CourseCard, courseTitleVT } from "../components/CourseCard";
import { SaveButton } from "../components/SaveButton";
import { ErrorBox, Loading, Pagination, Section, SentimentPill, SourceBadge, Stars, StatTile, pct } from "../components/ui";
import { useApi } from "../hooks";

export function CourseDetailPage() {
  const { slug = "" } = useParams();
  const { data: c, error, loading, reload } = useApi<CourseDetail>(`/api/courses/${encodeURIComponent(slug)}`);
  const { data: similar } = useApi<RecommendationsResponse>(`/api/courses/${encodeURIComponent(slug)}/similar?k=6`);

  if (loading && !c) return <div className="page"><Loading /></div>;
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!c) return null;
  const link = safeCourseUrl(c.url);

  return (
    <div className="page">
      <nav className="crumbs" aria-label="Breadcrumb">
        <Link to="/courses">Courses</Link>
        {c.domain && <> / <Link to={`/courses?domain=${c.domain_slug}`}>{c.domain}</Link></>}
        {c.category && <> / <Link to={`/courses?domain=${c.domain_slug}&category=${c.category_slug}`}>{c.category}</Link></>}
      </nav>
      <header className="course-header">
        <div>
          <ViewTransition name={courseTitleVT(c.slug)} share="morph">
            <h1>{c.title}</h1>
          </ViewTransition>
          <div className="course-facts big">
            <span>{c.provider}</span>
            {c.difficulty && <span className="tag">{c.difficulty}</span>}
            <Stars value={c.rating} />
            {!c.is_active && <span className="tag warn">No longer in the latest catalogue</span>}
          </div>
        </div>
        <div className="header-actions">
          <SaveButton key={String(c.saved)} slug={c.slug} initial={c.saved} />
          {link && (
            <a className="btn primary" href={link} target="_blank" rel="noopener noreferrer nofollow">
              View on Coursera ↗
            </a>
          )}
        </div>
      </header>

      <div className="two-col">
        <div>
          <Section title="About this course" id="about">
            <p className="description">{c.description}</p>
            {c.has_encoding_loss && (
              <p className="muted small-text">Some characters in the original data could not be recovered and are shown as “�”.</p>
            )}
          </Section>
          {c.skills.length > 0 && (
            <Section title="Skills you will gain" id="skills">
              <div className="chips">{c.skills.map((s) => <span key={s} className="chip static">{s}</span>)}</div>
            </Section>
          )}
        </div>
        <aside>
          <ReviewStats c={c} />
        </aside>
      </div>

      {c.reviews.n_reviews > 0 && <ReviewInsightsPanel slug={c.slug} />}
      {c.reviews.n_reviews > 0 && <ReviewList slug={c.slug} />}

      {similar && similar.items.length > 0 && (
        <Section title="Similar courses" id="similar">
          <div className="grid">
            {similar.items.map((r) => (
              <CourseCard key={r.course.slug} course={r.course}>
                <p className="muted small-text">{r.reasons[0]}</p>
              </CourseCard>
            ))}
          </div>
        </Section>
      )}
    </div>
  );
}

function ReviewStats({ c }: { c: CourseDetail }) {
  const r = c.reviews;
  if (!r.n_reviews) {
    return (
      <div className="card">
        <h2 className="h3">Learner reviews</h2>
        <p className="muted">No reviews of this course are in the review dataset (collected in 2017).</p>
      </div>
    );
  }
  const stars = [5, 4, 3, 2, 1].map((s) => ({ label: `${s} ★`, value: r.stars?.[String(s)] ?? 0 }));
  const hasModel = r.model_share_positive != null;
  return (
    <div className="stack">
      <div className="stats-row compact">
        <StatTile label="Reviews" value={r.n_reviews.toLocaleString()} />
        <StatTile label="Average stars" value={(r.avg_stars ?? 0).toFixed(2)} />
      </div>
      {hasModel && (
        <ChartFrame title="Review sentiment" subtitle="Classified by the sentiment model from the review text"
          table={<DataTable head={["Sentiment", "Share"]} rows={[
            ["Positive", pct(r.model_share_positive, 1)], ["Neutral", pct(r.model_share_neutral, 1)], ["Negative", pct(r.model_share_negative, 1)]]} />}>
          <SegmentedBar ariaLabel="Review sentiment" parts={[
            { key: "positive", label: "Positive", value: r.model_share_positive ?? 0 },
            { key: "neutral", label: "Neutral", value: r.model_share_neutral ?? 0 },
            { key: "negative", label: "Negative", value: r.model_share_negative ?? 0 },
          ]} />
        </ChartFrame>
      )}
      <ChartFrame title="Star ratings" subtitle="Number of reviews per star rating"
        table={<DataTable head={["Stars", "Reviews"]} rows={stars.map((s) => [s.label, s.value.toLocaleString()])} />}>
        <BarList data={stars} />
      </ChartFrame>
      {r.aspects && r.aspects.length > 0 && (
        <ChartFrame title="What reviews talk about" subtitle="Sentiment of review sentences mentioning each theme"
          table={<DataTable head={["Theme", "Mentions", "Positive", "Negative"]}
            rows={r.aspects.map((a) => [ASPECT_LABELS[a.aspect] ?? a.aspect, a.mentions.toLocaleString(), pct(a.share_positive), pct(a.share_negative)])} />}>
          <ShareRows rows={r.aspects.map((a) => ({
            label: ASPECT_LABELS[a.aspect] ?? a.aspect, positive: a.share_positive, negative: a.share_negative,
            note: `${a.mentions.toLocaleString()} mentions`,
          }))} />
        </ChartFrame>
      )}
    </div>
  );
}

function ReviewInsightsPanel({ slug }: { slug: string }) {
  const [state, setState] = useState<{ loading: boolean; data?: ReviewInsights; error?: unknown }>({ loading: false });
  const load = async () => {
    setState({ loading: true });
    try {
      setState({ loading: false, data: await api<ReviewInsights>(`/api/courses/${encodeURIComponent(slug)}/review-summary`) });
    } catch (e) {
      setState({ loading: false, error: e });
    }
  };
  const d = state.data;
  const quotes = new Map(d?.evidence?.map((e) => [e.id, e]) ?? []);

  return (
    <Section title="What learners say" id="insights"
      actions={!d && (
        <button className="btn secondary small" onClick={load} disabled={state.loading}>
          {state.loading ? "Summarising…" : "Summarise reviews with AI"}
        </button>
      )}>
      {!d && !state.loading && !state.error && (
        <p className="muted">Get a short summary of strengths and concerns, each backed by quotes from real reviews.</p>
      )}
      {state.loading && <Loading label="Reading reviews (this takes a few seconds)" />}
      <ErrorBox error={state.error} onRetry={load} />
      {d && !d.available && <p className="muted">{d.reason}</p>}
      {d?.available && (
        <div className="insights card">
          <div className="insights-head">
            <SourceBadge source={d.meta!.source} model={d.meta!.model} />
            <span className="muted small-text">
              Based on {d.meta!.excerpts_considered} sampled excerpts and statistics from {d.meta!.n_reviews.toLocaleString()} reviews
            </span>
          </div>
          <p>{d.overview}</p>
          <div className="two-col even">
            <PointList title="Strengths" points={d.strengths ?? []} quotes={quotes} />
            <PointList title="Concerns" points={d.concerns ?? []} quotes={quotes} />
          </div>
        </div>
      )}
    </Section>
  );
}

function PointList({ title, points, quotes }: {
  title: string; points: { point: string; evidence: string[] }[];
  quotes: Map<string, { id: string; text: string; stars: number; sentiment: Sentiment }>;
}) {
  return (
    <div>
      <h3 className="h4">{title}</h3>
      {points.length === 0 ? <p className="muted">None stood out in the sampled reviews.</p> : (
        <ul className="points">
          {points.map((p) => (
            <li key={p.point}>
              {p.point}
              {p.evidence.length > 0 && (
                <details>
                  <summary>{p.evidence.length === 1 ? "Show the review" : `Show ${p.evidence.length} reviews`}</summary>
                  {p.evidence.map((id) => quotes.get(id)).filter(Boolean).map((q) => (
                    <blockquote key={q!.id}>
                      {q!.text}
                      <footer><SentimentPill value={q!.sentiment} /> · {q!.stars} ★</footer>
                    </blockquote>
                  ))}
                </details>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ReviewList({ slug }: { slug: string }) {
  const [sentiment, setSentiment] = useState<"" | Sentiment>("");
  const [page, setPage] = useState(1);
  const { data, error, loading } = useApi<Page<Review>>(
    `/api/courses/${encodeURIComponent(slug)}/reviews${qs({ sentiment, page, page_size: 8 })}`);
  return (
    <Section title="Reviews" id="reviews" actions={(
      <div className="segmented" role="group" aria-label="Filter reviews by sentiment">
        {(["", "positive", "neutral", "negative"] as const).map((s) => (
          <button key={s || "all"} aria-pressed={sentiment === s} className={sentiment === s ? "active" : ""}
            onClick={() => { setSentiment(s); setPage(1); }}>
            {s ? s[0].toUpperCase() + s.slice(1) : "All"}
          </button>
        ))}
      </div>
    )}>
      <ErrorBox error={error} />
      {loading && !data && <Loading />}
      {data && (
        <>
          <p className="muted small-text">{data.total.toLocaleString()} reviews · longest first · sentiment from the model (star-based label on hover)</p>
          <ul className="review-list">
            {data.items.map((r) => (
              <li key={r.id} className="review">
                <div className="review-meta">
                  {r.model_sentiment && (
                    <SentimentPill value={r.model_sentiment}
                      title={`Model confidence ${pct(r.confidence)} · star-based label: ${r.star_sentiment}`} />
                  )}
                  <span className="muted">{r.rating} ★</span>
                  {r.language !== "en" && r.language !== "und" && <span className="tag">{r.language}</span>}
                </div>
                <p>{r.text}</p>
              </li>
            ))}
          </ul>
          <Pagination page={page} pageSize={data.page_size} total={data.total} onPage={setPage} />
        </>
      )}
    </Section>
  );
}
