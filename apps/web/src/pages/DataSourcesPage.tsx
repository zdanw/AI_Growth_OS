import { Link } from "react-router-dom";
import { apiFetch, ApiError } from "../api/client";
import { useCachedQuery } from "../api/hooks";
import type { DataHealthResponse, GoogleBinding } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { dataHealthCacheKey } from "../lib/cacheKeys";
import { useSite } from "../site/SiteContext";
import { useEffect, useState } from "react";

export function DataSourcesPage() {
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
          setBindingError("No Google binding yet.");
        } else {
          setBindingError(err instanceof Error ? err.message : String(err));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [siteId, token]);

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
      setActionMsg(err instanceof Error ? err.message : String(err));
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
      setActionMsg("Disconnected local Google tokens.");
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : String(err));
    }
  }

  if (!siteId) {
    return (
      <div className="panel">
        <h1>Data Sources</h1>
        <p>
          Select a site first on <Link to="/sites">Sites</Link>.
        </p>
      </div>
    );
  }

  return (
    <div className="stack">
      <h1>Data Sources</h1>
      <p className="muted">Google binding and coverage / partial / failed health.</p>

      <section className="panel">
        <h2>Data health</h2>
        {health.loading ? <p className="muted">Loading…</p> : null}
        {health.error ? <p className="error">{health.error}</p> : null}
        {health.data ? (
          <div className="row">
            <div>
              Coverage rows: <strong>{health.data.coverage}</strong>
            </div>
            <div>
              Partial: <strong>{health.data.partial}</strong>
            </div>
            <div>
              Failed: <strong>{health.data.failed}</strong>
            </div>
          </div>
        ) : null}
      </section>

      <section className="panel stack">
        <h2>Google binding</h2>
        {bindingError ? <p className="muted">{bindingError}</p> : null}
        {binding ? (
          <div className="stack">
            <div>GA4 property: {binding.ga4_property_id ?? "—"}</div>
            <div>GSC site: {binding.gsc_site_url ?? "—"}</div>
            <div>
              Currency / TZ: {binding.ga4_property_currency ?? "—"} /{" "}
              {binding.ga4_property_timezone ?? "—"}
            </div>
            <div>Binding version: {binding.binding_version}</div>
          </div>
        ) : null}
        <div className="row">
          <button type="button" onClick={() => void startOauth()}>
            Start OAuth
          </button>
          <button type="button" className="secondary" onClick={() => void disconnect()}>
            Disconnect
          </button>
        </div>
        {oauthUrl ? (
          <p>
            Authorize URL:{" "}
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
