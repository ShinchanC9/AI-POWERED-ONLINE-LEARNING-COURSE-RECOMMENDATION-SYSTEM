import type { ReactNode } from "react";
import { Navigate, useLocation, type RouteObject } from "react-router";
import { useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { Loading } from "./components/ui";
import { AdminPage } from "./pages/Admin";
import { AnalyticsPage } from "./pages/Analytics";
import { CourseDetailPage } from "./pages/CourseDetail";
import { CoursesPage } from "./pages/Courses";
import { DashboardPage } from "./pages/Dashboard";
import { LandingPage } from "./pages/Landing";
import { LoginPage, RegisterPage } from "./pages/Auth";
import { NotFoundPage } from "./pages/NotFound";
import { RecommendPage } from "./pages/Recommend";

// Route guards improve navigation only; every protected endpoint is enforced by the API.
export function RequireAuth({ children, role }: { children: ReactNode; role?: "admin" }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <Loading />;
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname)}`} replace />;
  if (role && user.role !== role) {
    return (
      <div className="page narrow">
        <h1>Not allowed</h1>
        <p className="muted">This area is for administrators.</p>
      </div>
    );
  }
  return <>{children}</>;
}

export const routes: RouteObject[] = [
  {
    element: <Layout />,
    children: [
      { path: "/", element: <LandingPage /> },
      { path: "/courses", element: <CoursesPage /> },
      { path: "/courses/:slug", element: <CourseDetailPage /> },
      { path: "/recommend", element: <RecommendPage /> },
      { path: "/analytics", element: <AnalyticsPage /> },
      { path: "/login", element: <LoginPage /> },
      { path: "/register", element: <RegisterPage /> },
      { path: "/dashboard", element: <RequireAuth><DashboardPage /></RequireAuth> },
      { path: "/admin", element: <RequireAuth role="admin"><AdminPage /></RequireAuth> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];
