import { useTranslation } from "react-i18next";
import {
  isAppLocale,
  type AppLocale,
} from "../lib/localeStorage";

type Props = {
  onLocaleChange?: (locale: AppLocale) => Promise<void> | void;
  disabled?: boolean;
};

export function LanguageSwitcher({ onLocaleChange, disabled }: Props) {
  const { t, i18n } = useTranslation("common");
  const current = isAppLocale(i18n.language) ? i18n.language : "zh-CN";

  async function select(locale: AppLocale) {
    if (locale === current || disabled) return;
    if (onLocaleChange) {
      await onLocaleChange(locale);
      return;
    }
    await i18n.changeLanguage(locale);
  }

  return (
    <div className="language-switcher" role="group" aria-label={t("language.label")}>
      <button
        type="button"
        className={current === "zh-CN" ? undefined : "secondary"}
        disabled={disabled || current === "zh-CN"}
        onClick={() => void select("zh-CN")}
      >
        {t("language.zhCN")}
      </button>
      <button
        type="button"
        className={current === "en" ? undefined : "secondary"}
        disabled={disabled || current === "en"}
        onClick={() => void select("en")}
      >
        {t("language.en")}
      </button>
    </div>
  );
}
