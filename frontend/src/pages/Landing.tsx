import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useApi } from "../hooks";
import { StatTile, compact, pct } from "../components/ui";

interface Overview {
  totals: { courses: number; providers: number; reviews: number; linked_reviews: number; skills: number };
  model_sentiment: { test_macro_f1: number | null };
}

const EXAMPLES = ["Python for data analysis, beginner", "Machine learning with real projects", "Improve my business writing", "Learn SQL and databases"];

export function LandingPage() {
  const [q, setQ] = useState("");
  const navigate = useNavigate();
  const { data } = useApi<Overview>("/api/analytics/overview");

  const go = (text: string) => {
    const t = text.trim();
    if (t.length >= 3) navigate(`/recommend?q=${encodeURIComponent(t)}`);
  };

  return (
    <div className="landing">
      <section className="hero">
        <div className="hero-inner">
          <h1>Find the right online course for what you want to learn</h1>
          <p className="lead">
            Describe your goal in your own words. CourseCompass searches {data ? compact(data.totals.courses) : "thousands of"} Coursera
            courses, weighs ratings and what learners actually said in their reviews, and explains every suggestion.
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
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="e.g. I'm a beginner and want to analyse data with Python"
              maxLength={300}
              autoComplete="off"
            />
            <button className="btn primary" type="submit" disabled={q.trim().length < 3}>
              Recommend courses
            </button>
          </form>
          <div className="chips" aria-label="Example requests">
            {EXAMPLES.map((e) => (
              <button key={e} className="chip" onClick={() => go(e)}>
                {e}
              </button>
            ))}
          </div>
        </div>
      </section>

      {data && (
        <section className="page stats-row" aria-label="Dataset at a glance">
          <StatTile label="Courses" value={data.totals.courses.toLocaleString()} hint={`from ${data.totals.providers} providers`} />
          <StatTile label="Learner reviews analysed" value={compact(data.totals.reviews)} />
          <StatTile label="Skills indexed" value={compact(data.totals.skills)} />
          <StatTile label="Sentiment model accuracy" value={pct(data.model_sentiment.test_macro_f1)} hint="macro-F1 on held-out reviews" />
        </section>
      )}

      <section className="page features">
        <div className="feature">
          <h2>Recommendations you can check</h2>
          <p>
            Courses are matched to your goal by content, then ranked using ratings, review sentiment and your level. Every result says
            why it was chosen, using only facts from the course data.
          </p>
          <Link to="/recommend">Try AI recommendations →</Link>
        </div>
        <div className="feature">
          <h2>What learners really said</h2>
          <p>
            A sentiment model trained on 94,000 reviews reads every review. See strengths and concerns per course, each backed by
            quotes you can read yourself.
          </p>
          <Link to="/analytics">Explore review analytics →</Link>
        </div>
        <div className="feature">
          <h2>Your learning list</h2>
          <p>Save courses and set your level and interests. Your dashboard then suggests courses similar to the ones you saved.</p>
          <Link to="/register">Create a free account →</Link>
        </div>
      </section>
    </div>
  );
}
