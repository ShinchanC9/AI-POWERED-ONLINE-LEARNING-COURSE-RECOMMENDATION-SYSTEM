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

interface BigData {
  available: boolean;
  run?: { spark_run_id: string; published_at: string; tables: { table_name: string; rows: number; engine: string }[] };
  min_provider_courses?: number;
  domain_sentiment?: { domain_slug: string | null; domain: string | null; courses: number; courses_with_reviews: number; reviews: number; avg_stars: number | null;
    star_positive_share: number | null; model_positive_share: number | null; label_agreement: number | null }[];
  domain_difficulty?: { domain_slug: string | null; domain: string | null; difficulty: string; difficulty_rank: number; courses: number; rated_courses: number; avg_course_rating: number | null }[];
  review_length_by_star?: { stars: number; reviews: number; avg_chars: number; median_chars: number; short_share: number; english_share: number; label_conflict_share: number }[];
  top_providers?: { provider: string; courses: number; domains: number; reviews: number; avg_course_rating: number | null; avg_stars: number | null; star_positive_share: number | null }[];
  top_skills?: { skill: string; courses: number; domains: number; providers: number; avg_course_rating: number | null; reviews: number }[];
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

function BigDataSection() {
  const { data: b, error, loading, reload } = useApi<BigData>("/api/analytics/bigdata");
  const head = <><h2>Big Data pipeline (Hadoop · Hive · Spark)</h2></>;
  if (loading && !b) return <section className="section">{head}<Loading /></section>;
  if (error) return <section className="section">{head}<ErrorBox error={error} onRetry={reload} /></section>;
  if (!b) return null;
  if (!b.available || !b.run) return <section className="section">{head}<p className="muted">Big Data analytics not published yet.</p></section>;

  const name = (d: string | null) => d ?? "Uncategorised";
  const domains = b.domain_sentiment ?? [];
  const lengths = b.review_length_by_star ?? [];
  const difficulty = b.domain_difficulty ?? [];
  const levels = [...new Map(difficulty.map((d) => [d.difficulty, d.difficulty_rank])).entries()].sort((a, c) => a[1] - c[1]).map(([l]) => l);
  const diffDomains = [...new Set(difficulty.map((d) => name(d.domain)))];
  const cell = (dom: string, lvl: string) => {
    const d = difficulty.find((x) => name(x.domain) === dom && x.difficulty === lvl);
    return d ? `${d.courses.toLocaleString()}${d.avg_course_rating != null ? ` · ${d.avg_course_rating.toFixed(2)}` : ""}` : "–";
  };
  const when = new Date(b.run.published_at).toLocaleString();

  return (
    <section className="section">
      {head}
      <p className="muted small-text">
        Computed by Hive on Tez over the curated Hadoop tables, then published by Spark to PostgreSQL. Run {b.run.spark_run_id}, published {when}
        {" "}({b.run.tables.map((t) => `${t.table_name}: ${t.rows.toLocaleString()} rows`).join(", ")}).
      </p>
      <div className="chart-grid">
        <ChartFrame title="Sentiment by subject: stars vs model" subtitle="Share of reviews that are positive, by star rating and by the sentiment model"
          table={<DataTable head={["Subject", "Reviews", "Avg stars", "Positive (stars)", "Positive (model)", "Agreement"]}
            rows={domains.map((d) => [name(d.domain), d.reviews.toLocaleString(), d.avg_stars?.toFixed(2) ?? "–", pct(d.star_positive_share, 1), pct(d.model_positive_share, 1), pct(d.label_agreement, 1)])} />}>
          <div className="stack">
            <div className="bar-caption">Positive share from star ratings</div>
            <BarList max={1} format={(v) => pct(v, 1)} data={domains.map((d) => ({ label: name(d.domain), value: d.star_positive_share ?? 0 }))} />
            <div className="bar-caption">Positive share from the model</div>
            <BarList max={1} format={(v) => pct(v, 1)} data={domains.map((d) => ({ label: name(d.domain), value: d.model_positive_share ?? 0,
              note: `agrees with stars on ${pct(d.label_agreement, 1)}` }))} />
          </div>
        </ChartFrame>

        <ChartFrame title="Review length by star rating" subtitle="Characters per review"
          table={<DataTable head={["Stars", "Reviews", "Average", "Median", "Short", "English", "Label conflict"]}
            rows={lengths.map((l) => [`${l.stars} ★`, l.reviews.toLocaleString(), l.avg_chars.toFixed(0), l.median_chars.toFixed(0), pct(l.short_share, 1), pct(l.english_share, 1), pct(l.label_conflict_share, 1)])} />}>
          <BarList data={[...lengths].reverse().map((l) => ({ label: `${l.stars} ★`, value: l.avg_chars,
            note: `median ${l.median_chars.toFixed(0)} · ${l.reviews.toLocaleString()} reviews · ${pct(l.label_conflict_share, 1)} label conflict` }))} format={(v) => v.toFixed(0)} />
        </ChartFrame>

        <ChartFrame title="Top providers by reviews" subtitle={`Providers with at least ${b.min_provider_courses ?? 0} courses`}
          table={<DataTable head={["Provider", "Courses", "Reviews", "Avg rating", "Avg stars", "Positive (stars)"]}
            rows={(b.top_providers ?? []).map((p) => [p.provider, p.courses.toLocaleString(), p.reviews.toLocaleString(), p.avg_course_rating?.toFixed(2) ?? "–", p.avg_stars?.toFixed(2) ?? "–", pct(p.star_positive_share, 1)])} />}>
          <BarList format={compact} data={(b.top_providers ?? []).map((p) => ({ label: p.provider, value: p.reviews,
            note: `${p.courses.toLocaleString()} courses · average rating ${p.avg_course_rating?.toFixed(2) ?? "–"}` }))} />
        </ChartFrame>

        <ChartFrame title="Most common skills" subtitle="Courses teaching each skill"
          table={<DataTable head={["Skill", "Courses", "Subjects", "Providers", "Avg rating", "Reviews"]}
            rows={(b.top_skills ?? []).map((k) => [k.skill, k.courses.toLocaleString(), k.domains, k.providers, k.avg_course_rating?.toFixed(2) ?? "–", k.reviews.toLocaleString()])} />}>
          <BarList format={compact} data={(b.top_skills ?? []).map((k) => ({ label: k.skill, value: k.courses,
            note: `${k.domains} subjects · ${k.providers} providers` }))} />
        </ChartFrame>
      </div>

      <h3>Subject by difficulty</h3>
      <p className="muted small-text">Courses · average rating, per subject and level.</p>
      <div className="table-wrap card">
        <table className="table">
          <thead><tr><th scope="col">Subject</th>{levels.map((l) => <th scope="col" key={l}>{l}</th>)}</tr></thead>
          <tbody>
            {diffDomains.map((dom) => (
              <tr key={dom}><th scope="row">{dom}</th>{levels.map((l) => <td className="num" key={l}>{cell(dom, l)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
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

      <BigDataSection />
    </div>
  );
}
