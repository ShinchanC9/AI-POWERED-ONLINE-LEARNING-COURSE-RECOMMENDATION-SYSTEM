import { Suspense, lazy, useState, type CSSProperties } from "react";
import { Link, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthContext";
import type { GalaxyDomain } from "../components/Galaxy";
import { compact } from "../components/ui";
import { useApi } from "../hooks";
import { CountUp, Reveal, useTilt } from "../motion";

const CourseGalaxy = lazy(() => import("../components/Galaxy"));

interface Overview {
  totals: { courses: number; providers: number; reviews: number; linked_reviews: number; skills: number };
  model_sentiment: { test_macro_f1: number | null };
  domains: GalaxyDomain[];
}

const EXAMPLES = ["Python for data analysis, beginner", "Machine learning with real projects", "Improve my business writing", "Learn SQL and databases"];

// How a recommendation is produced, end to end (see docs/BIGDATA.md and docs/ML.md).
const PIPELINE = [
  { tech: "Kaggle CSV", title: "Raw files", text: "Two public datasets, checksum-verified on arrival.", color: "var(--text-2)" },
  { tech: "HDFS", title: "Immutable storage", text: "Raw and Parquet layers that are never overwritten.", color: "var(--blue-hi)" },
  { tech: "Spark · YARN", title: "Clean & join", text: "Matches the reference pipeline row for row.", color: "var(--red)" },
  { tech: "Hive · Tez", title: "Analytics", text: "HiveQL reports over the curated tables.", color: "var(--amber)" },
  { tech: "PostgreSQL", title: "Checked publish", text: "One transaction, or nothing changes.", color: "var(--blue-hi)" },
  { tech: "You", title: "Ranked & explained", text: "Semantic match, ratings and sentiment; every pick explained.", color: "var(--green)" },
];

function Feature({ icon, title, children, to, cta, color, index }:
  { icon: React.ReactNode; title: string; children: React.ReactNode; to: string; cta: string; color: string; index: number }) {
  const tilt = useTilt<HTMLDivElement>();
  return (
    <Reveal index={index}>
      <div ref={tilt} className="feature" style={{ "--icon-color": color, "--icon-bg": `color-mix(in srgb, ${color} 14%, transparent)` } as CSSProperties}>
        <span className="icon" aria-hidden="true">{icon}</span>
        <h3>{title}</h3>
        <p>{children}</p>
        <Link className="feature-link" to={to}>{cta} <span className="arrow" aria-hidden="true">→</span></Link>
      </div>
    </Reveal>
  );
}

const Icon = {
  spark: <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" /></svg>,
  quote: <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M4 5h16v11H9l-5 4z" /><path d="M8 9h8M8 12h5" strokeLinecap="round" /></svg>,
  bookmark: <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M6 3h12v18l-6-4-6 4z" /></svg>,
};

export function LandingPage() {
  const [q, setQ] = useState("");
  const navigate = useNavigate();
  const { user } = useAuth();
  const { data } = useApi<Overview>("/api/analytics/overview");

  const go = (text: string) => {
    const t = text.trim();
    if (t.length >= 3) navigate(`/recommend?q=${encodeURIComponent(t)}`);
  };

  return (
    <div className="landing">
      <section className="hero">
        <div className="hero-grid">
          <div className="hero-copy">
            <p className="eyebrow">
              <span className="tick green" aria-hidden="true" />
              {data ? `${data.totals.courses.toLocaleString()} courses · ${compact(data.totals.reviews)} reviews` : "Coursera catalogue"} · processed on Hadoop &amp; Spark
            </p>
            <h1>
              Find the course that fits <span className="hl-green">what you want to learn</span>.
            </h1>
            <p className="lead">
              Describe your goal in your own words. CourseCompass matches it against {data ? compact(data.totals.courses) : "thousands of"} Coursera
              courses, weighs ratings and what learners actually said, and explains every suggestion.
            </p>
            <form
              className="hero-search"
              role="search"
              onSubmit={(e) => {
                e.preventDefault();
                go(q);
              }}
            >
              <label htmlFor="hero-q" className="sr-only">What do you want to learn?</label>
              <input
                id="hero-q"
                name="q"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="e.g. I'm a beginner and want to analyse data with Python…"
                maxLength={300}
                autoComplete="off"
              />
              <button className="btn primary" type="submit" disabled={q.trim().length < 3}>
                Recommend courses <span className="arrow" aria-hidden="true">→</span>
              </button>
            </form>
            <div className="chips" aria-label="Example requests">
              {EXAMPLES.map((e) => (
                <button key={e} className="chip" onClick={() => go(e)}>
                  {e}
                </button>
              ))}
            </div>
            <div className="hero-cta">
              {user ? (
                <Link className="btn secondary" to="/dashboard">Open your dashboard <span className="arrow" aria-hidden="true">→</span></Link>
              ) : (
                <>
                  <Link className="btn secondary" to="/register">Create a free account</Link>
                  <span>
                    or <Link to="/login">sign in</Link> to save courses and get personal picks
                  </span>
                </>
              )}
            </div>
          </div>
          <div className="hero-visual">
            {data && data.domains.length > 0 ? (
              <Suspense fallback={<div className="galaxy-fallback">Loading 3D map…</div>}>
                <CourseGalaxy domains={data.domains} />
              </Suspense>
            ) : (
              <div className="galaxy-fallback">Loading 3D map…</div>
            )}
          </div>
        </div>
      </section>

      {data && (
        <section className="band" aria-label="Dataset at a glance">
          <div className="band-inner" style={{ paddingTop: 28, paddingBottom: 28 }}>
            <div className="stats-row" style={{ margin: 0 }}>
              <Reveal index={0} className="stat" style={{ "--stat-accent": "var(--blue)" } as CSSProperties}>
                <div className="stat-label">Courses</div>
                <div className="stat-value"><CountUp value={data.totals.courses} /></div>
                <div className="stat-hint">from {data.totals.providers} providers</div>
              </Reveal>
              <Reveal index={1} className="stat" style={{ "--stat-accent": "var(--green)" } as CSSProperties}>
                <div className="stat-label">Learner reviews analysed</div>
                <div className="stat-value"><CountUp value={data.totals.reviews} /></div>
                <div className="stat-hint">{compact(data.totals.linked_reviews)} linked to current courses</div>
              </Reveal>
              <Reveal index={2} className="stat" style={{ "--stat-accent": "var(--amber)" } as CSSProperties}>
                <div className="stat-label">Skills indexed</div>
                <div className="stat-value"><CountUp value={data.totals.skills} /></div>
                <div className="stat-hint">parsed from course pages</div>
              </Reveal>
              <Reveal index={3} className="stat" style={{ "--stat-accent": "var(--red)" } as CSSProperties}>
                <div className="stat-label">Sentiment model</div>
                <div className="stat-value">
                  {data.model_sentiment.test_macro_f1 === null ? "–" : (
                    <CountUp value={Math.round(data.model_sentiment.test_macro_f1 * 1000)} format={(n) => (n / 1000).toFixed(3)} />
                  )}
                </div>
                <div className="stat-hint">macro-F1 on held-out reviews</div>
              </Reveal>
            </div>
          </div>
        </section>
      )}

      <section className="band" aria-labelledby="how">
        <div className="band-inner">
          <p className="eyebrow"><span className="tick" aria-hidden="true" />How a recommendation is made</p>
          <h2 id="how">From two raw CSV files to a ranked, explained shortlist.</h2>
          <p className="lead">
            The data runs through a real Hadoop cluster before it reaches you. Every step is checked, so the numbers on this site
            are the numbers in the data.
          </p>
          <ol className="pipeline">
            {PIPELINE.map((s, i) => (
              <Reveal as="li" key={s.tech} index={i} style={{ "--node-color": s.color } as CSSProperties}>
                <div className="node">
                  <span className="node-tech" translate="no">{s.tech}</span>
                  <span className="node-title">{s.title}</span>
                  <span className="node-text">{s.text}</span>
                </div>
              </Reveal>
            ))}
          </ol>
        </div>
      </section>

      <section className="band" aria-labelledby="what">
        <div className="band-inner">
          <p className="eyebrow"><span className="tick green" aria-hidden="true" />What you can do</p>
          <h2 id="what">Choose with evidence, not star ratings alone.</h2>
          <div className="features">
            <Feature index={0} icon={Icon.spark} title="Recommendations you can check" to="/recommend" cta="Try a recommendation" color="var(--blue-hi)">
              Courses are matched to your goal by content, then ranked using ratings, review sentiment and your level. Each result says
              why it was chosen, using only facts from the course data.
            </Feature>
            <Feature index={1} icon={Icon.quote} title="What learners really said" to="/analytics" cta="Explore review analytics" color="var(--green)">
              A fine-tuned sentiment model reads every review. See strengths and concerns per course, each backed by quotes you can
              read yourself.
            </Feature>
            <Feature index={2} icon={Icon.bookmark} title="Your learning list" to={user ? "/dashboard" : "/register"} cta={user ? "Open your dashboard" : "Create a free account"} color="var(--amber)">
              Save courses and set your level and interests. Your dashboard then suggests courses similar to the ones you saved.
            </Feature>
          </div>
        </div>
      </section>
    </div>
  );
}
