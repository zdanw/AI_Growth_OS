import { describe, expect, it } from "vitest";
import {
  definitionBreakdown,
  displayRealizedValue,
  partitionByRealizedStatus,
  type PageValueRow,
} from "./ranking";

function row(partial: Partial<PageValueRow> & Pick<PageValueRow, "landing_page_realized_value_status">): PageValueRow {
  return {
    url_identity_id: "00000000-0000-0000-0000-000000000001",
    canonical_url: "https://example.com/",
    landing_page_realized_value: null,
    data_completeness: {},
    is_rankable: false,
    value_currency: "USD",
    head_is_stale: false,
    reasons: [],
    ...partial,
  };
}

describe("ranking display", () => {
  it("shows known+0 as 0 (true zero), not blank", () => {
    expect(
      displayRealizedValue(
        row({
          landing_page_realized_value_status: "known",
          landing_page_realized_value: 0,
          is_rankable: true,
        }),
      ),
    ).toBe("0");
  });

  it("does not treat unknown / failed as 0", () => {
    expect(
      displayRealizedValue(
        row({
          landing_page_realized_value_status: "unknown",
          landing_page_realized_value: null,
        }),
      ),
    ).toBe("—");
    expect(
      displayRealizedValue(
        row({
          landing_page_realized_value_status: "failed",
          landing_page_realized_value: null,
        }),
      ),
    ).toBe("—");
  });

  it("labels partial distinctly and never as a hard 0 on main ranking display", () => {
    expect(
      displayRealizedValue(
        row({
          landing_page_realized_value_status: "partial",
          landing_page_realized_value: 0,
        }),
      ),
    ).toBe("0 (partial)");
    expect(
      displayRealizedValue(
        row({
          landing_page_realized_value_status: "partial",
          landing_page_realized_value: null,
        }),
      ),
    ).toBe("partial");
  });

  it("partitions rows by landing_page_realized_value_status", () => {
    const parts = partitionByRealizedStatus([
      row({ landing_page_realized_value_status: "known", landing_page_realized_value: 10 }),
      row({ landing_page_realized_value_status: "partial", landing_page_realized_value: 1 }),
      row({ landing_page_realized_value_status: "unknown" }),
      row({ landing_page_realized_value_status: "failed" }),
    ]);
    expect(parts.known).toHaveLength(1);
    expect(parts.partial).toHaveLength(1);
    expect(parts.unknown).toHaveLength(1);
    expect(parts.failed).toHaveLength(1);
  });

  it("reads per-definition breakdown from data_completeness when present", () => {
    const items = definitionBreakdown({
      definitions: {
        "def-1": { status: "complete" },
        "def-2": { status: "partial" },
      },
    });
    expect(items).toEqual([
      { id: "def-1", status: "complete", detail: { status: "complete" } },
      { id: "def-2", status: "partial", detail: { status: "partial" } },
    ]);
  });

  it("returns empty breakdown when API did not provide definitions (no invented field)", () => {
    expect(definitionBreakdown({ days: {} })).toEqual([]);
  });
});
