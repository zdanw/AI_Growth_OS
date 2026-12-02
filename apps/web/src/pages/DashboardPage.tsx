import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useCachedQuery } from "../api/hooks";
import type { DashboardResponse, PageValuesResponse } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { RankingTable } from "../components/RankingTable";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import { dashboardCacheKey, pageValuesCacheKey } from "../lib/cacheKeys";
import { useSite } from "../site/SiteContext";

const CHANNEL = "organic";
const WINDOW_DAYS = 28;

export function DashboardPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();

  const dashKey = siteId
    ? dashboardCacheKey({ siteId, channel: CHANNEL, windowDays: WINDOW_DAYS })
    : null;
  const dashPath = siteId
    ? `/api/v1/sites/${siteId}/dashboard?channel=${CHANNEL}&window_days=${WINDOW_DAYS}`
    : null;
  const dash = useCachedQuery<DashboardResponse>(dashKey, dashPath, token);

  const rankingKey = siteId
    ? pageValuesCacheKey({
        siteId,
        channel: CHANNEL,
        windowDays: WINDOW_DAYS,
        onlyRankable: true,
      })
    : null;
  const rankingPath = siteId
    ? `/api/v1/sites/${siteId}/page-values?channel=${CHANNEL}&window_days=${WINDOW_DAYS}&only_rankable=true`
    : null;
  const ranking = useCachedQuery<PageValuesResponse>(rankingKey, rankingPath, token);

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

      {dash.loading ? <p className="muted">{t("common.loading")}</p> : null}
      {dash.error ? (
        <p className="error">{apiErrorMessage(dash.error, t)}</p>
      ) : null}
      {dash.data ? (
        <div className="metric-grid">
          <div className="metric-card">
            <div className="metric-label">{t("dashboard.rankablePages")}</div>
            <div className="metric-value">{dash.data.rankable_page_count}</div>
          </div>
          <div className="metric-card">
            <div className="metric-label">{t("dashboard.totalRealized")}</div>
            <div className="metric-value">
              {dash.data.total_landing_page_realized_value ?? "—"}{" "}
              <span style={{ fontSize: "0.85rem", fontWeight: 600, color: "var(--muted)" }}>
                {dash.data.value_currency ?? ""}
              </span>
            </div>
          </div>
          <div className="metric-card">
            <div className="metric-label">{t("dashboard.headStale")}</div>
            <div className="metric-value">
              {dash.data.head_is_stale ? t("common.yes") : t("common.no")}
            </div>
          </div>
        </div>
      ) : null}

      {ranking.loading ? (
        <p className="muted">{t("dashboard.loadingRanking")}</p>
      ) : null}
      {ranking.error ? (
        <p className="error">{apiErrorMessage(ranking.error, t)}</p>
      ) : null}
      <RankingTable
        title={t("dashboard.mainRanking")}
        rows={ranking.data?.rows ?? []}
        emptyLabel={t("dashboard.emptyRankable")}
      />
      {dash.data && dash.data.rankable_page_count === 0 && !ranking.loading ? (
        <p className="muted">
          {t("dashboard.emptyHint")}{" "}
          <Link to="/business-profile">{t("nav.businessProfile")}</Link>
          {" · "}
          <Link to="/data-sources">{t("nav.dataSources")}</Link>
        </p>
      ) : null}
    </div>
  );
}
