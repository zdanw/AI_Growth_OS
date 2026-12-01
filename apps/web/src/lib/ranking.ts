/** Display helpers for LPV ranking rows. Does NOT invent rankability. */

export type RealizedStatus = "known" | "partial" | "unknown" | "failed";

export type PageValueRow = {
  url_identity_id: string;
  canonical_url: string;
  landing_page_realized_value: number | null;
  landing_page_realized_value_status: RealizedStatus | string;
  data_completeness: Record<string, unknown>;
  is_rankable: boolean;
  value_currency: string;
  head_is_stale: boolean;
  reasons: string[];
};

/** Main board rows come from the server with only_rankable=true. Never re-filter client-side into "rankable". */
export function displayRealizedValue(row: PageValueRow): string {
  const status = row.landing_page_realized_value_status;
  if (status === "unknown" || status === "failed") {
    return "—";
  }
  if (status === "partial") {
    // Partial may include a diagnostic subtotal; never present as a hard zero on main ranking semantics.
    if (row.landing_page_realized_value == null) {
      return "partial";
    }
    return `${row.landing_page_realized_value} (partial)`;
  }
  // known (including known+0)
  if (row.landing_page_realized_value == null) {
    return "—";
  }
  return String(row.landing_page_realized_value);
}

export function partitionByRealizedStatus(rows: PageValueRow[]): {
  known: PageValueRow[];
  partial: PageValueRow[];
  unknown: PageValueRow[];
  failed: PageValueRow[];
} {
  const known: PageValueRow[] = [];
  const partial: PageValueRow[] = [];
  const unknown: PageValueRow[] = [];
  const failed: PageValueRow[] = [];
  for (const row of rows) {
    switch (row.landing_page_realized_value_status) {
      case "known":
        known.push(row);
        break;
      case "partial":
        partial.push(row);
        break;
      case "failed":
        failed.push(row);
        break;
      default:
        unknown.push(row);
        break;
    }
  }
  return { known, partial, unknown, failed };
}

/** Extract per-definition breakdown from data_completeness when the API provides it. */
export function definitionBreakdown(
  dataCompleteness: Record<string, unknown>,
): Array<{ id: string; status?: string; detail?: unknown }> {
  const raw =
    dataCompleteness.definitions ??
    dataCompleteness.by_definition ??
    dataCompleteness.definition_breakdown;
  if (!raw || typeof raw !== "object") {
    return [];
  }
  if (Array.isArray(raw)) {
    return raw.map((item, index) => {
      if (item && typeof item === "object") {
        const obj = item as Record<string, unknown>;
        return {
          id: String(obj.id ?? obj.conversion_definition_id ?? index),
          status: obj.status != null ? String(obj.status) : undefined,
          detail: obj,
        };
      }
      return { id: String(index), detail: item };
    });
  }
  return Object.entries(raw as Record<string, unknown>).map(([id, detail]) => {
    if (detail && typeof detail === "object") {
      const obj = detail as Record<string, unknown>;
      return {
        id,
        status: obj.status != null ? String(obj.status) : undefined,
        detail,
      };
    }
    return { id, detail };
  });
}
