import { useState } from "react";
import { api, qs } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { ErrorBox, Loading, Pagination, Section, StatTile } from "../components/ui";
import { useApi } from "../hooks";

type Json = Record<string, unknown>;

interface Overview {
  users: { role: string; is_active: boolean; n: number }[];
  active_sessions: number;
  saved_courses: number;
  recommendations_7d: { kind: string; retrieval: string | null; explanation_source: string | null; n: number; avg_latency_ms: number | null; p95_latency_ms: number | null }[];
  latest_run: { run_id: string; status: string; started_at: string; finished_at: string | null; published: boolean; stats: Json | null } | null;
  recommender: { retrieval: string; sentiment_source: string; courses: number; load_error: string | null };
  llm: { provider: string; model: string; available: boolean; prompt_version: string };
}

interface RunRow {
  run_id: string; status: string; started_at: string; finished_at: string | null; code_version: string | null;
  published: boolean; error: string | null; failed_errors: number; warnings: number;
}

interface RunDetail extends RunRow {
  stages: { stage: string; status: string; duration_ms: number | null; rows_in: number | null; rows_out: number | null; rows_rejected: number | null; error: string | null }[];
  quality: { stage: string; dataset: string; check_name: string; column_name: string | null; metric: number | null; threshold: number | null; passed: boolean; severity: string }[];
  sources: { key: string; title: string; license: string; url: string; sha256: string; archive_bytes: number; ingested_at: string }[];
}

interface ModelRow { version: string; component: string; approach: string; metrics: Json | null; is_active: boolean; published_at: string | null }
interface AdminUser { id: number; email: string; display_name: string; role: string; is_active: boolean; created_at: string; last_login_at: string | null; saved_courses: number }
interface AuditRow { id: number; at: string; event: string; actor_email: string | null; target_id: number | null; details: Json | null }

const TABS = ["Overview", "Pipeline", "Models", "Users", "Audit log"] as const;
type Tab = (typeof TABS)[number];

export const fmtTime = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : "–");

export function AdminPage() {
  const [tab, setTab] = useState<Tab>("Overview");
  return (
    <div className="page">
      <h1>Administration</h1>
      <div className="segmented tabs" role="tablist" aria-label="Admin sections">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={tab}>
        {tab === "Overview" && <OverviewTab />}
        {tab === "Pipeline" && <PipelineTab />}
        {tab === "Models" && <ModelsTab />}
        {tab === "Users" && <UsersTab />}
        {tab === "Audit log" && <AuditTab />}
      </div>
    </div>
  );
}

