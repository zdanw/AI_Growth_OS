import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { apiFetch } from "../api/client";
import type {
  BusinessProfileResponse,
  ConversionDefinitionsResponse,
  MoneyPagesResponse,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import { useSite } from "../site/SiteContext";

export function BusinessProfilePage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();
  const [profileText, setProfileText] = useState("{\n  \n}");
  const [moneyText, setMoneyText] = useState("[]");
  const [defsText, setDefsText] = useState("[]");
  const [configVersion, setConfigVersion] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!siteId || !token) return;
    let cancelled = false;
    async function load() {
      try {
        const [profile, money, defs] = await Promise.all([
          apiFetch<BusinessProfileResponse>(
            `/api/v1/sites/${siteId}/business-profile`,
            { token },
          ),
          apiFetch<MoneyPagesResponse>(`/api/v1/sites/${siteId}/money-pages`, {
            token,
          }),
          apiFetch<ConversionDefinitionsResponse>(
            `/api/v1/sites/${siteId}/conversion-definitions`,
            { token },
          ),
        ]);
        if (cancelled) return;
        setProfileText(JSON.stringify(profile.profile_json ?? {}, null, 2));
        setMoneyText(JSON.stringify(money.items ?? [], null, 2));
        setDefsText(JSON.stringify(defs.items ?? [], null, 2));
        setConfigVersion(
          defs.config_version ?? money.config_version ?? profile.config_version,
        );
        setError(null);
      } catch (err) {
        if (!cancelled) {
          setError(apiErrorMessage(err, t));
        }
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [siteId, token, t]);

  async function saveProfile(e: FormEvent) {
    e.preventDefault();
    if (!siteId || !token) return;
    setMessage(null);
    try {
      const profile_json = JSON.parse(profileText) as Record<string, unknown>;
      const res = await apiFetch<BusinessProfileResponse>(
        `/api/v1/sites/${siteId}/business-profile`,
        { method: "PUT", token, body: { profile_json } },
      );
      setConfigVersion(res.config_version);
      setMessage(t("businessProfile.savedProfile", { version: res.config_version }));
      setError(null);
    } catch (err) {
      setError(apiErrorMessage(err, t));
    }
  }

  async function saveMoney(e: FormEvent) {
    e.preventDefault();
    if (!siteId || !token) return;
    setMessage(null);
    try {
      const items = JSON.parse(moneyText) as unknown[];
      const res = await apiFetch<MoneyPagesResponse>(
        `/api/v1/sites/${siteId}/money-pages`,
        { method: "PUT", token, body: { items } },
      );
      setConfigVersion(res.config_version);
      setMoneyText(JSON.stringify(res.items, null, 2));
      setMessage(t("businessProfile.savedMoney", { version: res.config_version }));
      setError(null);
    } catch (err) {
      setError(apiErrorMessage(err, t));
    }
  }

  async function saveDefs(e: FormEvent) {
    e.preventDefault();
    if (!siteId || !token) return;
    setMessage(null);
    try {
      const items = JSON.parse(defsText) as unknown[];
      const res = await apiFetch<ConversionDefinitionsResponse>(
        `/api/v1/sites/${siteId}/conversion-definitions`,
        { method: "PUT", token, body: { items } },
      );
      setConfigVersion(res.config_version);
      setDefsText(JSON.stringify(res.items, null, 2));
      setMessage(t("businessProfile.savedDefs", { version: res.config_version }));
      setError(null);
    } catch (err) {
      setError(apiErrorMessage(err, t));
    }
  }

  if (!siteId) {
    return (
      <div className="panel">
        <h1>{t("businessProfile.title")}</h1>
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
        <h1>{t("businessProfile.title")}</h1>
        <p className="muted">
          {t("businessProfile.intro")}
          {configVersion != null
            ? ` ${t("businessProfile.configVersion", { version: configVersion })}`
            : ""}
        </p>
      </header>
      {error ? <p className="error">{error}</p> : null}
      {message ? <p className="muted">{message}</p> : null}

      <form className="panel stack" onSubmit={saveProfile}>
        <h2>{t("businessProfile.profileJson")}</h2>
        <textarea
          rows={8}
          value={profileText}
          onChange={(e) => setProfileText(e.target.value)}
          style={{ width: "100%", fontFamily: "ui-monospace, monospace" }}
        />
        <button type="submit">{t("businessProfile.saveProfile")}</button>
      </form>

      <form className="panel stack" onSubmit={saveMoney}>
        <h2>{t("businessProfile.moneyPages")}</h2>
        <textarea
          rows={8}
          value={moneyText}
          onChange={(e) => setMoneyText(e.target.value)}
          style={{ width: "100%", fontFamily: "ui-monospace, monospace" }}
        />
        <button type="submit">{t("businessProfile.saveMoney")}</button>
      </form>

      <form className="panel stack" onSubmit={saveDefs}>
        <h2>{t("businessProfile.conversionDefs")}</h2>
        <textarea
          rows={10}
          value={defsText}
          onChange={(e) => setDefsText(e.target.value)}
          style={{ width: "100%", fontFamily: "ui-monospace, monospace" }}
        />
        <button type="submit">{t("businessProfile.saveDefs")}</button>
      </form>
    </div>
  );
}
