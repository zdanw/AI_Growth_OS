import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { apiFetch, ApiError } from "../api/client";
import { useCachedQuery } from "../api/hooks";
import type {
  DataHealthResponse,
  GoogleBinding,
  GoogleResources,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import { dataHealthCacheKey } from "../lib/cacheKeys";
import { useSite } from "../site/SiteContext";

export function DataSourcesPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();
  const [searchParams, setSearchParams] = useSearchParams();
  const [binding, setBinding] = useState<GoogleBinding | null>(null);
  const [bindingError, setBindingError] = useState<string | null>(null);
  const [bindingTick, setBindingTick] = useState(0);
  const [resources, setResources] = useState<GoogleResources | null>(null);
  const [resourcesError, setResourcesError] = useState<string | null>(null);
  const [selectedGsc, setSelectedGsc] = useState("");
  const [selectedGa4, setSelectedGa4] = useState("");
  const [saving, setSaving] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const healthKey = siteId ? dataHealthCacheKey(siteId) : null;
  const healthPath = siteId ? `/api/v1/sites/${siteId}/data-health` : null;
  const health = useCachedQuery<DataHealthResponse>(healthKey, healthPath, token);

  useEffect(() => {
    const oauthStatus = searchParams.get("google_oauth");
    if (!oauthStatus) return;
    if (oauthStatus === "connected") {
      setActionMsg(t("dataSources.oauthConnected"));
      setBindingTick((n) => n + 1);
    } else {
      const reason = searchParams.get("reason") || "oauth_failed";
      setActionMsg(t("dataSources.oauthFailed", { reason }));
    }
    const next = new URLSearchParams(searchParams);
    next.delete("google_oauth");
    next.delete("reason");
    next.delete("site_id");
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams, t]);

  useEffect(() => {
    if (!siteId || !token) {
      setBinding(null);
      setResources(null);
      return;
    }
    let cancelled = false;
    apiFetch<GoogleBinding>(`/api/v1/sites/${siteId}/google/binding`, { token })
      .then((b) => {
        if (!cancelled) {
          setBinding(b);
          setBindingError(null);
          setSelectedGsc(b.gsc_site_url ?? "");
          setSelectedGa4(b.ga4_property_id ?? "");
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setBinding(null);
        setResources(null);
        if (err instanceof ApiError && err.status === 404) {
          setBindingError(t("dataSources.noBinding"));
        } else {
          setBindingError(apiErrorMessage(err, t));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [siteId, token, t, bindingTick]);

  useEffect(() => {
    if (!siteId || !token || !binding) {
      setResources(null);
      return;
    }
    let cancelled = false;
    setResourcesError(null);
    apiFetch<GoogleResources>(`/api/v1/sites/${siteId}/google/resources`, {
      token,
    })
      .then((res) => {
        if (cancelled) return;
        setResources(res);
        if (res.warnings?.length) {
          setResourcesError(res.warnings.join(" | "));
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setResourcesError(apiErrorMessage(err, t));
      });
    return () => {
      cancelled = true;
    };
  }, [siteId, token, binding, t]);

  async function startOauth() {
    if (!siteId || !token) return;
    setActionMsg(null);
    try {
      const res = await apiFetch<{ authorize_url: string }>(
        `/api/v1/sites/${siteId}/google/oauth/start`,
        { method: "POST", token },
      );
      window.location.assign(res.authorize_url);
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
      setResources(null);
      setSelectedGsc("");
      setSelectedGa4("");
      setActionMsg(t("dataSources.disconnected"));
    } catch (err) {
      setActionMsg(apiErrorMessage(err, t));
    }
  }

  async function saveBinding() {
    if (!siteId || !token) return;
    if (!selectedGsc && !selectedGa4) {
      setActionMsg(t("dataSources.selectResourcesFirst"));
      return;
    }
    setSaving(true);
    setActionMsg(null);
    try {
      const body: {
        gsc_site_url?: string;
        ga4_property_id?: string;
      } = {};
      if (selectedGsc) body.gsc_site_url = selectedGsc;
      if (selectedGa4) body.ga4_property_id = selectedGa4;
      const updated = await apiFetch<GoogleBinding>(
        `/api/v1/sites/${siteId}/google/binding`,
        { method: "PUT", token, body },
      );
      setBinding(updated);
      setSelectedGsc(updated.gsc_site_url ?? "");
      setSelectedGa4(updated.ga4_property_id ?? "");
      setActionMsg(t("dataSources.bindingSaved"));
    } catch (err) {
      setActionMsg(apiErrorMessage(err, t));
    } finally {
      setSaving(false);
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

            {resources &&
            resources.gsc_sites.length === 0 &&
            resources.ga4_properties.length === 0 &&
            !resourcesError ? (
              <p className="muted">{t("dataSources.noGoogleResources")}</p>
            ) : null}

            {(resources?.gsc_sites.length ?? 0) > 0 ? (
              <label className="stack">
                <span>{t("dataSources.selectGsc")}</span>
                <select
                  value={selectedGsc}
                  onChange={(e) => setSelectedGsc(e.target.value)}
                >
                  <option value="">{t("dataSources.chooseOption")}</option>
                  {resources?.gsc_sites.map((s) => (
                    <option key={s.site_url} value={s.site_url}>
                      {s.site_url}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}

            <label className="stack">
              <span>{t("dataSources.manualGsc")}</span>
              <input
                value={selectedGsc}
                onChange={(e) => setSelectedGsc(e.target.value.trim())}
                placeholder="sc-domain:bebcare.com 或 https://bebcare.com/"
              />
            </label>

            {(resources?.ga4_properties.length ?? 0) > 0 ? (
              <label className="stack">
                <span>{t("dataSources.selectGa4")}</span>
                <select
                  value={selectedGa4}
                  onChange={(e) => setSelectedGa4(e.target.value)}
                >
                  <option value="">{t("dataSources.chooseOption")}</option>
                  {resources?.ga4_properties.map((p) => (
                    <option key={p.property_id} value={p.property_id}>
                      {p.account_display_name
                        ? `${p.account_display_name} / ${p.display_name}`
                        : p.display_name}{" "}
                      ({p.property_id})
                    </option>
                  ))}
                </select>
              </label>
            ) : null}

            <label className="stack">
              <span>{t("dataSources.manualGa4")}</span>
              <input
                value={selectedGa4}
                onChange={(e) => setSelectedGa4(e.target.value.trim())}
                placeholder="properties/123456789"
              />
            </label>

            {resourcesError ? <p className="error">{resourcesError}</p> : null}

            <button
              type="button"
              onClick={() => void saveBinding()}
              disabled={saving}
            >
              {saving ? t("common.loading") : t("dataSources.saveBinding")}
            </button>
          </div>
        ) : null}
        <div className="row">
          <button type="button" onClick={() => void startOauth()}>
            {t("dataSources.startOauth")}
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => void disconnect()}
          >
            {t("dataSources.disconnect")}
          </button>
        </div>
        {actionMsg ? <p className="muted">{actionMsg}</p> : null}
      </section>
    </div>
  );
}
