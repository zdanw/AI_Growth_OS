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

export function searchOverviewCacheKey(siteId: string, windowDays: number): string {
  return `search-overview:${siteId}:${String(windowDays)}`;
}

export function syncJobsCacheKey(siteId: string): string {
  return `sync-jobs:${siteId}`;
}

export function diagnosisRunsCacheKey(siteId: string): string {
  return `diagnosis-runs:${siteId}`;
}

export function diagnosisRunCacheKey(siteId: string, runId: string): string {
  return `diagnosis-run:${siteId}:${runId}`;
}

export function agentTasksCacheKey(siteId: string): string {
  return `agent-tasks:${siteId}`;
}

export function chatSessionsCacheKey(siteId: string): string {
  return `chat-sessions:${siteId}`;
}

export function chatMessagesCacheKey(siteId: string, sessionId: string): string {
  return `chat-messages:${siteId}:${sessionId}`;
}
