import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { siteQueryCache } from "../lib/siteQueryCache";
import { useCachedQuery } from "./hooks";

const apiFetchMock = vi.fn();

vi.mock("./client", () => ({
  apiFetch: (...args: unknown[]) => apiFetchMock(...args),
}));

describe("useCachedQuery site switch", () => {
  beforeEach(() => {
    siteQueryCache.clear();
    apiFetchMock.mockReset();
  });

  afterEach(() => {
    siteQueryCache.clear();
  });

  it("clears previous site rows synchronously when key changes to a cache miss", async () => {
    const keyA = "page-values:site-a:organic:28:rankable";
    const keyB = "page-values:site-b:organic:28:rankable";
    const rowsA = { rows: [{ canonical_url: "https://a.example/" }] };
    const rowsB = { rows: [{ canonical_url: "https://b.example/" }] };

    siteQueryCache.set(keyA, rowsA);

    let resolveB: (value: typeof rowsB) => void = () => undefined;
    const pendingB = new Promise<typeof rowsB>((resolve) => {
      resolveB = resolve;
    });
    apiFetchMock.mockImplementation(() => pendingB);

    const { result, rerender } = renderHook(
      ({ key, path }) => useCachedQuery<typeof rowsA>(key, path, "tok"),
      {
        initialProps: {
          key: keyA,
          path: "/api/v1/sites/site-a/page-values",
        },
      },
    );

    expect(result.current.data?.rows[0]?.canonical_url).toBe("https://a.example/");

    // Switch site before B's fetch resolves — must not keep rendering A.
    rerender({
      key: keyB,
      path: "/api/v1/sites/site-b/page-values",
    });

    expect(result.current.data).toBeNull();
    expect(result.current.loading).toBe(true);
    expect(result.current.data?.rows?.[0]?.canonical_url).not.toBe(
      "https://a.example/",
    );

    await act(async () => {
      resolveB(rowsB);
    });

    await waitFor(() => {
      expect(result.current.data?.rows[0]?.canonical_url).toBe("https://b.example/");
    });
    expect(result.current.loading).toBe(false);
  });

  it("reads the new site from cache immediately on key change (no stale flash)", () => {
    const keyA = "dashboard:site-a";
    const keyB = "dashboard:site-b";
    siteQueryCache.set(keyA, { site: "a" });
    siteQueryCache.set(keyB, { site: "b" });

    const { result, rerender } = renderHook(
      ({ key }) => useCachedQuery<{ site: string }>(key, `/p/${key}`, "tok"),
      { initialProps: { key: keyA } },
    );

    expect(result.current.data?.site).toBe("a");

    rerender({ key: keyB });

    expect(result.current.data?.site).toBe("b");
    expect(result.current.loading).toBe(false);
    expect(apiFetchMock).not.toHaveBeenCalled();
  });
});
