import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { apiFetch } from "../api/client";
import type { Site } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { useSite } from "../site/SiteContext";

export function SitesPage() {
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
      setError(err instanceof Error ? err.message : String(err));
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
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  function selectSite(site: Site) {
    setSite(site);
    navigate("/dashboard");
  }

  return (
    <div className="stack">
      <h1>Sites</h1>
      <p className="muted">Select a site. All subsequent requests and cache keys include siteId.</p>
      {error ? <p className="error">{error}</p> : null}

      <section className="panel">
        <h2>Your sites</h2>
        {sites.length === 0 ? (
          <p className="muted">No sites yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Domain</th>
                <th>Currency</th>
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
                      {siteId === site.id ? "Selected" : "Open"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2>Create site</h2>
        <form className="stack" onSubmit={onCreate}>
          <div className="row">
            <label>
              Name
              <input value={name} onChange={(e) => setName(e.target.value)} required />
            </label>
            <label>
              Domain
              <input
                value={domain}
                onChange={(e) => setDomain(e.target.value)}
                required
              />
            </label>
            <label>
              Timezone
              <input
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                required
              />
            </label>
            <label>
              Currency
              <input
                value={currency}
                onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                maxLength={3}
                required
              />
            </label>
          </div>
          <button type="submit">Create</button>
        </form>
      </section>
    </div>
  );
}
