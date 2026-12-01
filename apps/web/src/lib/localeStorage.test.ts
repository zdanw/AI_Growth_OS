import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  DEFAULT_LOCALE,
  getStoredLocale,
  LOCALE_STORAGE_KEY,
  setStoredLocale,
} from "./localeStorage";

describe("localeStorage", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    localStorage.clear();
  });

  it("defaults to zh-CN when unset", () => {
    expect(getStoredLocale()).toBe(DEFAULT_LOCALE);
  });

  it("round-trips stored locale", () => {
    setStoredLocale("en");
    expect(localStorage.getItem(LOCALE_STORAGE_KEY)).toBe("en");
    expect(getStoredLocale()).toBe("en");
  });

  it("falls back to zh-CN for invalid values", () => {
    localStorage.setItem(LOCALE_STORAGE_KEY, "fr");
    expect(getStoredLocale()).toBe("zh-CN");
  });
});
