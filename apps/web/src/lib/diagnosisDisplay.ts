/** Human-readable display helpers for diagnosis findings (frontend-only; never alters backend data). */

export function ruleNameKey(ruleId: string): string | null {
  if (/^(R\d-[\w-]+)$/.test(ruleId) === false) return null;
  return `diagnosis.ruleName.${ruleId}`;
}

export function blockedReasonKey(reason: string): string {
  return `diagnosis.blockedReasonCode.${reason}`;
}

export function isKnownBlockedReason(reason: string): boolean {
  return [
    "crawl_no_data",
    "crawl_unavailable",
    "gsc_unavailable",
    "ga4_unavailable",
    "coverage_unavailable",
    "coverage_empty",
    "lpv_missing",
    "lpv_snapshot_missing",
    "url_relation_version_missing",
    "crawl_content_not_persisted_phase1",
    "relations_unavailable",
  ].includes(reason);
}

const EVIDENCE_LABEL_KEYS: Record<string, string> = {
  gate: "diagnosis.evidence.gate",
  reason: "diagnosis.evidence.reason",
  refs: "diagnosis.evidence.refs",
  sample_size: "diagnosis.evidence.sampleSize",
  minimum_sample: "diagnosis.evidence.minimumSample",
  impressions_28d: "diagnosis.evidence.impressions28d",
  missing_dates: "diagnosis.evidence.missingDates",
  dataset: "diagnosis.evidence.dataset",
  coverage_generation: "diagnosis.evidence.coverageGeneration",
  url: "diagnosis.evidence.url",
  url_identity_id: "diagnosis.evidence.urlIdentityId",
  crawl_url_id: "diagnosis.evidence.crawlUrlId",
  status: "diagnosis.evidence.status",
  error: "diagnosis.evidence.error",
  http_status: "diagnosis.evidence.httpStatus",
  fetched_at: "diagnosis.evidence.fetchedAt",
  mapped_class: "diagnosis.evidence.mappedClass",
  mapped_classes: "diagnosis.evidence.mappedClasses",
  position: "diagnosis.evidence.position",
  clicks: "diagnosis.evidence.clicks",
  impressions: "diagnosis.evidence.impressions",
  query: "diagnosis.evidence.query",
  queries: "diagnosis.evidence.queries",
  severity: "diagnosis.evidence.severity",
};

export function evidenceLabelKey(key: string): string | null {
  return EVIDENCE_LABEL_KEYS[key] ?? null;
}

/** Format one evidence value for the key-value list; unknown objects stay JSON. */
export function formatEvidenceValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (Array.isArray(value)) {
    return value.length === 0 ? "[]" : value.map((v) => String(v)).join(", ");
  }
  if (typeof value === "object") return JSON.stringify(value);
  if (typeof value === "string" && value.length > 120) {
    return `${value.slice(0, 117)}…`;
  }
  return String(value);
}
