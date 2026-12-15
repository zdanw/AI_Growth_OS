import { useEffect } from "react";
import {
  Navigate,
  Route,
  Routes,
  BrowserRouter,
} from "react-router-dom";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { BusinessProfilePage } from "./pages/BusinessProfilePage";
import { AssistantPage } from "./pages/AssistantPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DataSourcesPage } from "./pages/DataSourcesPage";
import { DiagnosisPage } from "./pages/DiagnosisPage";
import { LoginPage } from "./pages/LoginPage";
import { PagesPage } from "./pages/PagesPage";
import { SitesPage } from "./pages/SitesPage";
import { SyncJobsPage } from "./pages/SyncJobsPage";
import { SiteProvider } from "./site/SiteContext";
import "./styles.css";

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { token, refreshMe } = useAuth();
  useEffect(() => {
    void refreshMe();
  }, [refreshMe]);
  if (!token) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        path="/"
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="diagnosis" element={<DiagnosisPage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="pages" element={<PagesPage />} />
        <Route path="data-sources" element={<DataSourcesPage />} />
        <Route path="business-profile" element={<BusinessProfilePage />} />
        <Route path="sync-jobs" element={<SyncJobsPage />} />
        <Route path="sites" element={<SitesPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <SiteProvider>
          <AppRoutes />
        </SiteProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}
