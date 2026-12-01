import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import { beforeAll, describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import enErrors from "../locales/en/errors.json";
import zhErrors from "../locales/zh-CN/errors.json";
import { apiErrorMessage } from "./apiErrorMessage";

beforeAll(async () => {
  await i18n.use(initReactI18next).init({
    resources: {
      "zh-CN": { errors: zhErrors },
      en: { errors: enErrors },
    },
    lng: "zh-CN",
    fallbackLng: "en",
    ns: ["errors"],
    defaultNS: "errors",
    interpolation: { escapeValue: false },
  });
});

describe("apiErrorMessage", () => {
  it("maps known codes to current language", async () => {
    await i18n.changeLanguage("zh-CN");
    const err = new ApiError(
      401,
      { error: { code: "invalid_credentials", message: "Invalid email or password" } },
      "fallback",
    );
    expect(apiErrorMessage(err, i18n.t.bind(i18n))).toBe("邮箱或密码不正确。");
  });

  it("falls back to API message for unknown codes", async () => {
    await i18n.changeLanguage("en");
    const err = new ApiError(
      500,
      { error: { code: "weird_code", message: "Server exploded" } },
      "fallback",
    );
    expect(apiErrorMessage(err, i18n.t.bind(i18n))).toBe("Server exploded");
  });

  it("uses unknown when no message", async () => {
    await i18n.changeLanguage("en");
    const err = new ApiError(500, { error: { code: "weird_code", message: "" } }, "");
    err.message = "";
    expect(apiErrorMessage(err, i18n.t.bind(i18n))).toBe(
      "An unknown error occurred.",
    );
  });

  it("maps TypeError to network", async () => {
    await i18n.changeLanguage("zh-CN");
    expect(apiErrorMessage(new TypeError("Failed to fetch"), i18n.t.bind(i18n))).toBe(
      "网络请求失败，请检查连接后重试。",
    );
  });
});