function OverviewTab() {
  const { data, error, loading, reload } = useApi<Overview>("/api/admin/overview");
  const [reloading, setReloading] = useState(false);
  const [msg, setMsg] = useState<{ error?: unknown; text?: string }>({});
  if (loading && !data) return <Loading />;
  if (!data) return <ErrorBox error={error} onRetry={reload} />;
  const countUsers = (pred: (u: Overview["users"][number]) => boolean) => data.users.filter(pred).reduce((a, u) => a + u.n, 0);

  const reloadSignals = async () => {
    setReloading(true);
    setMsg({});
    try {
      const r = await api<{ courses: number; sentiment_source: string }>("/api/admin/recommender/reload", { method: "POST" });
      setMsg({ text: `Reloaded: ${r.courses.toLocaleString()} courses, sentiment from ${r.sentiment_source}.` });
      reload();
    } catch (e) {
      setMsg({ error: e });
    } finally {
      setReloading(false);
    }
  };

  return (
    <>
      <div className="stats-row">
        <StatTile label="Active users" value={countUsers((u) => u.is_active).toLocaleString()} hint={`${countUsers((u) => u.role === "admin" && u.is_active)} admin`} />
        <StatTile label="Active sessions" value={data.active_sessions.toLocaleString()} />
        <StatTile label="Saved courses" value={data.saved_courses.toLocaleString()} />
        <StatTile label="Courses indexed" value={data.recommender.courses.toLocaleString()} hint={data.recommender.retrieval} />
      </div>

      <div className="two-col">
        <Section title="Services" id="svc">
          <dl className="kv">
            <dt>Recommender</dt>
            <dd>{data.recommender.load_error ? <span className="status bad">⚠ {data.recommender.load_error}</span> : <span className="status good">✓ Loaded</span>}</dd>
            <dt>Sentiment source</dt><dd>{data.recommender.sentiment_source}</dd>
            <dt>Local LLM</dt>
            <dd>
              {data.llm.available ? <span className="status good">✓ Available</span> : <span className="status warn">○ Unavailable – standard explanations in use</span>}
              <div className="muted small">{data.llm.provider} · {data.llm.model} · prompt {data.llm.prompt_version}</div>
            </dd>
            <dt>Latest pipeline run</dt>
            <dd>{data.latest_run ? <>{data.latest_run.status} · {fmtTime(data.latest_run.started_at)}{data.latest_run.published ? " · published" : ""}</> : "none"}</dd>
          </dl>
          <button className="btn secondary" onClick={reloadSignals} disabled={reloading}>
            {reloading ? "Reloading…" : "Reload ranking signals"}
          </button>
          <ErrorBox error={msg.error} />
          {msg.text && <p className="ok" role="status">{msg.text}</p>}
        </Section>

        <Section title="Recommendation traffic, last 7 days" id="traffic">
          {data.recommendations_7d.length === 0 ? (
            <p className="muted">No recommendation requests in the last 7 days.</p>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th scope="col">Kind</th><th scope="col">Retrieval</th><th scope="col">Explanations</th><th scope="col" className="num">Requests</th><th scope="col" className="num">Avg ms</th><th scope="col" className="num">p95 ms</th></tr></thead>
                <tbody>
                  {data.recommendations_7d.map((r, i) => (
                    <tr key={i}>
                      <th scope="row">{r.kind}</th><td>{r.retrieval ?? "–"}</td><td>{r.explanation_source ?? "–"}</td>
                      <td className="num">{r.n.toLocaleString()}</td><td className="num">{r.avg_latency_ms ?? "–"}</td><td className="num">{r.p95_latency_ms ?? "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>
      </div>
    </>
  );
}

function PipelineTab() {
  const runs = useApi<RunRow[]>("/api/admin/pipeline/runs?limit=20");
  const [selected, setSelected] = useState<string | null>(null);
  const runId = selected ?? runs.data?.[0]?.run_id ?? null;
  const detail = useApi<RunDetail>(runId ? `/api/admin/pipeline/runs/${encodeURIComponent(runId)}` : null);

  if (runs.loading && !runs.data) return <Loading />;
  if (!runs.data) return <ErrorBox error={runs.error} onRetry={runs.reload} />;
  if (runs.data.length === 0) return <p className="muted">No pipeline runs recorded yet. Run the pipeline to populate this view.</p>;

  return (
    <>
      <Section title="Runs" id="runs">
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th scope="col">Run</th><th scope="col">Status</th><th scope="col">Started</th><th scope="col" className="num">Failed checks</th><th scope="col" className="num">Warnings</th><th scope="col">Published</th></tr></thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.run_id} className={r.run_id === runId ? "selected" : ""}>
                  <th scope="row"><button className="link" onClick={() => setSelected(r.run_id)} aria-pressed={r.run_id === runId}>{r.run_id}</button></th>
                  <td><RunStatus status={r.status} /></td>
                  <td>{fmtTime(r.started_at)}</td>
                  <td className="num">{r.failed_errors}</td>
                  <td className="num">{r.warnings}</td>
                  <td>{r.published ? "Yes" : "No"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      {detail.loading && !detail.data && <Loading />}
      <ErrorBox error={detail.error} onRetry={detail.reload} />
      {detail.data && detail.data.run_id === runId && (
        <>
          <Section title={`Stages – ${detail.data.run_id}`} id="stages">
            {detail.data.error && <div className="alert error">{detail.data.error}</div>}
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th scope="col">Stage</th><th scope="col">Status</th><th scope="col" className="num">Rows in</th><th scope="col" className="num">Rows out</th><th scope="col" className="num">Rejected</th><th scope="col" className="num">Duration</th></tr></thead>
                <tbody>
                  {detail.data.stages.map((s, i) => (
                    <tr key={i}>
                      <th scope="row">{s.stage}</th><td><RunStatus status={s.status} /></td>
                      <td className="num">{s.rows_in?.toLocaleString() ?? "–"}</td><td className="num">{s.rows_out?.toLocaleString() ?? "–"}</td>
                      <td className="num">{s.rows_rejected?.toLocaleString() ?? "–"}</td>
                      <td className="num">{s.duration_ms !== null ? `${(s.duration_ms / 1000).toFixed(1)} s` : "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>

          <Section title={`Data quality checks (${detail.data.quality.filter((q) => q.passed).length}/${detail.data.quality.length} passed)`} id="dq">
            <div className="table-wrap tall">
              <table className="table">
                <thead><tr><th scope="col">Check</th><th scope="col">Dataset</th><th scope="col">Column</th><th scope="col" className="num">Metric</th><th scope="col" className="num">Threshold</th><th scope="col">Result</th></tr></thead>
                <tbody>
                  {detail.data.quality.map((q, i) => (
                    <tr key={i}>
                      <th scope="row">{q.check_name}</th><td>{q.stage} / {q.dataset}</td><td>{q.column_name ?? "–"}</td>
                      <td className="num">{q.metric ?? "–"}</td><td className="num">{q.threshold ?? "–"}</td>
                      <td>{q.passed ? <span className="status good">✓ Pass</span> : <span className={`status ${q.severity === "error" ? "bad" : "warn"}`}>{q.severity === "error" ? "✕ Fail" : "⚠ Warning"}</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>

          <Section title="Dataset sources" id="sources">
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th scope="col">Source</th><th scope="col">License</th><th scope="col">SHA-256</th><th scope="col" className="num">Archive</th><th scope="col">Ingested</th></tr></thead>
                <tbody>
                  {detail.data.sources.map((s) => (
                    <tr key={s.sha256}>
                      <th scope="row">{s.title}</th><td>{s.license}</td><td><code title={s.sha256}>{s.sha256.slice(0, 12)}…</code></td>
                      <td className="num">{(s.archive_bytes / 1_048_576).toFixed(1)} MB</td><td>{fmtTime(s.ingested_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>
        </>
      )}
    </>
  );
}

function RunStatus({ status }: { status: string }) {
  const cls = status === "succeeded" || status === "success" || status === "ok" ? "good" : status === "failed" ? "bad" : "warn";
  const icon = cls === "good" ? "✓" : cls === "bad" ? "✕" : "○";
  return <span className={`status ${cls}`}>{icon} {status}</span>;
}

/** Top-level scalar metrics only; nested objects are summarised by key. */
function metricList(m: Json | null): [string, string][] {
  if (!m) return [];
  return Object.entries(m)
    .filter(([, v]) => typeof v === "number" || typeof v === "string" || typeof v === "boolean")
    .slice(0, 8)
    .map(([k, v]) => [k, typeof v === "number" ? (Number.isInteger(v) ? v.toLocaleString() : v.toFixed(3)) : String(v)]);
}

function ModelsTab() {
  const { data, error, loading, reload } = useApi<ModelRow[]>("/api/admin/models");
  if (loading && !data) return <Loading />;
  if (!data) return <ErrorBox error={error} onRetry={reload} />;
  return (
    <div className="grid two">
      {data.map((m) => (
        <article key={`${m.component}-${m.version}`} className="card">
          <div className="course-meta">{m.component}</div>
          <h3>{m.version} {m.is_active && <span className="badge src-llm">Active</span>}</h3>
          <p className="muted small">{m.approach} · published {fmtTime(m.published_at)}</p>
          <dl className="kv compact">
            {metricList(m.metrics).map(([k, v]) => (
              <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
            ))}
          </dl>
        </article>
      ))}
    </div>
  );
}

function UsersTab() {
  const { user: me } = useAuth();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 25;
  const { data, error, loading, reload, setData } = useApi<AdminUser[]>(`/api/admin/users${qs({ q: query, page, page_size: pageSize })}`);
  const [actionError, setActionError] = useState<unknown>(null);

  const patch = async (u: AdminUser, body: { role?: string; is_active?: boolean }, confirmText: string) => {
    if (!window.confirm(confirmText)) return;
    setActionError(null);
    try {
      const updated = await api<AdminUser>(`/api/admin/users/${u.id}`, { method: "PATCH", body });
      setData((rows) => rows?.map((r) => (r.id === u.id ? updated : r)) ?? null);
    } catch (e) {
      setActionError(e);
    }
  };

  return (
    <>
      <form className="filters" role="search" onSubmit={(e) => { e.preventDefault(); setPage(1); setQuery(q.trim()); }}>
        <div className="field">
          <label htmlFor="uq">Search users</label>
          <input id="uq" type="search" value={q} maxLength={100} placeholder="Email or name" onChange={(e) => setQ(e.target.value)} />
        </div>
        <button className="btn secondary" type="submit">Search</button>
      </form>
      <ErrorBox error={actionError} />
      {loading && !data && <Loading />}
      <ErrorBox error={error} onRetry={reload} />
      {data && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th scope="col">User</th><th scope="col">Role</th><th scope="col">Status</th><th scope="col">Joined</th><th scope="col">Last sign-in</th><th scope="col" className="num">Saved</th><th scope="col">Actions</th></tr></thead>
            <tbody>
              {data.length === 0 && <tr><td colSpan={7} className="muted">No users match.</td></tr>}
              {data.map((u) => {
                const self = u.id === me?.id;
                return (
                  <tr key={u.id}>
                    <th scope="row">{u.display_name}<div className="muted small">{u.email}</div></th>
                    <td>{u.role}</td>
                    <td>{u.is_active ? <span className="status good">✓ Active</span> : <span className="status bad">✕ Disabled</span>}</td>
                    <td>{fmtTime(u.created_at)}</td>
                    <td>{fmtTime(u.last_login_at)}</td>
                    <td className="num">{u.saved_courses}</td>
                    <td className="actions">
                      {self ? <span className="muted small">You</span> : (
                        <>
                          <button className="btn ghost small" onClick={() => patch(u, { role: u.role === "admin" ? "learner" : "admin" },
                            u.role === "admin" ? `Remove admin rights from ${u.email}?` : `Make ${u.email} an administrator?`)}>
                            {u.role === "admin" ? "Make learner" : "Make admin"}
                          </button>
                          <button className="btn ghost small" onClick={() => patch(u, { is_active: !u.is_active },
                            u.is_active ? `Disable ${u.email}? They will be signed out.` : `Re-enable ${u.email}?`)}>
                            {u.is_active ? "Disable" : "Enable"}
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {data && (
        <nav className="pagination" aria-label="Pagination">
          <button className="btn ghost small" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
          <span className="muted">Page {page}</span>
          <button className="btn ghost small" disabled={data.length < pageSize} onClick={() => setPage(page + 1)}>Next</button>
        </nav>
      )}
    </>
  );
}

function AuditTab() {
  const [page, setPage] = useState(1);
  const pageSize = 50;
  const { data, error, loading, reload } = useApi<AuditRow[]>(`/api/admin/audit${qs({ page, page_size: pageSize })}`);
  if (loading && !data) return <Loading />;
  if (!data) return <ErrorBox error={error} onRetry={reload} />;
  return (
    <>
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th scope="col">Time</th><th scope="col">Event</th><th scope="col">Actor</th><th scope="col" className="num">Target user</th><th scope="col">Details</th></tr></thead>
          <tbody>
            {data.length === 0 && <tr><td colSpan={5} className="muted">No audit events yet.</td></tr>}
            {data.map((a) => (
              <tr key={a.id}>
                <th scope="row">{fmtTime(a.at)}</th>
                <td><code>{a.event}</code></td>
                <td>{a.actor_email ?? "system"}</td>
                <td className="num">{a.target_id ?? "–"}</td>
                <td>{a.details && Object.keys(a.details).length > 0 ? <code className="details">{JSON.stringify(a.details)}</code> : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pagination page={page} pageSize={pageSize} total={(page - 1) * pageSize + data.length + (data.length === pageSize ? 1 : 0)} onPage={setPage} />
    </>
  );
}
