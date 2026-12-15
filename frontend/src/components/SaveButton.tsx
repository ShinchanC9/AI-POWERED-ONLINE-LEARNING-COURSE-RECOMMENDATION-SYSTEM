import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";

export function SaveButton({ slug, initial = false, onChange }: { slug: string; initial?: boolean; onChange?: (saved: boolean) => void }) {
  const { user } = useAuth();
  const [saved, setSaved] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (!user) {
    return (
      <Link className="btn ghost small" to="/login">
        Sign in to save
      </Link>
    );
  }
  const toggle = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api<void>(`/api/me/saved/${encodeURIComponent(slug)}`, { method: saved ? "DELETE" : "PUT" });
      setSaved(!saved);
      onChange?.(!saved);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <span className="save">
      <button className={saved ? "btn secondary small" : "btn ghost small"} aria-pressed={saved} disabled={busy} onClick={toggle}>
        {saved ? "✓ Saved" : "Save course"}
      </button>
      {err && <span className="field-error"> {err}</span>}
    </span>
  );
}
