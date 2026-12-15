import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { apiFetch } from "../api/client";
import { useCachedQuery } from "../api/hooks";
import type { SyncJob } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { StatusBadge } from "../components/RankingTable";
import { apiErrorMessage } from "../lib/apiErrorMessage";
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

const POLL_INTERVAL_MS = 5000;

function defaultSyncRange(): { start: string; end: string } {
  // 站点时区近似用本地时区取「昨天」；站点时区不同时后端仍会校验
  const d = new Date();
  d.setDate(d.getDate() - 1);
  const end = d.toISOString().slice(0, 10);
  const s = new Date(d);
  s.setDate(s.getDate() - 27);
  const start = s.toISOString().slice(0, 10);
  return { start, end };
}

export function SyncJobsPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const initial = defaultSyncRange();
  const [startDate, setStartDate] = useState<string>(initial.start);
  const [endDate, setEndDate] = useState<string>(initial.end);

  const syncKey = siteId ? syncJobsCacheKey(siteId) : null;
  const syncPath = siteId ? `/api/v1/sites/${siteId}/sync/jobs` : null;
  const sync = useCachedQuery<SyncList>(syncKey, syncPath, token);

  const crawlKey = siteId ? `crawl-jobs:${siteId}` : null;
  const crawlPath = siteId ? `/api/v1/sites/${siteId}/crawl/jobs` : null;
  const crawl = useCachedQuery<CrawlList>(crawlKey, crawlPath, token);

  // Poll while the page is open so pending/running jobs settle without a manual refresh.
  useEffect(() => {
    if (!siteId || !token) return;
    const timer = window.setInterval(() => {
      sync.refetch();
      crawl.refetch();
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [siteId, token]); // refetch helpers only touch state; key follows siteId

  async function trigger(source: "gsc" | "ga4") {
    if (!siteId || !token) return;
    setError(null);
    setMessage(null);
    try {
      const job = await apiFetch<SyncJob>(`/api/v1/sites/${siteId}/sync/jobs`, {
        method: "POST",
        token,
        body: { source, start_date: startDate, end_date: endDate },
      });
      setMessage(
        t("syncJobs.createdJob", {
          source,
          id: job.id,
          status: job.status,
        }),
      );
      if (syncKey) siteQueryCache.delete(syncKey);
      sync.refetch();
    } catch (err) {
      setError(apiErrorMessage(err, t));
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
      setError(apiErrorMessage(err, t));
    }
  }

  if (!siteId) {
    return (
      <div className="panel">
        <h1>{t("syncJobs.title")}</h1>
        <p>
          {t("common.selectSiteFirst")}{" "}
          <Link to="/sites">{t("nav.sites")}</Link>
        </p>
      </div>
    );
  }

  return (
    <div className="stack">
      <header className="page-header">
        <h1>{t("syncJobs.title")}</h1>
        <p className="muted">{t("syncJobs.intro")}</p>
      </header>

      <div className="toolbar">
        <label>
          <span>{t("syncJobs.startDate")}</span>
          <input
            type="date"
            value={startDate}
            max={endDate}
            onChange={(e) => setStartDate(e.target.value)}
          />
        </label>
        <label>
          <span>{t("syncJobs.endDate")}</span>
          <input
            type="date"
            value={endDate}
            min={startDate}
            onChange={(e) => setEndDate(e.target.value)}
          />
        </label>
        <button type="button" onClick={() => void trigger("gsc")}>
          {t("syncJobs.syncGsc")}
        </button>
        <button type="button" onClick={() => void trigger("ga4")}>
          {t("syncJobs.syncGa4")}
        </button>
        <button type="button" className="secondary" onClick={() => void triggerCrawl()}>
          {t("syncJobs.triggerCrawl")}
        </button>
        <button
          type="button"
          className="secondary"
          onClick={() => {
            sync.refetch();
            crawl.refetch();
          }}
        >
          {t("common.refresh")}
        </button>
      </div>
      {message ? <p className="muted">{message}</p> : null}
      {error ? <p className="error">{error}</p> : null}

      <section className="panel">
        <h2>{t("syncJobs.syncJobsHeading")}</h2>
        {sync.loading ? <p className="muted">{t("common.loading")}</p> : null}
        {sync.error ? (
          <p className="error">{apiErrorMessage(sync.error, t)}</p>
        ) : null}
        {(sync.data?.items ?? []).length === 0 && !sync.loading ? (
          <p className="muted">{t("syncJobs.emptySync")}</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t("syncJobs.source")}</th>
                  <th>{t("syncJobs.status")}</th>
                  <th>{t("syncJobs.created")}</th>
                  <th>{t("syncJobs.error")}</th>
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
          </div>
        )}
      </section>

      <section className="panel">
        <h2>{t("syncJobs.crawlJobsHeading")}</h2>
        {crawl.loading ? <p className="muted">{t("common.loading")}</p> : null}
        {crawl.error ? (
          <p className="error">{apiErrorMessage(crawl.error, t)}</p>
        ) : null}
        {(crawl.data?.items ?? []).length === 0 && !crawl.loading ? (
          <p className="muted">{t("syncJobs.emptyCrawl")}</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t("syncJobs.status")}</th>
                  <th>{t("syncJobs.urlLimit")}</th>
                  <th>{t("syncJobs.robots")}</th>
                  <th>{t("syncJobs.created")}</th>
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
          </div>
        )}
      </section>
    </div>
  );
}
