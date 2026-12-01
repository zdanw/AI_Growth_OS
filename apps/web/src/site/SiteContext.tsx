import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import type { Site } from "../api/types";
import { siteQueryCache } from "../lib/siteQueryCache";

const SITE_KEY = "wi_selected_site_id";

type SiteContextValue = {
  siteId: string | null;
  site: Site | null;
  setSite: (site: Site | null) => void;
};

const SiteContext = createContext<SiteContextValue | null>(null);

export function SiteProvider({ children }: { children: ReactNode }) {
  const [site, setSiteState] = useState<Site | null>(null);
  const [siteId, setSiteId] = useState<string | null>(
    () => localStorage.getItem(SITE_KEY),
  );

  const setSite = useCallback((next: Site | null) => {
    setSiteState(next);
    const nextId = next?.id ?? null;
    setSiteId((prev) => {
      if (prev && nextId && prev !== nextId) {
        // Switching sites: do not keep serving previous site's cached ranking.
        siteQueryCache.invalidateSite(prev);
      }
      if (nextId) {
        localStorage.setItem(SITE_KEY, nextId);
      } else {
        localStorage.removeItem(SITE_KEY);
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
