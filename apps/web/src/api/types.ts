export type Site = {
  id: string;
  name: string;
  domain: string;
  timezone: string;
  currency: string;
  allowed_hosts: string[];
  created_at: string;
  updated_at: string;
};

export type PageValuesResponse = {
  schema_version: string;
  rows: import("../lib/ranking").PageValueRow[];
  next_cursor: string | null;
};

export type DashboardResponse = {
  schema_version: string;
  head_is_stale: boolean;
  rankable_page_count: number;
  total_landing_page_realized_value: number | null;
  value_currency: string | null;
};

export type DataHealthResponse = {
  schema_version: string;
  coverage: number;
  partial: number;
  failed: number;
};

export type SearchSeriesPoint = {
  date: string;
  clicks: number;
  impressions: number;
};

export type SearchTotals = {
  clicks: number;
  impressions: number;
  ctr: number | null;
  avg_position: number | null;
};

export type SearchTopPage = {
  url: string;
  clicks: number;
  impressions: number;
  position: number | null;
};

export type SearchTopQuery = {
  query: string;
  clicks: number;
  impressions: number;
  position: number | null;
};

export type SearchOverviewResponse = {
  schema_version: string;
  window_days: number;
  date_start: string;
  date_end: string;
  series: SearchSeriesPoint[];
  totals: SearchTotals;
  top_pages: SearchTopPage[];
  top_queries: SearchTopQuery[];
};

export type GoogleBinding = {
  id: string;
  site_id: string;
  gsc_site_url: string | null;
  ga4_property_id: string | null;
  ga4_property_currency: string | null;
  ga4_property_timezone: string | null;
  binding_version: number;
  valid_from: string;
  valid_to: string | null;
};

export type GoogleResources = {
  gsc_sites: Array<{ site_url: string; permission_level: string }>;
  ga4_properties: Array<{
    property_id: string;
    display_name: string;
    account_display_name: string;
  }>;
  warnings?: string[];
};

export type SyncJob = {
  id: string;
  site_id: string;
  source: string;
  status: string;
  sync_batch_id: string | null;
  cursor_json: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
};

export type BusinessProfileResponse = {
  profile_json: Record<string, unknown>;
  updated_at: string | null;
  config_version: number | null;
};

export type MoneyPagesResponse = {
  items: Array<{
    raw_url: string;
    category: string;
    notes: string | null;
    url_identity_id: string | null;
  }>;
  config_version: number | null;
};

export type ConversionDefinitionsResponse = {
  items: Array<Record<string, unknown>>;
  config_version: number | null;
};

// --- Phase 2: diagnosis / agent (OPENAPI_PHASE2 §1–§2) ---

export type DiagnosisFindingOut = {
  id: string;
  rule_id: string;
  causal_layer: number;
  severity: "low" | "medium" | "high";
  title: string;
  detail: string;
  evidence: Record<string, unknown>;
  status: "open" | "acknowledged" | "dismissed" | "blocked" | "insufficient_data" | "superseded";
  blocked_reason: string | null;
  rule_disabled: boolean;
};

export type DiagnosisRunListItem = {
  id: string;
  site_id: string;
  status: "queued" | "running" | "complete" | "failed";
  created_at: string;
  completed_at: string | null;
  ruleset_version: string;
  config_version: string;
  finding_counts: Record<string, number>;
};

export type DiagnosisRunList = {
  site_id: string;
  items: DiagnosisRunListItem[];
  next_cursor: string | null;
};

export type EvidenceReadonly = {
  fingerprint: string | null;
  versions: unknown;
};

export type DiagnosisRunDetail = {
  id: string;
  site_id: string;
  status: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  ruleset_version: string;
  config_version: string;
  last_error: string | null;
  evidence_readonly: EvidenceReadonly;
  findings: DiagnosisFindingOut[];
};

export type AgentTaskFindingSummary = {
  id: string;
  rule_id: string;
  causal_layer: number;
  severity: string;
};

export type AgentTaskAudit = {
  approved_by: string | null;
  approved_at: string | null;
  dismissed_reason: string | null;
  completed_at: string | null;
  reopened_at: string | null;
};

export type AgentTaskOut = {
  id: string;
  site_id: string;
  task_type: string;
  status: string | null;
  generation_status: string;
  generation_error: string | null;
  title: string;
  brief: Record<string, unknown>;
  finding: AgentTaskFindingSummary;
  audit: AgentTaskAudit;
  created_at: string;
};

export type AgentTaskList = {
  site_id: string;
  items: AgentTaskOut[];
  next_cursor: string | null;
};

export type ChatSessionItem = {
  session_id: string;
  site_id: string;
  title: string | null;
  created_at: string;
  last_message_at: string | null;
};

export type ChatSessionList = {
  site_id: string;
  items: ChatSessionItem[];
  next_cursor: string | null;
};

export type ChatMessageItem = {
  seq: number;
  role: string;
  content: string | null;
  claims: Array<Record<string, unknown>> | null;
  citations: Array<Record<string, unknown>> | null;
  verify_status: string | null;
  created_at: string;
  site_id: string;
};

export type ChatMessageList = {
  site_id: string;
  session_id: string;
  items: ChatMessageItem[];
};
