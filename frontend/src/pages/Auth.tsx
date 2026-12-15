import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { ErrorBox } from "../components/ui";

// Only same-site paths are accepted as redirect targets (no open redirects).
// Same-site paths only: "/x" is allowed; "//host", "/\\host", absolute URLs and control characters are not.
export function safeNext(next: string | null): string {
  return next && /^\/(?![/\\])[^\\\u0000-\u001f]*$/.test(next) ? next : "/dashboard";
}

function Field({ id, label, error, hint, ...rest }: { id: string; label: string; error?: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} aria-invalid={!!error} aria-describedby={error ? `${id}-err` : hint ? `${id}-hint` : undefined} {...rest} />
      {hint && !error && <div id={`${id}-hint`} className="hint">{hint}</div>}
      {error && <div id={`${id}-err`} className="field-error">{error}</div>}
    </div>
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
    <div className="page narrow">
      <h1>Sign in</h1>
      <form className="form card" onSubmit={submit} noValidate>
        <ErrorBox error={error} />
        <Field id="email" label="E-mail" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <Field id="password" label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        <button className="btn primary" type="submit" disabled={busy || !email || !password}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <p className="muted">
          New here? <Link to="/register">Create an account</Link>
        </p>
      </form>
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
    <div className="page narrow">
      <h1>Create your account</h1>
      <form className="form card" onSubmit={submit} noValidate>
        <ErrorBox error={error} />
        <Field id="display_name" label="Name" autoComplete="nickname" maxLength={60} required value={form.display_name} onChange={set("display_name")} error={fields.display_name} />
        <Field id="email" label="E-mail" type="email" autoComplete="email" maxLength={254} required value={form.email} onChange={set("email")} error={fields.email} />
        <Field id="password" label="Password" type="password" autoComplete="new-password" maxLength={128} required value={form.password} onChange={set("password")}
          error={fields.password} hint="At least 10 characters. A short sentence is easy to remember and hard to guess." />
        <Field id="confirm" label="Repeat password" type="password" autoComplete="new-password" required value={form.confirm} onChange={set("confirm")}
          error={mismatch ? "Passwords do not match" : undefined} />
        <button className="btn primary" type="submit" disabled={busy || mismatch || !form.email || !form.password || !form.display_name}>
          {busy ? "Creating account…" : "Create account"}
        </button>
        <p className="muted">
          Already registered? <Link to="/login">Sign in</Link>
        </p>
      </form>
    </div>
  );
}
