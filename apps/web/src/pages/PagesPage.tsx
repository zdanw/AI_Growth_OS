import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useCachedQuery } from "../api/hooks";
import type { PageValuesResponse } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { RankingTable } from "../components/RankingTable";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import { pageValuesCacheKey } from "../lib/cacheKeys";
import { partitionByRealizedStatus } from "../lib/ranking";
import { useSite } from "../site/SiteContext";

const CHANNELS = [
  { value: "all", labelKey: "pages.channelAll" },
  { value: "organic", labelKey: "pages.channelOrganic" },
  { value: "google_organic", labelKey: "pages.channelGoogleOrganic" },
] as const;

const WINDOW_OPTIONS = [7, 14, 28, 90];

export function PagesPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();
  const [channel, setChannel] = useState<string>("organic");
  const [windowDays, setWindowDays] = useState<number>(28);
  // Diagnostic board: request all rows (only_rankable=false). Main board stays server-side.
  const [onlyRankable, setOnlyRankable] = useState(false);

  const key = siteId
    ? pageValuesCacheKey({
        siteId,
        channel,
        windowDays,
        onlyRankable,
      })
    : null;
  const path = siteId
    ? `/api/v1/sites/${siteId}/page-values?channel=${channel}&window_days=${windowDays}&only_rankable=${onlyRankable}`
    : null;
  const query = useCachedQuery<PageValuesResponse>(key, path, token);

  const partitions = useMemo(
    () => partitionByRealizedStatus(query.data?.rows ?? []),
    [query.data],
  );

  if (!siteId) {
    return (
      <div className="panel">
        <h1>{t("pages.title")}</h1>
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
        <h1>{t("pages.title")}</h1>
        <p className="muted">{t("pages.intro")}</p>
      </header>

      <div className="toolbar">
        <label>
          <span>{t("pages.channel")}</span>
          <select value={channel} onChange={(e) => setChannel(e.target.value)}>
            {CHANNELS.map((option) => (
              <option key={option.value} value={option.value}>
                {t(option.labelKey)}
              </option>
            ))}
          </select>
        </label>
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
        <label>
          <span>{t("pages.onlyRankable")}</span>
          <select
            value={onlyRankable ? "true" : "false"}
            onChange={(e) => setOnlyRankable(e.target.value === "true")}
          >
            <option value="false">{t("pages.onlyRankableFalse")}</option>
            <option value="true">{t("pages.onlyRankableTrue")}</option>
          </select>
        </label>
        <button type="button" className="secondary" onClick={query.refetch}>
          {t("common.refresh")}
        </button>
      </div>

      {query.loading ? <p className="muted">{t("common.loading")}</p> : null}
      {query.error ? (
        <p className="error">{apiErrorMessage(query.error, t)}</p>
      ) : null}

      <RankingTable title={t("pages.allRows")} rows={query.data?.rows ?? []} />
      <RankingTable title={t("pages.partitionKnown")} rows={partitions.known} />
      <RankingTable title={t("pages.partitionPartial")} rows={partitions.partial} />
      <RankingTable title={t("pages.partitionUnknown")} rows={partitions.unknown} />
      <RankingTable title={t("pages.partitionFailed")} rows={partitions.failed} />
    </div>
  );
}
