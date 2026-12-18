import { Suspense, lazy, useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { GalaxyDomain } from "../components/Galaxy";
import { ErrorBox, compact } from "../components/ui";
import { useApi } from "../hooks";

const CourseGalaxy = lazy(() => import("../components/Galaxy"));

// Only same-site paths are accepted as redirect targets (no open redirects).
// Same-site paths only: "/x" is allowed; "//host", "/\\host", absolute URLs and control characters are not.
export function safeNext(next: string | null): string {
  return next && /^\/(?![/\\])[^\\\u0000-\u001f]*$/.test(next) ? next : "/dashboard";
}

type FieldProps = { id: string; label: string; error?: string; hint?: ReactNode; reveal?: boolean } & React.InputHTMLAttributes<HTMLInputElement>;

function Field({ id, label, error, hint, reveal, type, ...rest }: FieldProps) {
  const [shown, setShown] = useState(false);
  const input = (
    <input id={id} name={id} type={reveal && shown ? "text" : type} aria-invalid={!!error}
      aria-describedby={error ? `${id}-err` : hint ? `${id}-hint` : undefined} {...rest} />
  );
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {reveal ? (
        <div className="input-wrap">
          {input}
          <button type="button" className="pw-toggle" aria-controls={id} aria-pressed={shown} onClick={() => setShown(!shown)}>
            {shown ? "Hide" : "Show"}
            <span className="sr-only"> password</span>
          </button>
        </div>
      ) : input}
      {hint && !error && <div id={`${id}-hint`} className="hint">{hint}</div>}
      {error && <div id={`${id}-err`} className="field-error" role="alert">{error}</div>}
    </div>
  );
}

/** Rough guidance only; the server enforces the real password policy. */
function strength(pw: string): 0 | 1 | 2 | 3 | 4 {
  if (!pw) return 0;
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(pw)).length;
  if (pw.length < 10) return 1;
  if (pw.length >= 20 || (pw.length >= 14 && classes >= 3)) return 4;
  if (pw.length >= 14 || classes >= 3) return 3;
  return 2;
}
const STRENGTH_LABEL = ["", "Too short", "Fair", "Good", "Strong"];

interface Overview {
  totals: { courses: number; reviews: number; skills: number };
  domains: GalaxyDomain[];
}

/** The right-hand panel: a calm version of the course galaxy, with live dataset facts. */
function AuthAside({ title }: { title: string }) {
  const { data } = useApi<Overview>("/api/analytics/overview");
  return (
    <aside className="auth-aside" aria-label="About CourseCompass">
      {data && data.domains.length > 0 && (
        <Suspense fallback={null}>
          <CourseGalaxy domains={data.domains} mode="ambient" />
        </Suspense>
      )}
      <div className="auth-aside-copy">
        <p className="eyebrow"><span className="tick green" aria-hidden="true" />CourseCompass</p>
        <h2>{title}</h2>
        {data && (
          <div className="auth-facts">
            <div><b>{data.totals.courses.toLocaleString()}</b><span>courses</span></div>
            <div><b>{compact(data.totals.reviews)}</b><span>reviews read</span></div>
            <div><b>{compact(data.totals.skills)}</b><span>skills</span></div>
          </div>
        )}
      </div>
    </aside>
  );
}

export function LoginPage() {
  const { user, login } = useAuth();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={safeNext(params.get("next"))} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      navigate(safeNext(params.get("next")), { replace: true });
    } catch (err) {
      setError(err);
      setPassword("");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <div className="auth-main">
        <div className="auth-card">
          <p className="eyebrow"><span className="tick" aria-hidden="true" />Welcome back</p>
          <h1>Sign in</h1>
          <p className="lead">Pick up your saved courses and personal recommendations.</p>
          <form className="form card" onSubmit={submit} noValidate>
            <ErrorBox error={error} />
            <Field id="email" label="E-mail" type="email" autoComplete="email" spellCheck={false} inputMode="email" required
              placeholder="you@example.org…" value={email} onChange={(e) => setEmail(e.target.value)} />
            <Field id="password" label="Password" type="password" autoComplete="current-password" required reveal
              value={password} onChange={(e) => setPassword(e.target.value)} />
            <button className="btn primary" type="submit" disabled={busy || !email || !password}>
              {busy ? <><span className="spinner small" aria-hidden="true" /> Signing in…</> : "Sign In"}
            </button>
          </form>
          <p className="auth-switch">
            New here? <Link to="/register">Create a free account</Link>
          </p>
        </div>
      </div>
      <AuthAside title="Courses ranked by what learners actually said." />
    </div>
  );
}

export function RegisterPage() {
  const { user, register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({ email: "", display_name: "", password: "", confirm: "" });
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to="/dashboard" replace />;
  const fields = error instanceof ApiError ? error.fieldErrors : {};
  const mismatch = form.confirm.length > 0 && form.confirm !== form.password;
  const score = strength(form.password);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (mismatch) return;
    setBusy(true);
    setError(null);
    try {
      await register(form.email, form.password, form.display_name);
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  return (
    <div className="auth">
      <div className="auth-main">
        <div className="auth-card">
          <p className="eyebrow"><span className="tick green" aria-hidden="true" />Free account</p>
          <h1>Create your account</h1>
          <p className="lead">Save courses, set your level and interests, and get recommendations that learn from your list.</p>
          <form className="form card" onSubmit={submit} noValidate>
            <ErrorBox error={error} />
            <Field id="display_name" label="Name" autoComplete="nickname" maxLength={60} required value={form.display_name}
              onChange={set("display_name")} error={fields.display_name} />
            <Field id="email" label="E-mail" type="email" autoComplete="email" spellCheck={false} inputMode="email" maxLength={254} required
              placeholder="you@example.org…" value={form.email} onChange={set("email")} error={fields.email} />
            <Field id="password" label="Password" type="password" autoComplete="new-password" maxLength={128} required reveal
              value={form.password} onChange={set("password")} error={fields.password}
              hint={
                <>
                  <span className="pw-meter" data-score={score} aria-hidden="true"><span /><span /><span /><span /></span>
                  <span aria-live="polite">{score ? `${STRENGTH_LABEL[score]}. ` : ""}</span>
                  At least 10 characters. A short sentence is easy to remember and hard to guess.
                </>
              } />
            <Field id="confirm" label="Repeat password" type="password" autoComplete="new-password" required reveal value={form.confirm}
              onChange={set("confirm")} error={mismatch ? "Passwords do not match. Retype the password above." : undefined} />
            <button className="btn primary" type="submit" disabled={busy || mismatch || !form.email || !form.password || !form.display_name}>
              {busy ? <><span className="spinner small" aria-hidden="true" /> Creating account…</> : "Create Account"}
            </button>
          </form>
          <p className="auth-switch">
            Already registered? <Link to="/login">Sign in</Link>
          </p>
        </div>
      </div>
      <AuthAside title="Your shortlist, explained course by course." />
    </div>
  );
}
