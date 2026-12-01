import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { apiFetch, ApiError } from "../api/client";
import { useCachedQuery } from "../api/hooks";
import type { DataHealthResponse, GoogleBinding } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import { dataHealthCacheKey } from "../lib/cacheKeys";
import { useSite } from "../site/SiteContext";

export function DataSourcesPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();
  const [binding, setBinding] = useState<GoogleBinding | null>(null);
  const [bindingError, setBindingError] = useState<string | null>(null);
  const [oauthUrl, setOauthUrl] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const healthKey = siteId ? dataHealthCacheKey(siteId) : null;
  const healthPath = siteId ? `/api/v1/sites/${siteId}/data-health` : null;
  const health = useCachedQuery<DataHealthResponse>(healthKey, healthPath, token);

  useEffect(() => {
    if (!siteId || !token) {
      setBinding(null);
      return;
    }
    let cancelled = false;
    apiFetch<GoogleBinding>(`/api/v1/sites/${siteId}/google/binding`, { token })
      .then((b) => {
        if (!cancelled) {
          setBinding(b);
          setBindingError(null);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setBinding(null);
        if (err instanceof ApiError && err.status === 404) {
          setBindingError(t("dataSources.noBinding"));
        } else {
          setBindingError(apiErrorMessage(err, t));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [siteId, token, t]);

  async function startOauth() {
    if (!siteId || !token) return;
    setActionMsg(null);
    try {
      const res = await apiFetch<{ authorize_url: string }>(
        `/api/v1/sites/${siteId}/google/oauth/start`,
        { method: "POST", token },
      );
      setOauthUrl(res.authorize_url);
    } catch (err) {
      setActionMsg(apiErrorMessage(err, t));
    }
  }

  async function disconnect() {
    if (!siteId || !token) return;
    setActionMsg(null);
    try {
      await apiFetch(`/api/v1/sites/${siteId}/google/disconnect`, {
        method: "POST",
        token,
      });
      setBinding(null);
      setActionMsg(t("dataSources.disconnected"));
    } catch (err) {
      setActionMsg(apiErrorMessage(err, t));
    }
  }

  if (!siteId) {
    return (
      <div className="panel">
        <h1>{t("dataSources.title")}</h1>
        <p>
          {t("common.selectSiteFirst")}{" "}
          <Link to="/sites">{t("nav.sites")}</Link>
        </p>
      </div>
    );
  }

  return (
    <div className="stack">
      <header className="page-header">
        <h1>{t("dataSources.title")}</h1>
        <p className="muted">{t("dataSources.intro")}</p>
      </header>

      <section className="panel">
        <h2>{t("dataSources.health")}</h2>
        {health.loading ? <p className="muted">{t("common.loading")}</p> : null}
        {health.error ? (
          <p className="error">{apiErrorMessage(health.error, t)}</p>
        ) : null}
        {health.data ? (
          <div className="row">
            <div>
              {t("dataSources.coverageRows")}{" "}
              <strong>{health.data.coverage}</strong>
            </div>
            <div>
              {t("dataSources.partial")} <strong>{health.data.partial}</strong>
            </div>
            <div>
              {t("dataSources.failed")} <strong>{health.data.failed}</strong>
            </div>
          </div>
        ) : null}
      </section>

      <section className="panel stack">
        <h2>{t("dataSources.googleBinding")}</h2>
        {bindingError ? <p className="muted">{bindingError}</p> : null}
        {binding ? (
          <div className="stack">
            <div>
              {t("dataSources.ga4Property")} {binding.ga4_property_id ?? "—"}
            </div>
            <div>
              {t("dataSources.gscSite")} {binding.gsc_site_url ?? "—"}
            </div>
            <div>
              {t("dataSources.currencyTz")}{" "}
              {binding.ga4_property_currency ?? "—"} /{" "}
              {binding.ga4_property_timezone ?? "—"}
            </div>
            <div>
              {t("dataSources.bindingVersion")} {binding.binding_version}
            </div>
          </div>
        ) : null}
        <div className="row">
          <button type="button" onClick={() => void startOauth()}>
            {t("dataSources.startOauth")}
          </button>
          <button type="button" className="secondary" onClick={() => void disconnect()}>
            {t("dataSources.disconnect")}
          </button>
        </div>
        {oauthUrl ? (
          <p>
            {t("dataSources.authorizeUrl")}{" "}
            <a href={oauthUrl} target="_blank" rel="noreferrer">
              {oauthUrl}
            </a>
          </p>
        ) : null}
        {actionMsg ? <p className="muted">{actionMsg}</p> : null}
      </section>
    </div>
  );
}
