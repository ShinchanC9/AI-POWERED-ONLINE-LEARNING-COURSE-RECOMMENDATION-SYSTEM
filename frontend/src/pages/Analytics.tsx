import { Link } from "react-router";
import { ASPECT_LABELS, BarList, ChartFrame, DataTable, SegmentedBar, ShareRows, type Part } from "../components/charts";
import { ErrorBox, Loading, StatTile, compact, pct } from "../components/ui";
import { useApi } from "../hooks";

interface Overview {
  totals: { courses: number; providers: number; reviews: number; linked_reviews: number; courses_with_reviews: number; skills: number };
  review_stars: { stars: number; n: number }[];
  star_sentiment: { label: string; n: number }[];
  model_sentiment: { version: string | null; distribution: { label: string; n: number }[]; agreement_with_stars: number | null; test_macro_f1: number | null };
  aspects: { aspect: string; mentions: number; courses: number; share_positive: number; share_negative: number }[];
  domains: { slug: string; name: string; courses: number; avg_rating: number | null; reviews: number }[];
  levels: { level: string; n: number; avg_rating: number | null }[];
  languages: { language: string; n: number }[];
  most_positive_courses: { slug: string; title: string; provider: string; n_reviews: number; avg_stars: number; share_positive: number | null }[];
}

const LANG: Record<string, string> = { en: "English", es: "Spanish", und: "Too short to tell", pt: "Portuguese", fr: "French",
  ru: "Russian", de: "German", it: "Italian", zh: "Chinese", ar: "Arabic", tr: "Turkish" };

function parts(dist: { label: string; n: number }[]): Part[] {
  const total = dist.reduce((s, d) => s + d.n, 0) || 1;
  const get = (k: string) => (dist.find((d) => d.label === k)?.n ?? 0) / total;
  return [
    { key: "positive", label: "Positive", value: get("positive") },
    { key: "neutral", label: "Neutral", value: get("neutral") },
    { key: "negative", label: "Negative", value: get("negative") },
  ];
}

