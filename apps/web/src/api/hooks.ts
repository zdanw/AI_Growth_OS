import { useEffect, useState } from "react";
import { apiFetch } from "./client";
import { siteQueryCache } from "../lib/siteQueryCache";

type UseCachedQueryResult<T> = {
  data: T | null;
  error: string | null;
  loading: boolean;
  refetch: () => void;
};

/**
 * Fetches JSON and caches by an explicit key that MUST include siteId.
 * Switching siteId changes the key — another site's ranking cannot be reused.
 */
export function useCachedQuery<T>(
  key: string | null,
  path: string | null,
  token: string | null,
): UseCachedQueryResult<T> {
  const [data, setData] = useState<T | null>(() =>
    key ? (siteQueryCache.get<T>(key) ?? null) : null,
  );
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!key || !path || !token) {
      setData(null);
      setError(null);
      setLoading(false);
      return;
    }

    const cached = siteQueryCache.get<T>(key);
    if (cached !== undefined) {
      setData(cached);
      setError(null);
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);
    apiFetch<T>(path, { token, signal: controller.signal })
      .then((result) => {
        siteQueryCache.set(key, result);
        setData(result);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setData(null);
        setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [key, path, token, tick]);

  return {
    data,
    error,
    loading,
    refetch: () => {
      if (key) siteQueryCache.delete(key);
      setTick((t) => t + 1);
    },
  };
}
