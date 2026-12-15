import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { qs } from "../api/client";
import type { Category, CourseCard as Course, Page } from "../api/types";
import { CourseCard } from "../components/CourseCard";
import { ErrorBox, Loading, Pagination } from "../components/ui";
import { useApi } from "../hooks";

const SORTS = [
  { value: "relevance", label: "Best match" },
  { value: "rating", label: "Highest rated" },
  { value: "reviews", label: "Most reviewed" },
  { value: "title", label: "Title A–Z" },
];
const LEVELS = ["Beginner", "Intermediate", "Advanced", "Conversant"];

export function CoursesPage() {
  const [params, setParams] = useSearchParams();
  const get = (k: string) => params.get(k) ?? "";
  const [q, setQ] = useState(get("q"));
  useEffect(() => setQ(get("q")), [params]); // eslint-disable-line react-hooks/exhaustive-deps

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in changes)) next.delete("page");
    setParams(next);
  };

  const page = Math.max(1, Number(get("page")) || 1);
  const url = `/api/courses${qs({
    q: get("q"), domain: get("domain"), category: get("category"), level: get("level"),
    min_rating: get("min_rating"), sort: get("sort") || "relevance", page, page_size: 12,
  })}`;
  const { data, error, loading, reload } = useApi<Page<Course>>(url);
  const { data: cats } = useApi<Category[]>("/api/categories");
  const domain = cats?.find((c) => c.slug === get("domain"));

  return (
    <div className="page">
      <h1>Browse courses</h1>
      <form className="filters card" role="search" onSubmit={(e) => { e.preventDefault(); update({ q: q.trim() }); }}>
        <div className="field grow">
          <label htmlFor="cq">Search</label>
          <input id="cq" value={q} maxLength={200} onChange={(e) => setQ(e.target.value)} placeholder="Title, topic or provider" />
        </div>
        <div className="field">
          <label htmlFor="cd">Subject</label>
          <select id="cd" value={get("domain")} onChange={(e) => update({ domain: e.target.value, category: "" })}>
            <option value="">All subjects</option>
            {cats?.map((c) => <option key={c.slug} value={c.slug}>{c.name} ({c.courses})</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="cc">Topic</label>
          <select id="cc" value={get("category")} disabled={!domain} onChange={(e) => update({ category: e.target.value })}>
            <option value="">All topics</option>
            {domain?.categories.map((c) => <option key={c.slug} value={c.slug}>{c.name} ({c.courses})</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="cl">Level</label>
          <select id="cl" value={get("level")} onChange={(e) => update({ level: e.target.value })}>
            <option value="">Any</option>
            {LEVELS.map((l) => <option key={l}>{l}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="cr">Rating</label>
          <select id="cr" value={get("min_rating")} onChange={(e) => update({ min_rating: e.target.value })}>
            <option value="">Any</option>
            <option value="4.5">4.5+</option>
            <option value="4">4.0+</option>
            <option value="3.5">3.5+</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="cs">Sort</label>
          <select id="cs" value={get("sort") || "relevance"} onChange={(e) => update({ sort: e.target.value })}>
            {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </div>
        <button className="btn primary" type="submit">Search</button>
      </form>

      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && (
        <>
          <p className="muted" aria-live="polite">
            {data.total.toLocaleString()} course{data.total === 1 ? "" : "s"}
            {get("q") && <> for “{get("q")}”</>}
          </p>
          {data.items.length === 0 ? (
            <p className="empty">No courses match these filters.</p>
          ) : (
            <div className={loading ? "grid fading" : "grid"}>
              {data.items.map((c) => <CourseCard key={c.slug} course={c} />)}
            </div>
          )}
          <Pagination page={data.page} pageSize={data.page_size} total={data.total}
            onPage={(p) => { update({ page: String(p) }); window.scrollTo({ top: 0 }); }} />
        </>
      )}
    </div>
  );
}
