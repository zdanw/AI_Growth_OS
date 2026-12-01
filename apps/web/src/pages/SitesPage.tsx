import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { apiFetch } from "../api/client";
import type { Site } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import { useSite } from "../site/SiteContext";

export function SitesPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId, setSite } = useSite();
  const navigate = useNavigate();
  const [sites, setSites] = useState<Site[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [domain, setDomain] = useState("");
  const [timezone, setTimezone] = useState("UTC");
  const [currency, setCurrency] = useState("USD");

  async function load() {
    if (!token) return;
    try {
      const res = await apiFetch<{ items: Site[] }>("/api/v1/sites", { token });
      setSites(res.items);
      setError(null);
      if (siteId) {
        const match = res.items.find((s) => s.id === siteId);
        if (match) setSite(match);
      }
    } catch (err) {
      setError(apiErrorMessage(err, t));
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    try {
      const created = await apiFetch<Site>("/api/v1/sites", {
        method: "POST",
        token,
        body: {
          name,
          domain,
          timezone,
          currency,
          allowed_hosts: [domain, `www.${domain}`],
        },
      });
      setName("");
      setDomain("");
      await load();
      setSite(created);
      navigate("/dashboard");
    } catch (err) {
      setError(apiErrorMessage(err, t));
    }
  }

  function selectSite(site: Site) {
    setSite(site);
    navigate("/dashboard");
  }

  return (
    <div className="stack">
      <header className="page-header">
        <h1>{t("sites.title")}</h1>
        <p className="muted">{t("sites.intro")}</p>
      </header>
      {error ? <p className="error">{error}</p> : null}

      <section className="panel">
        <h2>{t("sites.yourSites")}</h2>
        {sites.length === 0 ? (
          <p className="muted">{t("sites.noSites")}</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t("sites.name")}</th>
                  <th>{t("sites.domain")}</th>
                  <th>{t("sites.currency")}</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {sites.map((site) => (
                  <tr key={site.id}>
                    <td>{site.name}</td>
                    <td>{site.domain}</td>
                    <td>{site.currency}</td>
                    <td>
                      <button type="button" onClick={() => selectSite(site)}>
                        {siteId === site.id ? t("sites.selected") : t("sites.open")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel">
        <h2>{t("sites.create")}</h2>
        <form className="stack" onSubmit={onCreate}>
          <div className="row">
            <label>
              {t("sites.name")}
              <input value={name} onChange={(e) => setName(e.target.value)} required />
            </label>
            <label>
              {t("sites.domain")}
              <input
                value={domain}
                onChange={(e) => setDomain(e.target.value)}
                required
              />
            </label>
            <label>
              {t("sites.timezone")}
              <input
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                required
              />
            </label>
            <label>
              {t("sites.currency")}
              <input
                value={currency}
                onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                maxLength={3}
                required
              />
            </label>
          </div>
          <button type="submit">{t("sites.createSubmit")}</button>
        </form>
      </section>
    </div>
  );
}
