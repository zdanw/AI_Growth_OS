import { useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useCachedQuery } from "../api/hooks";
import type {
  DashboardResponse,
  DataHealthResponse,
  SearchOverviewResponse,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { BarList, DonutChart, TimeSeriesChart } from "../components/charts";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import {
  dashboardCacheKey,
  dataHealthCacheKey,
  searchOverviewCacheKey,
} from "../lib/cacheKeys";
import { useSite } from "../site/SiteContext";

const WINDOW_OPTIONS = [7, 14, 28, 90];

function formatPercent(value: number | null): string {
  if (value == null) return "—";
  return `${(value * 100).toFixed(2)}%`;
}

function formatPosition(value: number | null): string {
  if (value == null) return "—";
  return value.toFixed(1);
}

export function DashboardPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();
  const [windowDays, setWindowDays] = useState<number>(28);

  const dashKey = siteId
    ? dashboardCacheKey({ siteId, channel: "organic", windowDays })
    : null;
  const dashPath = siteId
    ? `/api/v1/sites/${siteId}/dashboard?channel=organic&window_days=${windowDays}`
    : null;
  const dash = useCachedQuery<DashboardResponse>(dashKey, dashPath, token);

  const searchKey = siteId ? searchOverviewCacheKey(siteId, windowDays) : null;
  const searchPath = siteId
    ? `/api/v1/sites/${siteId}/search-overview?window_days=${windowDays}`
    : null;
  const search = useCachedQuery<SearchOverviewResponse>(searchKey, searchPath, token);

  const healthKey = siteId ? dataHealthCacheKey(siteId) : null;
  const healthPath = siteId ? `/api/v1/sites/${siteId}/data-health` : null;
  const health = useCachedQuery<DataHealthResponse>(healthKey, healthPath, token);

  if (!siteId) {
    return (
      <div className="panel">
        <h1>{t("dashboard.title")}</h1>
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
        <h1>{t("dashboard.title")}</h1>
        <p className="muted">{t("dashboard.intro")}</p>
      </header>

      <div className="toolbar">
        <label>
          <span>{t("pages.window")}</span>
          <select
            value={String(windowDays)}
            onChange={(e) => setWindowDays(Number(e.target.value))}
          >
            {WINDOW_OPTIONS.map((days) => (
              <option key={days} value={String(days)}>
                {t("pages.windowOption", { days })}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="secondary" onClick={search.refetch}>
          {t("common.refresh")}
        </button>
      </div>

      {search.loading ? <p className="muted">{t("common.loading")}</p> : null}
      {search.error ? (
        <p className="error">{apiErrorMessage(search.error, t)}</p>
      ) : null}

      {search.data ? (
        <>
          <div className="metric-grid metric-grid-4">
            <div className="metric-card">
              <div className="metric-label">{t("dashboard.gscClicks")}</div>
              <div className="metric-value">{search.data.totals.clicks}</div>
            </div>
            <div className="metric-card">
              <div className="metric-label">{t("dashboard.gscImpressions")}</div>
              <div className="metric-value">{search.data.totals.impressions}</div>
            </div>
            <div className="metric-card">
              <div className="metric-label">{t("dashboard.gscCtr")}</div>
              <div className="metric-value">{formatPercent(search.data.totals.ctr)}</div>
            </div>
            <div className="metric-card">
              <div className="metric-label">{t("dashboard.gscPosition")}</div>
              <div className="metric-value">
                {formatPosition(search.data.totals.avg_position)}
              </div>
            </div>
          </div>

          <section className="panel">
            <h2>{t("dashboard.searchTrend")}</h2>
            <TimeSeriesChart series={search.data.series} />
          </section>

          <div className="chart-two-col">
            <section className="panel">
              <h2>{t("dashboard.topPages")}</h2>
              <BarList
                items={search.data.top_pages as unknown as Array<Record<string, unknown>>}
                valueKey="clicks"
                labelKey="url"
              />
            </section>
            <section className="panel">
              <h2>{t("dashboard.topQueries")}</h2>
              <BarList
                items={search.data.top_queries as unknown as Array<Record<string, unknown>>}
                valueKey="clicks"
                labelKey="query"
              />
            </section>
          </div>
        </>
      ) : null}

      <div className="chart-two-col">
        <section className="panel">
          <h2>{t("dataSources.health")}</h2>
          {health.loading ? <p className="muted">{t("common.loading")}</p> : null}
          {health.error ? (
            <p className="error">{apiErrorMessage(health.error, t)}</p>
          ) : null}
          {health.data ? (
            <DonutChart
              coverage={health.data.coverage}
              partial={health.data.partial}
              failed={health.data.failed}
            />
          ) : null}
        </section>

        <section className="panel">
          <h2>{t("dashboard.summary")}</h2>
          {dash.loading ? <p className="muted">{t("common.loading")}</p> : null}
          {dash.error ? (
            <p className="error">{apiErrorMessage(dash.error, t)}</p>
          ) : null}
          {dash.data ? (
            <ul className="summary-list">
              <li>
                <span className="muted">{t("dashboard.rankablePages")}</span>
                <strong>{dash.data.rankable_page_count}</strong>
              </li>
              <li>
                <span className="muted">{t("dashboard.totalRealized")}</span>
                <strong>
                  {dash.data.total_landing_page_realized_value ?? "—"}{" "}
                  {dash.data.value_currency ?? ""}
                </strong>
              </li>
              <li>
                <span className="muted">{t("dashboard.headStale")}</span>
                <strong>{dash.data.head_is_stale ? t("common.yes") : t("common.no")}</strong>
              </li>
            </ul>
          ) : null}
          {dash.data && dash.data.rankable_page_count === 0 ? (
            <p className="muted">
              {t("dashboard.emptyHint")}{" "}
              <Link to="/business-profile">{t("nav.businessProfile")}</Link>
              {" · "}
              <Link to="/data-sources">{t("nav.dataSources")}</Link>
            </p>
          ) : null}
        </section>
      </div>
    </div>
  );
}
