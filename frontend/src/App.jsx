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
const HrDashboard = lazy(() => import("./pages/HrDashboard.jsx"));

export default function App() {
  const [session, setSession] = useState({
    loading: true,
    username: null,
    role: null,
  });

  useEffect(() => {
    let active = true;
    apiRequest({ method: "get", url: "/api/auth/session" })
      .then(({ authenticated, username, role }) => {
        if (active) {
          setSession({
            loading: false,
            username: authenticated ? username : null,
            role: authenticated ? role : null,
          });
        }
      })
      .catch(() => {
        if (active) setSession({ loading: false, username: null, role: null });
      });

    const handleExpiredSession = () =>
      setSession({ loading: false, username: null, role: null });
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
      setSession({ loading: false, username: null, role: null });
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
        onAuthenticated={(username, role) =>
          setSession({ loading: false, username, role })
        }
      />
    );
  }

  const isHr = session.role === "hr";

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
            <MainLayout
              username={session.username}
              role={session.role}
              onLogout={handleLogout}
            />
          }
        >
          <Route
            index
            element={
              <Navigate
                to={isHr ? "/hr" : "/sales"}
                replace
              />
            }
          />
          <Route
            path="/hr"
            element={isHr ? <HrDashboard /> : <Navigate to="/sales" replace />}
          />
          <Route
            path="/sales"
            element={isHr ? <Navigate to="/hr" replace /> : <SalesDashboard />}
          />
          <Route
            path="/leads/groups/:groupId/email"
            element={
              isHr ? <Navigate to="/hr" replace /> : <GroupEmailPage />
            }
          />
          <Route
            path="/leads/groups/:groupId"
            element={
              isHr ? <Navigate to="/hr" replace /> : <GroupCompaniesPage />
            }
          />
          <Route
            path="/leads"
            element={
              isHr ? <Navigate to="/hr" replace /> : <GeneratedLeadsPage />
            }
          />
          <Route
            path="/monitoring"
            element={
              isHr ? <Navigate to="/hr" replace /> : <MonitoringDashboard />
            }
          />
          <Route
            path="*"
            element={<Navigate to={isHr ? "/hr" : "/sales"} replace />}
          />
        </Route>
      </Routes>
    </Suspense>
  );
}
