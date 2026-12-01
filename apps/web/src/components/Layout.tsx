import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { useSite } from "../site/SiteContext";

const NAV = [
  { to: "/dashboard", label: "Dashboard" },
  { to: "/pages", label: "Pages" },
  { to: "/data-sources", label: "Data Sources" },
  { to: "/business-profile", label: "Business Profile" },
  { to: "/sync-jobs", label: "Sync Jobs" },
  { to: "/sites", label: "Sites" },
];

export function Layout() {
  const { email, logout } = useAuth();
  const { site } = useSite();

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">Website Intelligence</div>
        <div className="muted">
          {site ? (
            <>
              Site: <strong>{site.name}</strong>
            </>
          ) : (
            "No site selected"
          )}
        </div>
        <nav className="nav stack">
          {NAV.map((item) => (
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
          <span className="muted">{email}</span>
          <button type="button" className="secondary" onClick={logout}>
            Log out
          </button>
        </div>
      </aside>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
