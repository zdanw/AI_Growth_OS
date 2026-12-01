import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { apiFetch } from "../api/client";

const TOKEN_KEY = "wi_access_token";

type AuthContextValue = {
  token: string | null;
  email: string | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  refreshMe: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(
    () => localStorage.getItem(TOKEN_KEY),
  );
  const [email, setEmail] = useState<string | null>(null);

  const logout = useCallback(() => {
    localStorage.removeItem(TOKEN_KEY);
    setToken(null);
    setEmail(null);
  }, []);

  const refreshMe = useCallback(async () => {
    if (!token) {
      setEmail(null);
      return;
    }
    try {
      const me = await apiFetch<{ email: string }>("/api/v1/auth/me", { token });
      setEmail(me.email);
    } catch {
      logout();
    }
  }, [token, logout]);

  const login = useCallback(async (loginEmail: string, password: string) => {
    const res = await apiFetch<{ access_token: string }>("/api/v1/auth/login", {
      method: "POST",
      body: { email: loginEmail, password },
    });
    localStorage.setItem(TOKEN_KEY, res.access_token);
    setToken(res.access_token);
    const me = await apiFetch<{ email: string }>("/api/v1/auth/me", {
      token: res.access_token,
    });
    setEmail(me.email);
  }, []);

  const value = useMemo(
    () => ({ token, email, login, logout, refreshMe }),
    [token, email, login, logout, refreshMe],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return ctx;
}
