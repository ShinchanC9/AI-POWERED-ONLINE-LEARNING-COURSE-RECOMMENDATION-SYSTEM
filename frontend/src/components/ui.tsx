import type { ReactNode } from "react";
import { ApiError } from "../api/client";
import type { Sentiment } from "../api/types";
import { useReveal } from "../motion";

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      {label}…
    </div>
  );
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (!error) return null;
  const msg = error instanceof ApiError ? error.message : "Something went wrong.";
  return (
    <div className="alert error" role="alert">
      <span>{msg}</span>
      {onRetry && (
        <button className="btn ghost small" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return (
    <nav className="pagination" aria-label="Pagination">
      <button className="btn ghost small" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </button>
      <span className="muted">
        Page {page} of {pages.toLocaleString()}
      </span>
      <button className="btn ghost small" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Next
      </button>
    </nav>
  );
}

const SENTIMENT_LABEL: Record<Sentiment, string> = { positive: "Positive", neutral: "Neutral", negative: "Negative" };

export function SentimentPill({ value, title }: { value: Sentiment; title?: string }) {
  return (
    <span className={`pill sent-${value}`} title={title}>
      <span className="dot" aria-hidden="true" />
      {SENTIMENT_LABEL[value]}
    </span>
  );
}

export function Stars({ value }: { value: number | null }) {
  if (value === null) return <span className="muted">Not rated</span>;
  return (
    <span className="stars" aria-label={`Rated ${value.toFixed(1)} out of 5`}>
      <span aria-hidden="true">★</span> {value.toFixed(1)}
    </span>
  );
}

export function SourceBadge({ source, model }: { source: string; model?: string }) {
  const map: Record<string, { label: string; title: string }> = {
    llm: { label: "AI-written", title: `Written by the local model${model ? ` (${model})` : ""} from course data and checked against it` },
    mixed: { label: "Partly AI-written", title: "Some texts failed the grounding checks and show the standard explanation instead" },
    template: { label: "Standard", title: "Generated directly from the course data" },
  };
  const m = map[source] ?? map.template;
  return (
    <span className={`badge src-${source}`} title={m.title}>
      {m.label}
    </span>
  );
}

export function Section({ title, actions, children, id }: { title: string; actions?: ReactNode; children: ReactNode; id?: string }) {
  const ref = useReveal<HTMLElement>();
  return (
    <section ref={ref} className="section" aria-labelledby={id}>
      <div className="section-head">
        <h2 id={id}>{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function StatTile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

export function compact(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}K`;
  return n.toLocaleString();
}

export function pct(x: number | null | undefined, digits = 0): string {
  return x === null || x === undefined ? "–" : `${(x * 100).toFixed(digits)}%`;
}
