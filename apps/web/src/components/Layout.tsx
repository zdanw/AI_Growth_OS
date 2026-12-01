import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useAuth } from "../auth/AuthContext";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import type { AppLocale } from "../lib/localeStorage";
import { useSite } from "../site/SiteContext";
import { LanguageSwitcher } from "./LanguageSwitcher";

export function Layout() {
  const { t } = useTranslation("common");
  const { email, logout, setLocale } = useAuth();
  const { site } = useSite();
  const [localeError, setLocaleError] = useState<string | null>(null);

  const nav = [
    { to: "/dashboard", label: t("nav.dashboard") },
    { to: "/pages", label: t("nav.pages") },
    { to: "/data-sources", label: t("nav.dataSources") },
    { to: "/business-profile", label: t("nav.businessProfile") },
    { to: "/sync-jobs", label: t("nav.syncJobs") },
    { to: "/sites", label: t("nav.sites") },
  ];

  async function onLocaleChange(locale: AppLocale) {
    setLocaleError(null);
    try {
      await setLocale(locale);
    } catch (err) {
      setLocaleError(
        `${t("common.localeSaveFailed")} ${apiErrorMessage(err, t)}`,
      );
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">{t("brand")}</div>
        <div className="muted">
          {site ? (
            <>
              {t("layout.siteLabel")} <strong>{site.name}</strong>
            </>
          ) : (
            t("layout.noSiteSelected")
          )}
        </div>
        <nav className="nav stack">
          {nav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => (isActive ? "active" : undefined)}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="stack" style={{ marginTop: "auto" }}>
          <LanguageSwitcher onLocaleChange={onLocaleChange} />
          {localeError ? <p className="error">{localeError}</p> : null}
          <span className="muted">{email}</span>
          <button type="button" className="secondary" onClick={logout}>
            {t("layout.logOut")}
          </button>
        </div>
      </aside>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
