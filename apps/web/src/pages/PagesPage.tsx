import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useCachedQuery } from "../api/hooks";
import type { PageValuesResponse } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { RankingTable } from "../components/RankingTable";
import { pageValuesCacheKey } from "../lib/cacheKeys";
import { partitionByRealizedStatus } from "../lib/ranking";
import { useSite } from "../site/SiteContext";

const CHANNEL = "organic";
const WINDOW_DAYS = 28;

export function PagesPage() {
  const { token } = useAuth();
  const { siteId } = useSite();
  // Diagnostic board: request all rows (only_rankable=false). Main board stays server-side.
  const [onlyRankable, setOnlyRankable] = useState(false);

  const key = siteId
    ? pageValuesCacheKey({
        siteId,
        channel: CHANNEL,
        windowDays: WINDOW_DAYS,
        onlyRankable,
      })
    : null;
  const path = siteId
    ? `/api/v1/sites/${siteId}/page-values?channel=${CHANNEL}&window_days=${WINDOW_DAYS}&only_rankable=${onlyRankable}`
    : null;
  const query = useCachedQuery<PageValuesResponse>(key, path, token);

  const partitions = useMemo(
    () => partitionByRealizedStatus(query.data?.rows ?? []),
    [query.data],
  );

  if (!siteId) {
    return (
      <div className="panel">
        <h1>Pages</h1>
        <p>
          Select a site first on <Link to="/sites">Sites</Link>.
        </p>
      </div>
    );
  }

  return (
    <div className="stack">
      <h1>Pages</h1>
      <p className="muted">
        Shows <code>landing_page_realized_value_status</code>, partial partitions, and
        per-definition breakdown from <code>data_completeness</code> when present. Partial /
        unknown / failed are not treated as hard zeros.
      </p>

      <div className="row panel">
        <label>
          <span>only_rankable</span>
          <select
            value={onlyRankable ? "true" : "false"}
            onChange={(e) => setOnlyRankable(e.target.value === "true")}
          >
            <option value="false">false (diagnostic / all statuses)</option>
            <option value="true">true (server main-board filter)</option>
          </select>
        </label>
        <button type="button" className="secondary" onClick={query.refetch}>
          Refresh
        </button>
      </div>

      {query.loading ? <p className="muted">Loading…</p> : null}
      {query.error ? <p className="error">{query.error}</p> : null}

      <RankingTable title="All returned rows" rows={query.data?.rows ?? []} />
      <RankingTable title="Partition: known" rows={partitions.known} />
      <RankingTable title="Partition: partial" rows={partitions.partial} />
      <RankingTable title="Partition: unknown" rows={partitions.unknown} />
      <RankingTable title="Partition: failed" rows={partitions.failed} />
    </div>
  );
}
