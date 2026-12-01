import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useAuth } from "../auth/AuthContext";
import { LanguageSwitcher } from "../components/LanguageSwitcher";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import type { AppLocale } from "../lib/localeStorage";

export function LoginPage() {
  const { t } = useTranslation();
  const { token, login, setLocale } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (token) {
    return <Navigate to="/sites" replace />;
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (err) {
      setError(apiErrorMessage(err, t));
    } finally {
      setBusy(false);
    }
  }

  async function onLocaleChange(locale: AppLocale) {
    await setLocale(locale);
  }

  return (
    <div className="login-screen">
      <div className="login-page panel">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h1>{t("brand")}</h1>
          <LanguageSwitcher onLocaleChange={onLocaleChange} />
        </div>
        <p className="muted">{t("login.subtitle")}</p>
        <form className="stack" onSubmit={onSubmit}>
          <label>
            {t("login.email")}
            <input
              type="email"
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </label>
          <label>
            {t("login.password")}
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          {error ? <p className="error">{error}</p> : null}
          <button type="submit" disabled={busy}>
            {busy ? t("login.submitting") : t("login.submit")}
          </button>
        </form>
      </div>
    </div>
  );
}
