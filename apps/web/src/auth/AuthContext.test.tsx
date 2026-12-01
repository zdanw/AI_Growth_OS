import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { siteQueryCache } from "../lib/siteQueryCache";
import { SITE_STORAGE_KEY } from "../site/siteStorage";
import { SiteProvider, useSite } from "../site/SiteContext";
import { AuthProvider, useAuth } from "./AuthContext";

const TOKEN_KEY = "wi_access_token";

function wrapper({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <SiteProvider>{children}</SiteProvider>
    </AuthProvider>
  );
}

describe("logout clears site query cache and selection", () => {
  beforeEach(() => {
    siteQueryCache.clear();
    localStorage.clear();
  });

  afterEach(() => {
    siteQueryCache.clear();
    localStorage.clear();
  });

  it("clears siteQueryCache and wi_selected_site_id on logout", async () => {
    localStorage.setItem(TOKEN_KEY, "session-token");
    localStorage.setItem(SITE_STORAGE_KEY, "site-aaa");
    siteQueryCache.set("page-values:site-aaa:organic:28:rankable", {
      rows: [{ canonical_url: "https://secret.example/" }],
    });

    const { result } = renderHook(
      () => ({
        auth: useAuth(),
        site: useSite(),
      }),
      { wrapper },
    );

    await waitFor(() => {
      expect(result.current.auth.token).toBe("session-token");
      expect(result.current.site.siteId).toBe("site-aaa");
    });

    act(() => {
      result.current.auth.logout();
    });

    expect(result.current.auth.token).toBeNull();
    expect(siteQueryCache.has("page-values:site-aaa:organic:28:rankable")).toBe(
      false,
    );
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(localStorage.getItem(SITE_STORAGE_KEY)).toBeNull();

    await waitFor(() => {
      expect(result.current.site.siteId).toBeNull();
      expect(result.current.site.site).toBeNull();
    });
  });
});
