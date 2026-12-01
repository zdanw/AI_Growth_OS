import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import "../i18n";
import { RankingTable } from "./RankingTable";
import type { PageValueRow } from "../lib/ranking";

function row(partial: Partial<PageValueRow>): PageValueRow {
  return {
    url_identity_id: partial.url_identity_id ?? "00000000-0000-0000-0000-000000000001",
    canonical_url: partial.canonical_url ?? "https://example.com/",
    landing_page_realized_value:
      partial.landing_page_realized_value === undefined
        ? null
        : partial.landing_page_realized_value,
    landing_page_realized_value_status:
      partial.landing_page_realized_value_status ?? "unknown",
    data_completeness: partial.data_completeness ?? {},
    is_rankable: partial.is_rankable ?? false,
    value_currency: partial.value_currency ?? "USD",
    head_is_stale: partial.head_is_stale ?? false,
    reasons: partial.reasons ?? [],
  };
}

describe("RankingTable", () => {
  it("renders realized_status and does not show unknown as 0", () => {
    render(
      <RankingTable
        title="Board"
        rows={[
          row({
            canonical_url: "https://a.example/known",
            landing_page_realized_value_status: "known",
            landing_page_realized_value: 0,
            is_rankable: true,
          }),
          row({
            url_identity_id: "00000000-0000-0000-0000-000000000002",
            canonical_url: "https://a.example/unknown",
            landing_page_realized_value_status: "unknown",
            landing_page_realized_value: null,
          }),
          row({
            url_identity_id: "00000000-0000-0000-0000-000000000003",
            canonical_url: "https://a.example/partial",
            landing_page_realized_value_status: "partial",
            landing_page_realized_value: 12,
            data_completeness: {
              definitions: { "def-a": { status: "partial" } },
            },
          }),
        ]}
      />,
    );

    expect(screen.getByText("https://a.example/known")).toBeTruthy();
    expect(screen.getByText("0")).toBeTruthy();
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
    expect(screen.getByText("12 (partial)")).toBeTruthy();
    expect(screen.getByText("def-a:partial")).toBeTruthy();
    expect(screen.getAllByText("unknown").length).toBeGreaterThan(0);
    expect(screen.getAllByText("partial").length).toBeGreaterThan(0);
  });
});
