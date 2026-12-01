import { Link } from "react-router-dom";
import { useCachedQuery } from "../api/hooks";
import type { DashboardResponse, PageValuesResponse } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { RankingTable } from "../components/RankingTable";
import { dashboardCacheKey, pageValuesCacheKey } from "../lib/cacheKeys";
import { useSite } from "../site/SiteContext";

const CHANNEL = "organic";
const WINDOW_DAYS = 28;

export function DashboardPage() {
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
        <h1>Dashboard</h1>
        <p>
          Select a site first on <Link to="/sites">Sites</Link>.
        </p>
      </div>
    );
  }

  return (
    <div className="stack">
      <h1>Dashboard</h1>
      <p className="muted">
        Main board uses server <code>only_rankable=true</code> (known + rankable + fresh
        head). Frontend does not invent rankability.
      </p>

      <section className="panel">
        <h2>Summary</h2>
        {dash.loading ? <p className="muted">Loading…</p> : null}
        {dash.error ? <p className="error">{dash.error}</p> : null}
        {dash.data ? (
          <div className="row">
            <div>
              Rankable pages: <strong>{dash.data.rankable_page_count}</strong>
            </div>
            <div>
              Total realized:{" "}
              <strong>
                {dash.data.total_landing_page_realized_value ?? "—"}{" "}
                {dash.data.value_currency ?? ""}
              </strong>
            </div>
            <div>
              Head stale: <strong>{dash.data.head_is_stale ? "yes" : "no"}</strong>
            </div>
          </div>
        ) : null}
      </section>

      {ranking.loading ? <p className="muted">Loading ranking…</p> : null}
      {ranking.error ? <p className="error">{ranking.error}</p> : null}
      <RankingTable
        title="Main ranking (only_rankable)"
        rows={ranking.data?.rows ?? []}
        emptyLabel="No rankable pages for this site/window."
      />
    </div>
  );
}
