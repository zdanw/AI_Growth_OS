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
