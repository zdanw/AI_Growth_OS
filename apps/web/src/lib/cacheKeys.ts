/** All client cache keys MUST include siteId (plan Global Constraints). */

export function pageValuesCacheKey(params: {
  siteId: string;
  channel: string;
  windowDays: number;
  onlyRankable: boolean;
}): string {
  return [
    "page-values",
    params.siteId,
    params.channel,
    String(params.windowDays),
    params.onlyRankable ? "rankable" : "all",
  ].join(":");
}

export function dashboardCacheKey(params: {
  siteId: string;
  channel: string;
  windowDays: number;
}): string {
  return [
    "dashboard",
    params.siteId,
    params.channel,
    String(params.windowDays),
  ].join(":");
}

export function dataHealthCacheKey(siteId: string): string {
  return `data-health:${siteId}`;
}

export function syncJobsCacheKey(siteId: string): string {
  return `sync-jobs:${siteId}`;
}
