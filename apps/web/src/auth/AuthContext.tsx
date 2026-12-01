import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { apiFetch } from "../api/client";
import i18n from "../i18n";
import { siteQueryCache } from "../lib/siteQueryCache";
import {
  applyDocumentLang,
  isAppLocale,
  setStoredLocale,
  type AppLocale,
} from "../lib/localeStorage";
import { SITE_STORAGE_KEY } from "../site/siteStorage";

const TOKEN_KEY = "wi_access_token";

type MeResponse = {
  email: string;
  locale: string;
};

type AuthContextValue = {
  token: string | null;
  email: string | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  refreshMe: () => Promise<void>;
  setLocale: (locale: AppLocale) => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

function applyAccountLocale(locale: string): void {
  if (!isAppLocale(locale)) return;
  void i18n.changeLanguage(locale);
  setStoredLocale(locale);
  applyDocumentLang(locale);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(
    () => localStorage.getItem(TOKEN_KEY),
  );
  const [email, setEmail] = useState<string | null>(null);

  const logout = useCallback(() => {
    // Drop in-memory site-scoped query results so the next session cannot see them.
    siteQueryCache.clear();
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(SITE_STORAGE_KEY);
    setToken(null);
    setEmail(null);
  }, []);

  const refreshMe = useCallback(async () => {
    if (!token) {
      setEmail(null);
      return;
    }
    try {
      const me = await apiFetch<MeResponse>("/api/v1/auth/me", { token });
      setEmail(me.email);
      applyAccountLocale(me.locale);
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
    const me = await apiFetch<MeResponse>("/api/v1/auth/me", {
      token: res.access_token,
    });
    setEmail(me.email);
    applyAccountLocale(me.locale);
  }, []);

  const setLocale = useCallback(
    async (locale: AppLocale) => {
      const prev = isAppLocale(i18n.language) ? i18n.language : "zh-CN";
      await i18n.changeLanguage(locale);
      setStoredLocale(locale);
      applyDocumentLang(locale);
      if (!token) return;
      try {
        await apiFetch<MeResponse>("/api/v1/auth/me", {
          method: "PATCH",
          token,
          body: { locale },
        });
      } catch (err) {
        await i18n.changeLanguage(prev);
        setStoredLocale(prev);
        applyDocumentLang(prev);
        throw err;
      }
    },
    [token],
  );

  const value = useMemo(
    () => ({ token, email, login, logout, refreshMe, setLocale }),
    [token, email, login, logout, refreshMe, setLocale],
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
