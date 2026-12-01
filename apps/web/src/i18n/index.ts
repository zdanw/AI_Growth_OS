import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import enCommon from "../locales/en/common.json";
import enErrors from "../locales/en/errors.json";
import zhCommon from "../locales/zh-CN/common.json";
import zhErrors from "../locales/zh-CN/errors.json";
import {
  applyDocumentLang,
  getStoredLocale,
  isAppLocale,
  setStoredLocale,
  type AppLocale,
} from "../lib/localeStorage";

const initialLocale = getStoredLocale();
applyDocumentLang(initialLocale);

void i18n.use(initReactI18next).init({
  resources: {
    "zh-CN": { common: zhCommon, errors: zhErrors },
    en: { common: enCommon, errors: enErrors },
  },
  lng: initialLocale,
  fallbackLng: "en",
  defaultNS: "common",
  ns: ["common", "errors"],
  interpolation: { escapeValue: false },
});

i18n.on("languageChanged", (lng) => {
  if (!isAppLocale(lng)) return;
  const locale: AppLocale = lng;
  setStoredLocale(locale);
  applyDocumentLang(locale);
});

export default i18n;
