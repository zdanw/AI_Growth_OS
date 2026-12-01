import { useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../api/client";
import { useCachedQuery } from "../api/hooks";
import type { SyncJob } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { StatusBadge } from "../components/RankingTable";
import { syncJobsCacheKey } from "../lib/cacheKeys";
import { siteQueryCache } from "../lib/siteQueryCache";
import { useSite } from "../site/SiteContext";

type SyncList = { items: SyncJob[]; next_cursor: string | null };
type CrawlList = {
  items: Array<{
    id: string;
    status: string;
    created_at: string;
    url_limit: number;
    robots_mode: string;
  }>;
  next_cursor: string | null;
};

export function SyncJobsPage() {
  const { token } = useAuth();
  const { siteId } = useSite();
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const syncKey = siteId ? syncJobsCacheKey(siteId) : null;
  const syncPath = siteId ? `/api/v1/sites/${siteId}/sync/jobs` : null;
  const sync = useCachedQuery<SyncList>(syncKey, syncPath, token);

  const crawlKey = siteId ? `crawl-jobs:${siteId}` : null;
  const crawlPath = siteId ? `/api/v1/sites/${siteId}/crawl/jobs` : null;
  const crawl = useCachedQuery<CrawlList>(crawlKey, crawlPath, token);

  async function trigger(source: "gsc" | "ga4") {
    if (!siteId || !token) return;
    setError(null);
    setMessage(null);
    try {
      const job = await apiFetch<SyncJob>(`/api/v1/sites/${siteId}/sync/jobs`, {
        method: "POST",
        token,
        body: { source },
      });
      setMessage(`Created ${source} sync job ${job.id} (${job.status}).`);
      if (syncKey) siteQueryCache.delete(syncKey);
      sync.refetch();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function triggerCrawl() {
    if (!siteId || !token) return;
    setError(null);
    setMessage(null);
    try {
      await apiFetch(`/api/v1/sites/${siteId}/crawl/jobs`, {
        method: "POST",
        token,
        body: {},
      });
    } catch (err) {
      // Honest gap: crawl trigger not implemented.
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  if (!siteId) {
    return (
      <div className="panel">
        <h1>Sync Jobs</h1>
        <p>
          Select a site first on <Link to="/sites">Sites</Link>.
        </p>
      </div>
    );
  }

  return (
    <div className="stack">
      <h1>Sync Jobs</h1>
      <p className="muted">
        Trigger GSC/GA4 sync locks. Crawl trigger is listed but not faked when the worker
        is incomplete.
      </p>

      <div className="row panel">
        <button type="button" onClick={() => void trigger("gsc")}>
          Sync GSC
        </button>
        <button type="button" onClick={() => void trigger("ga4")}>
          Sync GA4
        </button>
        <button type="button" className="secondary" onClick={() => void triggerCrawl()}>
          Trigger crawl
        </button>
        <button
          type="button"
          className="secondary"
          onClick={() => {
            sync.refetch();
            crawl.refetch();
          }}
        >
          Refresh
        </button>
      </div>
      {message ? <p className="muted">{message}</p> : null}
      {error ? <p className="error">{error}</p> : null}

      <section className="panel">
        <h2>Sync jobs</h2>
        {sync.loading ? <p className="muted">Loading…</p> : null}
        {sync.error ? <p className="error">{sync.error}</p> : null}
        <table>
          <thead>
            <tr>
              <th>Source</th>
              <th>Status</th>
              <th>Created</th>
              <th>Error</th>
            </tr>
          </thead>
          <tbody>
            {(sync.data?.items ?? []).map((job) => (
              <tr key={job.id}>
                <td>{job.source}</td>
                <td>
                  <StatusBadge status={job.status} />
                </td>
                <td>{job.created_at}</td>
                <td>{job.error ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>Crawl jobs</h2>
        {crawl.loading ? <p className="muted">Loading…</p> : null}
        {crawl.error ? <p className="error">{crawl.error}</p> : null}
        <table>
          <thead>
            <tr>
              <th>Status</th>
              <th>URL limit</th>
              <th>Robots</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {(crawl.data?.items ?? []).map((job) => (
              <tr key={job.id}>
                <td>
                  <StatusBadge status={job.status} />
                </td>
                <td>{job.url_limit}</td>
                <td>{job.robots_mode}</td>
                <td>{job.created_at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
