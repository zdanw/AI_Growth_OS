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
    { to: "/diagnosis", label: t("nav.diagnosis") },
    { to: "/assistant", label: t("nav.assistant") },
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
        <nav className="nav">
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
      </aside>
      <div className="shell-main">
        <header className="topbar">
          <div className="topbar-site">
            {site ? (
              <>
                {t("layout.siteLabel")} <strong>{site.name}</strong>
              </>
            ) : (
              t("layout.noSiteSelected")
            )}
          </div>
          <div className="topbar-actions">
            <LanguageSwitcher onLocaleChange={onLocaleChange} />
            {email ? <span className="topbar-email">{email}</span> : null}
            <button type="button" className="secondary" onClick={logout}>
              {t("layout.logOut")}
            </button>
          </div>
        </header>
        {localeError ? (
          <p className="error" style={{ padding: "0.5rem 1.5rem 0" }}>
            {localeError}
          </p>
        ) : null}
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
