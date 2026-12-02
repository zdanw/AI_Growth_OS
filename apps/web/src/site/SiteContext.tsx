import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { apiFetch } from "../api/client";
import type { Site } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { siteQueryCache } from "../lib/siteQueryCache";
import { SITE_STORAGE_KEY } from "./siteStorage";

type SiteContextValue = {
  siteId: string | null;
  site: Site | null;
  setSite: (site: Site | null) => void;
};

const SiteContext = createContext<SiteContextValue | null>(null);

export function SiteProvider({ children }: { children: ReactNode }) {
  const { token } = useAuth();
  const [site, setSiteState] = useState<Site | null>(null);
  const [siteId, setSiteId] = useState<string | null>(
    () => localStorage.getItem(SITE_STORAGE_KEY),
  );

  // Auth logout clears storage + cache; reset React site selection too.
  useEffect(() => {
    if (!token) {
      setSiteState(null);
      setSiteId(null);
      localStorage.removeItem(SITE_STORAGE_KEY);
    }
  }, [token]);

  // Restore site label after refresh (localStorage only keeps siteId).
  useEffect(() => {
    if (!token || !siteId) return;
    if (site?.id === siteId) return;
    let cancelled = false;
    apiFetch<Site>(`/api/v1/sites/${siteId}`, { token })
      .then((fetched) => {
        if (!cancelled) setSiteState(fetched);
      })
      .catch(() => {
        if (!cancelled) {
          setSiteState(null);
          setSiteId(null);
          localStorage.removeItem(SITE_STORAGE_KEY);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, siteId, site?.id]);

  const setSite = useCallback((next: Site | null) => {
    setSiteState(next);
    const nextId = next?.id ?? null;
    setSiteId((prev) => {
      if (prev && nextId && prev !== nextId) {
        // Switching sites: do not keep serving previous site's cached ranking.
        siteQueryCache.invalidateSite(prev);
      }
      if (nextId) {
        localStorage.setItem(SITE_STORAGE_KEY, nextId);
      } else {
        localStorage.removeItem(SITE_STORAGE_KEY);
      }
      return nextId;
    });
  }, []);

  const value = useMemo(
    () => ({ siteId, site, setSite }),
    [siteId, site, setSite],
  );

  return <SiteContext.Provider value={value}>{children}</SiteContext.Provider>;
}

export function useSite(): SiteContextValue {
  const ctx = useContext(SiteContext);
  if (!ctx) {
    throw new Error("useSite must be used within SiteProvider");
  }
  return ctx;
}