export function AnalyticsPage() {
  const { data: o, error, loading, reload } = useApi<Overview>("/api/analytics/overview");
  if (loading && !o) return <div className="page"><Loading /></div>;
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!o) return null;

  const starParts = parts(o.star_sentiment);
  const modelParts = parts(o.model_sentiment.distribution);
  const totalReviews = o.review_stars.reduce((s, r) => s + r.n, 0);

  return (
    <div className="page">
      <h1>Review analytics</h1>
      <p className="muted">
        Aggregates over the whole catalogue and all {o.totals.reviews.toLocaleString()} reviews. Reviews were collected in 2017; the
        course catalogue in 2021.
      </p>

      <div className="stats-row">
        <StatTile label="Courses" value={o.totals.courses.toLocaleString()} hint={`${o.totals.providers} providers`} />
        <StatTile label="Reviews" value={compact(o.totals.reviews)} hint={`${pct(o.totals.linked_reviews / o.totals.reviews)} linked to a current course`} />
        <StatTile label="Courses with reviews" value={o.totals.courses_with_reviews.toLocaleString()} />
        <StatTile label="Model agrees with stars" value={pct(o.model_sentiment.agreement_with_stars)}
          hint={o.model_sentiment.test_macro_f1 ? `test macro-F1 ${pct(o.model_sentiment.test_macro_f1)}` : undefined} />
      </div>

      <div className="chart-grid">
        <ChartFrame title="Sentiment: star rating vs review text"
          subtitle="Stars: 1–2 negative, 3 neutral, 4–5 positive. Model: fine-tuned XLM-RoBERTa reading the text."
          table={<DataTable head={["Source", "Positive", "Neutral", "Negative"]} rows={[
            ["Star rating", ...starParts.map((p) => pct(p.value, 1))],
            ["Sentiment model", ...modelParts.map((p) => pct(p.value, 1))],
          ]} />}>
          <div className="stack">
            <div><div className="bar-caption">Star rating</div><SegmentedBar ariaLabel="Sentiment from star ratings" parts={starParts} /></div>
            <div><div className="bar-caption">Sentiment model</div><SegmentedBar ariaLabel="Sentiment from the model" parts={modelParts} /></div>
          </div>
        </ChartFrame>

        <ChartFrame title="Star ratings" subtitle={`${totalReviews.toLocaleString()} reviews`}
          table={<DataTable head={["Stars", "Reviews", "Share"]} rows={[...o.review_stars].reverse().map((s) => [`${s.stars} ★`, s.n.toLocaleString(), pct(s.n / totalReviews, 1)])} />}>
          <BarList data={[...o.review_stars].reverse().map((s) => ({ label: `${s.stars} ★`, value: s.n, note: pct(s.n / totalReviews, 1) }))} format={compact} />
        </ChartFrame>

        <ChartFrame title="What learners talk about" subtitle="Sentiment of review sentences mentioning each theme (English reviews)"
          table={<DataTable head={["Theme", "Mentions", "Courses", "Positive", "Negative"]}
            rows={o.aspects.map((a) => [ASPECT_LABELS[a.aspect] ?? a.aspect, a.mentions.toLocaleString(), a.courses, pct(a.share_positive), pct(a.share_negative)])} />}>
          <ShareRows rows={o.aspects.map((a) => ({ label: ASPECT_LABELS[a.aspect] ?? a.aspect, positive: a.share_positive, negative: a.share_negative,
            note: `${a.mentions.toLocaleString()} mentions in ${a.courses} courses` }))} />
        </ChartFrame>

        <ChartFrame title="Courses by subject"
          table={<DataTable head={["Subject", "Courses", "Average rating", "Reviews"]}
            rows={o.domains.map((d) => [d.name, d.courses, d.avg_rating?.toFixed(2) ?? "–", d.reviews.toLocaleString()])} />}>
          <BarList data={o.domains.map((d) => ({ label: d.name, value: d.courses,
            note: `average rating ${d.avg_rating?.toFixed(2) ?? "–"} · ${d.reviews.toLocaleString()} reviews` }))} />
        </ChartFrame>

        <ChartFrame title="Courses by level"
          table={<DataTable head={["Level", "Courses", "Average rating"]} rows={o.levels.map((l) => [l.level, l.n, l.avg_rating?.toFixed(2) ?? "–"])} />}>
          <BarList data={o.levels.map((l) => ({ label: l.level, value: l.n, note: `average rating ${l.avg_rating?.toFixed(2) ?? "–"}` }))} />
        </ChartFrame>

        <ChartFrame title="Review languages" subtitle="Detected from the review text"
          table={<DataTable head={["Language", "Reviews"]} rows={o.languages.map((l) => [LANG[l.language] ?? l.language, l.n.toLocaleString()])} />}>
          <BarList data={o.languages.map((l) => ({ label: LANG[l.language] ?? l.language, value: l.n }))} format={compact} />
        </ChartFrame>
      </div>

      <section className="section">
        <h2>Most positively reviewed courses</h2>
        <p className="muted small-text">Courses with at least 200 reviews, by share of reviews the model classifies as positive.</p>
        <div className="table-wrap card">
          <table className="table">
            <thead><tr><th scope="col">Course</th><th scope="col">Provider</th><th scope="col">Reviews</th><th scope="col">Avg stars</th><th scope="col">Positive</th></tr></thead>
            <tbody>
              {o.most_positive_courses.map((c) => (
                <tr key={c.slug}>
                  <th scope="row"><Link to={`/courses/${encodeURIComponent(c.slug)}`}>{c.title}</Link></th>
                  <td>{c.provider}</td>
                  <td className="num">{c.n_reviews.toLocaleString()}</td>
                  <td className="num">{c.avg_stars.toFixed(2)}</td>
                  <td className="num">{pct(c.share_positive, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
