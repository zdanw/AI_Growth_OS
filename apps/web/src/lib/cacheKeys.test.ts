import { describe, expect, it } from "vitest";
import {
  dashboardCacheKey,
  dataHealthCacheKey,
  pageValuesCacheKey,
  syncJobsCacheKey,
} from "./cacheKeys";
import { SiteQueryCache } from "./siteQueryCache";

describe("cache keys include siteId", () => {
  it("embeds siteId in page-values / dashboard / data-health / sync keys", () => {
    const siteA = "11111111-1111-1111-1111-111111111111";
    const siteB = "22222222-2222-2222-2222-222222222222";

    expect(pageValuesCacheKey({
      siteId: siteA,
      channel: "organic",
      windowDays: 28,
      onlyRankable: true,
    })).toContain(siteA);

    expect(
      pageValuesCacheKey({
        siteId: siteA,
        channel: "organic",
        windowDays: 28,
        onlyRankable: true,
      }),
    ).not.toEqual(
      pageValuesCacheKey({
        siteId: siteB,
        channel: "organic",
        windowDays: 28,
        onlyRankable: true,
      }),
    );

    expect(dashboardCacheKey({ siteId: siteA, channel: "organic", windowDays: 28 })).toContain(
      siteA,
    );
    expect(dataHealthCacheKey(siteA)).toBe(`data-health:${siteA}`);
    expect(syncJobsCacheKey(siteA)).toBe(`sync-jobs:${siteA}`);
  });
});

describe("siteId cache isolation", () => {
  it("does not reuse another site's cached ranking when switching siteId", () => {
    const cache = new SiteQueryCache();
    const siteA = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
    const siteB = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";

    const keyA = pageValuesCacheKey({
      siteId: siteA,
      channel: "organic",
      windowDays: 28,
      onlyRankable: true,
    });
    const keyB = pageValuesCacheKey({
      siteId: siteB,
      channel: "organic",
      windowDays: 28,
      onlyRankable: true,
    });

    cache.set(keyA, {
      rows: [{ canonical_url: "https://a.example/", landing_page_realized_value: 100 }],
    });
    cache.set(keyB, {
      rows: [{ canonical_url: "https://b.example/", landing_page_realized_value: 9 }],
    });

    // Switching site must look up a different key — site A ranking must not be returned for site B.
    const fetchedForB = cache.get<{ rows: Array<{ canonical_url: string }> }>(keyB);
    expect(fetchedForB?.rows[0]?.canonical_url).toBe("https://b.example/");
    expect(fetchedForB?.rows[0]?.canonical_url).not.toBe("https://a.example/");

    const fetchedForA = cache.get<{ rows: Array<{ canonical_url: string }> }>(keyA);
    expect(fetchedForA?.rows[0]?.canonical_url).toBe("https://a.example/");
    expect(keyA).not.toEqual(keyB);
  });
});
