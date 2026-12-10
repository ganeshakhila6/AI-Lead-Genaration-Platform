import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { Navigate, Route, Routes } from "react-router-dom";
import MainLayout from "./components/layout/MainLayout.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import { apiRequest } from "./services/api.js";

const SalesDashboard = lazy(() => import("./pages/SalesDashboard.jsx"));
const MonitoringDashboard = lazy(
  () => import("./pages/MonitoringDashboard.jsx"),
);
const GeneratedLeadsPage = lazy(
  () => import("./pages/GeneratedLeadsPage.jsx"),
);
const GroupCompaniesPage = lazy(
  () => import("./pages/GroupCompaniesPage.jsx"),
);
const GroupEmailPage = lazy(() => import("./pages/GroupEmailPage.jsx"));

export default function App() {
  const [session, setSession] = useState({ loading: true, username: null });

  useEffect(() => {
    let active = true;
    apiRequest({ method: "get", url: "/api/auth/session" })
      .then(({ authenticated, username }) => {
        if (active) {
          setSession({
            loading: false,
            username: authenticated ? username : null,
          });
        }
      })
      .catch(() => {
        if (active) setSession({ loading: false, username: null });
      });

    const handleExpiredSession = () =>
      setSession({ loading: false, username: null });
    window.addEventListener("auth:expired", handleExpiredSession);
    return () => {
      active = false;
      window.removeEventListener("auth:expired", handleExpiredSession);
    };
  }, []);

  const handleLogout = useCallback(async () => {
    try {
      await apiRequest({ method: "post", url: "/api/auth/logout" });
    } finally {
      setSession({ loading: false, username: null });
    }
  }, []);

  if (session.loading) {
    return (
      <div className="flex min-h-screen items-center justify-center gap-2 text-sm text-slate-500">
        <LoaderCircle className="animate-spin" size={17} />
        Loading workspace…
      </div>
    );
  }

  if (!session.username) {
    return (
      <LoginPage
        onAuthenticated={(username) =>
          setSession({ loading: false, username })
        }
      />
    );
  }

  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center gap-2 text-sm text-slate-500">
          <LoaderCircle className="animate-spin" size={17} />
          Loading workspace…
        </div>
      }
    >
      <Routes>
        <Route
          element={
            <MainLayout username={session.username} onLogout={handleLogout} />
          }
        >
          <Route index element={<Navigate to="/sales" replace />} />
          <Route path="/sales" element={<SalesDashboard />} />
          <Route
            path="/leads/groups/:groupId/email"
            element={<GroupEmailPage />}
          />
          <Route
            path="/leads/groups/:groupId"
            element={<GroupCompaniesPage />}
          />
          <Route path="/leads" element={<GeneratedLeadsPage />} />
          <Route path="/monitoring" element={<MonitoringDashboard />} />
          <Route path="*" element={<Navigate to="/sales" replace />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
