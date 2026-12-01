export type AppLocale = "zh-CN" | "en";

export const LOCALE_STORAGE_KEY = "wi.locale";
export const DEFAULT_LOCALE: AppLocale = "zh-CN";

export function isAppLocale(value: string): value is AppLocale {
  return value === "zh-CN" || value === "en";
}

export function getStoredLocale(): AppLocale {
  const raw = localStorage.getItem(LOCALE_STORAGE_KEY);
  return raw && isAppLocale(raw) ? raw : DEFAULT_LOCALE;
}

export function setStoredLocale(locale: AppLocale): void {
  localStorage.setItem(LOCALE_STORAGE_KEY, locale);
}

export function applyDocumentLang(locale: AppLocale): void {
  document.documentElement.lang = locale;
}
