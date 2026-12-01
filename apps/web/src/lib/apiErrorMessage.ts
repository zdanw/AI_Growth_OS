import type { TFunction } from "i18next";
import { ApiError } from "../api/client";

export function apiErrorMessage(err: unknown, t: TFunction): string {
  if (typeof err === "string") {
    return err;
  }
  if (err instanceof ApiError) {
    const key = err.code;
    const translated = t(key, { ns: "errors", defaultValue: "" });
    if (translated) {
      return translated;
    }
    if (err.message) {
      return err.message;
    }
    return t("unknown", { ns: "errors" });
  }
  if (err instanceof TypeError) {
    return t("network", { ns: "errors" });
  }
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return t("unknown", { ns: "errors" });
}
