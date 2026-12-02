import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "../i18n";
import { LOCALE_STORAGE_KEY } from "../lib/localeStorage";
import { siteQueryCache } from "../lib/siteQueryCache";
import { SITE_STORAGE_KEY } from "../site/siteStorage";
import { SiteProvider, useSite } from "../site/SiteContext";
import { AuthProvider, useAuth } from "./AuthContext";

const TOKEN_KEY = "wi_access_token";

const apiFetchMock = vi.fn();
vi.mock("../api/client", () => ({
  apiFetch: (...args: unknown[]) => apiFetchMock(...args),
}));

function wrapper({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <SiteProvider>{children}</SiteProvider>
    </AuthProvider>
  );
}

describe("logout clears site query cache and selection", () => {
  beforeEach(async () => {
    siteQueryCache.clear();
    localStorage.clear();
    apiFetchMock.mockReset();
    apiFetchMock.mockImplementation(() => Promise.resolve(null));
    await i18n.changeLanguage("zh-CN");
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

  it("applies account locale from refreshMe", async () => {
    localStorage.setItem(TOKEN_KEY, "session-token");
    apiFetchMock.mockResolvedValueOnce({
      email: "admin@test.local",
      locale: "en",
    });

    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.refreshMe();
    });

    expect(result.current.email).toBe("admin@test.local");
    expect(i18n.language).toBe("en");
    expect(localStorage.getItem(LOCALE_STORAGE_KEY)).toBe("en");
  });

  it("rolls back locale when PATCH fails", async () => {
    localStorage.setItem(TOKEN_KEY, "session-token");
    localStorage.setItem(LOCALE_STORAGE_KEY, "zh-CN");
    apiFetchMock.mockRejectedValueOnce(new Error("boom"));

    const { result } = renderHook(() => useAuth(), { wrapper });

    let caught: unknown;
    await act(async () => {
      try {
        await result.current.setLocale("en");
      } catch (err) {
        caught = err;
      }
    });

    expect(caught).toEqual(new Error("boom"));
    expect(i18n.language).toBe("zh-CN");
    expect(localStorage.getItem(LOCALE_STORAGE_KEY)).toBe("zh-CN");
  });
});
