import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { User } from "../api/types";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<User>;
  register: (email: string, password: string, displayName: string) => Promise<User>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  setUser: (u: User) => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const s = await api<{ authenticated: boolean; user: User | null }>("/api/auth/session");
      setUser(s.user);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const value = useMemo<AuthState>(() => ({
    user,
    loading,
    refresh,
    setUser,
    login: async (email, password) => {
      const u = await api<User>("/api/auth/login", { method: "POST", body: { email, password } });
      setUser(u);
      return u;
    },
    register: async (email, password, display_name) => {
      const u = await api<User>("/api/auth/register", { method: "POST", body: { email, password, display_name } });
      setUser(u);
      return u;
    },
    logout: async () => {
      try {
        await api<void>("/api/auth/logout", { method: "POST" });
      } finally {
        setUser(null);
      }
    },
  }), [user, loading, refresh]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
