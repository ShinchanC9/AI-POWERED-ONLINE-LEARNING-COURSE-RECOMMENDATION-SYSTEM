import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ApiError, api } from "../api/client";
import { LEVELS, type CourseCard as Course, type RecommendationsResponse, type User } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { CourseCard } from "../components/CourseCard";
import { SaveButton } from "../components/SaveButton";
import { ErrorBox, Loading, Section } from "../components/ui";
import { useApi } from "../hooks";

export function DashboardPage() {
  const { user } = useAuth();
  const saved = useApi<Course[]>("/api/me/saved");
  const recs = useApi<RecommendationsResponse>("/api/me/recommendations?k=6");
  const refreshAll = () => { saved.reload(); recs.reload(); };
  if (!user) return null;

  return (
    <div className="page">
      <h1>Hello, {user.display_name}</h1>
      <div className="two-col wide-left">
        <div>
          <Section title="Recommended for you" id="for-you">
            {recs.loading && !recs.data && <Loading />}
            <ErrorBox error={recs.error} onRetry={recs.reload} />
            {recs.data && recs.data.items.length === 0 && (
              <p className="empty">
                Save a few courses or add your interests, and suggestions based on them will appear here.{" "}
                <Link to="/recommend">Ask for recommendations</Link> or <Link to="/courses">browse courses</Link>.
              </p>
            )}
            <div className="grid two">
              {recs.data?.items.map((r) => (
                <CourseCard key={r.course.slug} course={r.course} footer={<SaveButton slug={r.course.slug} onChange={refreshAll} />}>
                  <ul className="reasons">{r.reasons.slice(0, 2).map((x) => <li key={x}>{x}</li>)}</ul>
                </CourseCard>
              ))}
            </div>
          </Section>

          <Section title={`Saved courses${saved.data ? ` (${saved.data.length})` : ""}`} id="saved">
            {saved.loading && !saved.data && <Loading />}
            <ErrorBox error={saved.error} onRetry={saved.reload} />
            {saved.data?.length === 0 && <p className="muted">Nothing saved yet. Use “Save course” on any course.</p>}
            <div className="grid two">
              {saved.data?.map((c) => (
                <CourseCard key={c.slug} course={c} footer={<SaveButton slug={c.slug} initial onChange={refreshAll} />} />
              ))}
            </div>
          </Section>
        </div>
        <aside className="stack">
          <ProfileForm user={user} onSaved={recs.reload} />
          <PasswordForm />
        </aside>
      </div>
    </div>
  );
}

function ProfileForm({ user, onSaved }: { user: User; onSaved: () => void }) {
  const { setUser } = useAuth();
  const [name, setName] = useState(user.display_name);
  const [level, setLevel] = useState(user.preferred_level ? String(user.preferred_level) : "");
  const [interests, setInterests] = useState<string[]>(user.interests);
  const [draft, setDraft] = useState("");
  const [status, setStatus] = useState<{ error?: unknown; ok?: boolean }>({});

  const add = () => {
    const t = draft.trim().replace(/\s+/g, " ");
    if (t.length >= 2 && interests.length < 10 && !interests.some((i) => i.toLowerCase() === t.toLowerCase())) {
      setInterests([...interests, t.slice(0, 60)]);
    }
    setDraft("");
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setStatus({});
    try {
      const u = await api<User>("/api/me", { method: "PATCH", body: {
        display_name: name.trim(), preferred_level: level ? Number(level) : null, interests } });
      setUser(u);
      setStatus({ ok: true });
      onSaved();
    } catch (err) {
      setStatus({ error: err });
    }
  };

  return (
    <form className="card form" onSubmit={submit}>
      <h2 className="h3">Learning profile</h2>
      <ErrorBox error={status.error} />
      <div className="field">
        <label htmlFor="pn">Name</label>
        <input id="pn" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="pl">Level</label>
        <select id="pl" value={level} onChange={(e) => setLevel(e.target.value)}>
          <option value="">Not set</option>
          {LEVELS.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
        </select>
      </div>
      <div className="field">
        <label htmlFor="pi">Interests ({interests.length}/10)</label>
        <div className="tag-input">
          {interests.map((i) => (
            <span key={i} className="chip static">
              {i}
              <button type="button" aria-label={`Remove ${i}`} onClick={() => setInterests(interests.filter((x) => x !== i))}>×</button>
            </span>
          ))}
          <input id="pi" value={draft} maxLength={60} placeholder={interests.length < 10 ? "Add and press Enter" : "Limit reached"}
            disabled={interests.length >= 10} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); } }} onBlur={add} />
        </div>
      </div>
      <button className="btn primary" type="submit">Save profile</button>
      {status.ok && <p className="ok" role="status">Saved. Your recommendations were updated.</p>}
    </form>
  );
}

function PasswordForm() {
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [status, setStatus] = useState<{ error?: unknown; ok?: boolean }>({});
  const fields = status.error instanceof ApiError ? status.error.fieldErrors : {};
  const pwError = fields.password ?? fields.new_password;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setStatus({});
    try {
      await api<void>("/api/auth/change-password", { method: "POST", body: { current_password: cur, new_password: next } });
      setStatus({ ok: true });
      setCur("");
      setNext("");
    } catch (err) {
      setStatus({ error: err });
    }
  };
  return (
    <form className="card form" onSubmit={submit}>
      <h2 className="h3">Change password</h2>
      <ErrorBox error={status.error} />
      <div className="field">
        <label htmlFor="cp">Current password</label>
        <input id="cp" type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="np">New password</label>
        <input id="np" type="password" autoComplete="new-password" maxLength={128} value={next} onChange={(e) => setNext(e.target.value)} aria-invalid={!!pwError} />
        {pwError && <div className="field-error">{pwError}</div>}
      </div>
      <button className="btn secondary" type="submit" disabled={!cur || !next}>Change password</button>
      {status.ok && <p className="ok" role="status">Password changed. Other devices were signed out.</p>}
    </form>
  );
}
